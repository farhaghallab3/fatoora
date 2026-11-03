from django.db.models import Q
from django.http import HttpResponse
from django.utils.dateparse import parse_date
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema, extend_schema_view, inline_serializer
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from core.errors import bilingual
from core.exceptions import BilingualAPIException, Conflict
from tenants.mixins import OrganizationScopedMixin
from tenants.permissions import OrganizationAdminPermission, OrganizationPermission

from billing import services as billing

from . import services
from .models import EGSUnit, Invoice, WebhookEndpoint
from .services import dashboard as dashboard_service
from .services import demo as demo_service
from .services import onboarding as onboarding_service
from .services import signing as signing_service
from .services import submission as submission_service
from .services import webhooks as webhook_service
from .serializers import (
    ComplianceCSIDRequestSerializer,
    ComplianceCSIDResponseSerializer,
    ComplianceChecksResponseSerializer,
    InvoiceSignResponseSerializer,
    WebhookDeliveryLogSerializer,
    WebhookDeliverySerializer,
    WebhookEndpointSerializer,
    ProductionCSIDResponseSerializer,
    EGSUnitSerializer,
    GenerateCSRRequestSerializer,
    GenerateCSRResponseSerializer,
    OnboardingStatusSerializer,
    DemoInvoiceSerializer,
    InvoiceCreateSerializer,
    InvoiceDetailSerializer,
    InvoiceListSerializer,
)


@extend_schema_view(
    list=extend_schema(tags=["egs-units"]),
    retrieve=extend_schema(tags=["egs-units"]),
    create=extend_schema(tags=["egs-units"]),
    update=extend_schema(tags=["egs-units"]),
    partial_update=extend_schema(tags=["egs-units"]),
    destroy=extend_schema(tags=["egs-units"]),
)
class EGSUnitViewSet(OrganizationScopedMixin, viewsets.ModelViewSet):
    """EGS units (the invoicing devices/solutions registered with ZATCA). Dashboard users only."""

    queryset = EGSUnit.objects.select_related("organization")
    serializer_class = EGSUnitSerializer
    allow_api_key = False

    ONBOARDING_ACTIONS = {"generate_csr", "compliance_csid", "onboarding", "compliance_checks", "production_csid", "resume_queue"}

    def get_permissions(self):
        permissions = super().get_permissions()
        if self.action in self.ONBOARDING_ACTIONS:
            permissions.append(OrganizationAdminPermission())
        return permissions

    def perform_create(self, serializer):
        with billing.guard_resource(self.get_organization(), "egs_units"):  # plan limit, 402 when reached
            super().perform_create(serializer)

    def perform_destroy(self, instance):
        if services.egs_unit_has_invoices(instance):
            raise Conflict("egs_unit_in_use")
        instance.delete()

    # --- ZATCA onboarding (owner/admin, JWT only) ------------------------------------------

    @extend_schema(
        tags=["zatca-onboarding"],
        summary="Generate the private key (if missing) and the ZATCA CSR",
        description=(
            "Step 1 of ZATCA onboarding. Creates an EC secp256k1 key (stored encrypted, never returned) "
            "and a CSR for this EGS unit. Refused with 409 if a production CSID exists, unless `force` is true. "
            "Owner/admin only."
        ),
        request=GenerateCSRRequestSerializer,
        responses={
            200: GenerateCSRResponseSerializer,
            400: OpenApiResponse(description="CSR data missing or too long (bilingual error)."),
            409: OpenApiResponse(description="production_csid_exists / onboarding_in_progress."),
        },
    )
    @action(detail=True, methods=["post"], url_path="generate-csr")
    def generate_csr(self, request, pk=None):
        unit = self.get_object()
        params = GenerateCSRRequestSerializer(data=request.data or {})
        params.is_valid(raise_exception=True)
        try:
            unit = onboarding_service.generate_csr(unit, force=params.validated_data["force"])
        except onboarding_service.OnboardingError as exc:
            return Response(exc.payload, status=exc.http_status)
        return Response({"status": unit.onboarding_status, "common_name": unit.common_name, "csr": unit.csr})

    @extend_schema(
        tags=["zatca-onboarding"],
        summary="Request a Compliance CSID from ZATCA with the portal OTP",
        description=(
            "Step 2 of ZATCA onboarding. Sends the CSR and the 6-digit OTP from the Fatoora portal to ZATCA "
            "(`POST /compliance`). On success the CSID token and secret are stored encrypted and never "
            "returned. ZATCA rejections return 400 with the bilingual error and a `zatca` block "
            "(status_code, code, message); ZATCA outages return 502. Owner/admin only."
        ),
        request=ComplianceCSIDRequestSerializer,
        responses={
            200: ComplianceCSIDResponseSerializer,
            400: OpenApiResponse(description="Invalid OTP or ZATCA rejected the request."),
            409: OpenApiResponse(description="No CSR yet (onboarding_invalid_state) / onboarding_in_progress."),
            502: OpenApiResponse(description="ZATCA unavailable or returned an unexpected response."),
        },
    )
    @action(detail=True, methods=["post"], url_path="compliance-csid")
    def compliance_csid(self, request, pk=None):
        unit = self.get_object()
        params = ComplianceCSIDRequestSerializer(data=request.data)
        params.is_valid(raise_exception=True)
        try:
            unit = onboarding_service.obtain_compliance_csid(unit, params.validated_data["otp"])
        except onboarding_service.OnboardingError as exc:
            return Response(exc.payload, status=exc.http_status)
        data = {
            "status": unit.onboarding_status,
            "compliance_request_id": unit.compliance_request_id,
            "certificate_expires_at": unit.certificate_expires_at,
            "certificate": onboarding_service.certificate_info(unit),
        }
        return Response(ComplianceCSIDResponseSerializer(data).data)

    @extend_schema(
        tags=["zatca-onboarding"],
        summary="Run ZATCA's compliance checks with signed sample documents",
        description=(
            "Step 3 of ZATCA onboarding. Generates one sample document per type this unit issues "
            "(standard and/or simplified x invoice, credit note, debit note), signs them with the "
            "COMPLIANCE certificate on a throwaway ICV/PIH chain (the unit's real chain is not touched) "
            "and sends each to ZATCA. Warnings are accepted and returned; any error fails the step "
            "(400, with `results` listing ZATCA's messages for every document). Owner/admin only."
        ),
        request=None,
        responses={
            200: ComplianceChecksResponseSerializer,
            400: OpenApiResponse(description="At least one sample was rejected (`results` has the details)."),
            409: OpenApiResponse(description="No compliance CSID yet / onboarding_in_progress."),
            502: OpenApiResponse(description="ZATCA unavailable."),
        },
    )
    @action(detail=True, methods=["post"], url_path="compliance-checks")
    def compliance_checks(self, request, pk=None):
        unit = self.get_object()
        try:
            outcome = onboarding_service.run_compliance_checks(unit)
        except onboarding_service.OnboardingError as exc:
            return Response(exc.payload, status=exc.http_status)
        unit.refresh_from_db()
        return Response({"status": unit.onboarding_status, **outcome})

    @extend_schema(
        tags=["zatca-onboarding"],
        summary="Obtain the Production CSID (completes onboarding)",
        description=(
            "Step 4 of ZATCA onboarding. Requires passed compliance checks. Exchanges the compliance "
            "requestID for the Production CSID, stores it encrypted and sets `onboarded_at`. After this, "
            "invoices are signed with the production certificate. Owner/admin only."
        ),
        request=None,
        responses={
            200: ProductionCSIDResponseSerializer,
            400: OpenApiResponse(description="ZATCA rejected the request."),
            409: OpenApiResponse(description="Compliance checks have not passed / onboarding_in_progress."),
            502: OpenApiResponse(description="ZATCA unavailable."),
        },
    )
    @action(detail=True, methods=["post"], url_path="production-csid")
    def production_csid(self, request, pk=None):
        unit = self.get_object()
        try:
            unit = onboarding_service.obtain_production_csid(unit)
        except onboarding_service.OnboardingError as exc:
            return Response(exc.payload, status=exc.http_status)
        return Response(
            {
                "status": unit.onboarding_status,
                "onboarded_at": unit.onboarded_at,
                "certificate_expires_at": unit.certificate_expires_at,
                "certificate": onboarding_service.certificate_info(unit),
            }
        )

    @extend_schema(
        tags=["zatca-onboarding"],
        summary="Resume this unit's submission queue after a 401 paused it",
        description=(
            "A 401/403 from ZATCA means the unit's credentials are not accepted: its queue is paused "
            "(`credentials_need_attention`) and no retry is burnt. Renewing the production CSID resumes it "
            "automatically; this endpoint resumes it manually and re-queues the waiting invoices. Owner/admin only."
        ),
        request=None,
        responses={200: EGSUnitSerializer},
    )
    @action(detail=True, methods=["post"], url_path="resume-queue")
    def resume_queue(self, request, pk=None):
        unit = submission_service.resume_unit_queue(self.get_object())
        return Response(EGSUnitSerializer(unit, context=self.get_serializer_context()).data)

    @extend_schema(
        tags=["zatca-onboarding"],
        summary="Onboarding status, certificate expiry, last error and the last 20 steps",
        responses={200: OnboardingStatusSerializer},
    )
    @action(detail=True, methods=["get"], url_path="onboarding")
    def onboarding(self, request, pk=None):
        unit = self.get_object()
        data = {
            "status": unit.onboarding_status,
            "common_name": unit.common_name,
            "compliance_request_id": unit.compliance_request_id,
            "certificate_expires_at": unit.certificate_expires_at,
            "certificate": onboarding_service.certificate_info(unit),
            "onboarded_at": unit.onboarded_at,
            "has_csr": bool(unit.csr),
            "has_compliance_csid": bool(unit.compliance_csid_token),
            "has_production_csid": bool(unit.production_csid_token),
            "last_error": unit.onboarding_error,
            "logs": onboarding_service.recent_logs(unit),
        }
        return Response(OnboardingStatusSerializer(data).data)


INVOICE_FILTERS = ("status", "invoice_type", "document_type", "external_id", "invoice_number")
INVOICE_EXTRA_PARAMS = (
    ("issue_date_from", "Issue date on or after (YYYY-MM-DD)"),
    ("issue_date_to", "Issue date on or before (YYYY-MM-DD)"),
    ("search", "Case-insensitive substring of invoice number, external id or buyer name"),
)


@extend_schema_view(
    list=extend_schema(
        tags=["invoices"],
        parameters=[OpenApiParameter(name, str, description=f"Filter by {name}") for name in INVOICE_FILTERS]
        + [OpenApiParameter(name, str, description=text) for name, text in INVOICE_EXTRA_PARAMS],
    ),
    retrieve=extend_schema(tags=["invoices"]),
)
class InvoiceViewSet(
    OrganizationScopedMixin,
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.CreateModelMixin,
    viewsets.GenericViewSet,
):
    """Invoices. External systems use `Authorization: Api-Key <key>`."""

    queryset = Invoice.objects.select_related("egs_unit")
    lookup_field = "uuid"

    def get_permissions(self):
        permissions = super().get_permissions()
        if self.action in ("retry", "demo"):  # dashboard owner/admin only; API keys never pass
            permissions.append(OrganizationAdminPermission())
        return permissions

    def get_serializer_class(self):
        if self.action == "create":
            return InvoiceCreateSerializer
        if self.action == "list":
            return InvoiceListSerializer
        return InvoiceDetailSerializer

    def get_queryset(self):
        queryset = super().get_queryset()
        if self.action == "retrieve":
            queryset = queryset.prefetch_related("lines", "submissions")
        for name in INVOICE_FILTERS:
            value = self.request.query_params.get(name)
            if value:
                queryset = queryset.filter(**{name: value})
        queryset = self._filter_dates_and_search(queryset)
        return queryset

    def _filter_dates_and_search(self, queryset):
        params = self.request.query_params
        for name, lookup in (("issue_date_from", "issue_date__gte"), ("issue_date_to", "issue_date__lte")):
            value = params.get(name)
            if value:
                parsed = parse_date(value)
                if parsed is None:
                    raise serializers.ValidationError({name: [bilingual("invalid", message_en="Use the format YYYY-MM-DD.")]})
                queryset = queryset.filter(**{lookup: parsed})
        search = (params.get("search") or "").strip()
        if search:
            queryset = queryset.filter(
                Q(invoice_number__icontains=search) | Q(external_id__icontains=search) | Q(buyer_name__icontains=search)
            )
        return queryset

    @extend_schema(
        tags=["invoices"],
        request=InvoiceCreateSerializer,
        responses={
            201: InvoiceDetailSerializer,
            200: OpenApiResponse(InvoiceDetailSerializer, description="Already exists (same external_id)."),
        },
        summary="Submit an invoice (idempotent on external_id)",
    )
    def create(self, request, *args, **kwargs):
        organization = self.get_organization()
        payload = request.data if isinstance(request.data, dict) else {}

        existing = services.find_existing_invoice(organization, payload.get("external_id"))
        if existing is not None:
            # A replay may still ask for signing (e.g. the first attempt failed); signed invoices are never re-signed.
            auto_submit = payload.get("auto_submit", True) is True  # submission is the default
            return self._invoice_response(
                existing, created=False, auto_sign=payload.get("auto_sign") is True or auto_submit, auto_submit=auto_submit
            )

        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        invoice, created = services.create_invoice(organization, serializer.validated_data, raw_payload=payload)
        data = serializer.validated_data
        auto_submit = data["auto_submit"]
        return self._invoice_response(
            invoice, created=created, auto_sign=data["auto_sign"] or auto_submit, auto_submit=auto_submit
        )

    @extend_schema(
        tags=["invoices"],
        request=DemoInvoiceSerializer,
        responses={201: InvoiceDetailSerializer, 403: OpenApiResponse(description="Production organization, or not owner/admin.")},
        summary="Send a test invoice (sandbox / simulation, owner/admin)",
        description=(
            "Builds a sample invoice from the given lines (ids, date and totals are generated) and sends it through the same "
            "path as `POST /invoices/`: validation, signing, queueing for ZATCA. It is flagged `is_demo` and counts toward usage."
        ),
    )
    @action(detail=False, methods=["post"], url_path="demo")
    def demo(self, request):
        organization = self.get_organization()
        if organization.environment not in demo_service.DEMO_ENVIRONMENTS:
            raise BilingualAPIException("demo_not_available", status_code=status.HTTP_403_FORBIDDEN)
        form = DemoInvoiceSerializer(data=request.data)
        form.is_valid(raise_exception=True)
        payload = demo_service.build_payload(organization, form.validated_data)
        serializer = InvoiceCreateSerializer(data=payload, context=self.get_serializer_context())
        serializer.is_valid(raise_exception=True)  # the same validation as an API invoice
        if not signing_service.is_onboarded(serializer.validated_data["egs_unit"]):
            raise Conflict("egs_unit_not_onboarded")  # no stray, unsignable demo invoice is left behind
        invoice, created = services.create_invoice(organization, serializer.validated_data, raw_payload=payload, is_demo=True)
        return self._invoice_response(invoice, created=created, auto_sign=True, auto_submit=True)

    def _invoice_response(self, invoice, created: bool, auto_sign: bool = False, auto_submit: bool = False):
        signing_error = None
        try:
            if auto_sign and invoice.status == Invoice.Status.VALIDATED:
                signing_service.sign_and_store(invoice, submit=auto_submit)
            elif auto_submit and invoice.status in (Invoice.Status.SIGNED, Invoice.Status.SUBMITTING):
                submission_service.request_submission(invoice)  # replay: submit, never sign again
        except (signing_service.SigningServiceError, submission_service.SubmissionError) as exc:
            signing_error = exc.payload
        invoice = Invoice.objects.prefetch_related("lines", "submissions").select_related("egs_unit").get(pk=invoice.pk)
        headers = {} if created else {"Idempotent-Replayed": "true"}
        data = dict(InvoiceDetailSerializer(invoice, context=self.get_serializer_context()).data)
        if signing_error is not None:
            data["signing_error"] = signing_error
        return Response(
            data,
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
            headers=headers,
        )

    @extend_schema(
        tags=["invoices"],
        summary="Sign a validated invoice (XAdES + QR), chain it and queue it for ZATCA",
        description=(
            "Reserves the next ICV, sets the PIH, builds the ZATCA UBL 2.1 XML, signs it with the EGS "
            "unit's production certificate and stores XML, hash and QR. The EGS unit must be onboarded. "
            "Submission to ZATCA is the default: the invoice is queued once signed. Send `{\"submit\": false}` to sign "
            "only. Idempotent: an already signed invoice is returned as is and never re-signed."
        ),
        request=inline_serializer("SignRequest", {"submit": serializers.BooleanField(required=False, default=True)}),
        responses={
            200: InvoiceSignResponseSerializer,
            409: OpenApiResponse(description="egs_unit_not_onboarded / invoice_not_signable."),
            422: OpenApiResponse(description="The invoice cannot be converted to ZATCA XML."),
        },
    )
    @action(detail=True, methods=["post"], url_path="sign")
    def sign(self, request, uuid=None):
        invoice = self.get_object()
        body = request.data if isinstance(request.data, dict) else {}
        submit = body.get("submit", True)
        if not isinstance(submit, bool):
            raise serializers.ValidationError({"submit": [bilingual("invalid", message_en="submit must be true or false.")]})
        try:
            invoice = signing_service.sign_and_store(invoice, submit=submit)
        except signing_service.SigningServiceError as exc:
            return Response(exc.payload, status=exc.http_status)
        return Response(
            {
                "uuid": invoice.uuid,
                "icv": invoice.icv,
                "invoice_hash": invoice.invoice_hash,
                "qr_code": invoice.qr_code,
                "status": invoice.status,
            }
        )

    @extend_schema(
        tags=["invoices"],
        summary="The signed ZATCA XML of an invoice",
        responses={(200, "application/xml"): OpenApiResponse(description="The signed UBL 2.1 XML."), 404: None},
    )
    @extend_schema(
        tags=["invoices"],
        summary="Send the invoice to ZATCA (clearance for standard, reporting for simplified)",
        description=(
            "Queues the invoice and answers 202 with the current status. A validated invoice is signed first; a signed "
            "one is sent exactly as signed (never re-signed). Already cleared/reported invoices answer 200 unchanged."
        ),
        request=None,
        responses={
            202: InvoiceSignResponseSerializer,
            200: OpenApiResponse(InvoiceSignResponseSerializer, description="Already cleared / reported."),
            409: OpenApiResponse(description="Not submittable (rejected, in error: use /retry/, or unit not onboarded)."),
        },
    )
    @action(detail=True, methods=["post"], url_path="submit")
    def submit(self, request, uuid=None):
        invoice = self.get_object()
        try:
            if invoice.status == Invoice.Status.VALIDATED:
                invoice = signing_service.sign_and_store(invoice, submit=True)
            elif invoice.status == Invoice.Status.REJECTED:
                raise submission_service.SubmissionError("invoice_not_submittable", status=invoice.status)
            else:
                invoice = submission_service.request_submission(invoice)
        except signing_service.SigningServiceError as exc:
            return Response(exc.payload, status=exc.http_status)
        except submission_service.SubmissionError as exc:
            return Response(exc.payload, status=status.HTTP_409_CONFLICT)
        done = invoice.status in (Invoice.Status.CLEARED, Invoice.Status.REPORTED)
        return Response(
            self._status_body(invoice), status=status.HTTP_200_OK if done else status.HTTP_202_ACCEPTED
        )

    @staticmethod
    def _status_body(invoice):
        return {
            "uuid": invoice.uuid,
            "status": invoice.status,
            "icv": invoice.icv,
            "attempts": invoice.attempt_count,
            "next_retry_at": invoice.next_retry_at,
            "zatca_status": invoice.zatca_status,
        }

    @extend_schema(
        tags=["invoices"],
        summary="Retry an invoice that ended in `error` (owner/admin, dashboard only)",
        description="Resends the stored signed XML unchanged. `rejected` invoices cannot be retried.",
        request=None,
        responses={202: InvoiceSignResponseSerializer, 409: OpenApiResponse(description="Not in error / queue paused.")},
    )
    @action(detail=True, methods=["post"], url_path="retry")
    def retry(self, request, uuid=None):
        invoice = self.get_object()
        try:
            invoice = submission_service.retry_invoice(invoice)
        except submission_service.SubmissionError as exc:
            return Response(exc.payload, status=status.HTTP_409_CONFLICT)
        return Response(self._status_body(invoice), status=status.HTTP_202_ACCEPTED)

    @extend_schema(
        tags=["invoices"],
        summary="ZATCA's stamped XML of a cleared standard invoice (give this to the buyer)",
        responses={(200, "application/xml"): OpenApiResponse(description="Cleared UBL XML."), 404: None},
    )
    @action(detail=True, methods=["get"], url_path="cleared-xml")
    def cleared_xml(self, request, uuid=None):
        invoice = self.get_object()
        if not invoice.cleared_xml:
            return Response(bilingual("invoice_not_cleared"), status=status.HTTP_404_NOT_FOUND)
        return HttpResponse(invoice.cleared_xml, content_type="application/xml; charset=utf-8")

    @action(detail=True, methods=["get"], url_path="xml")
    def xml(self, request, uuid=None):
        invoice = self.get_object()
        if not invoice.xml_signed:
            return Response(bilingual("invoice_not_signed"), status=status.HTTP_404_NOT_FOUND)
        return HttpResponse(invoice.xml_signed, content_type="application/xml; charset=utf-8")


@extend_schema_view(
    list=extend_schema(tags=["webhooks"]),
    retrieve=extend_schema(tags=["webhooks"]),
    create=extend_schema(
        tags=["webhooks"],
        description="The `secret` (HMAC key) is generated by the server and shown only in this response.",
    ),
    partial_update=extend_schema(tags=["webhooks"]),
    update=extend_schema(tags=["webhooks"]),
    destroy=extend_schema(tags=["webhooks"]),
)
class WebhookEndpointViewSet(OrganizationScopedMixin, viewsets.ModelViewSet):
    """Webhook endpoints that receive invoice events. Dashboard users with owner/admin role only."""

    queryset = WebhookEndpoint.objects.all()
    serializer_class = WebhookEndpointSerializer
    allow_api_key = False

    def get_permissions(self):
        return [*super().get_permissions(), OrganizationAdminPermission()]

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        with billing.guard_resource(self.get_organization(), "webhooks"):
            endpoint = serializer.save(organization=self.get_organization(), secret=webhook_service.generate_secret())
        data = WebhookEndpointSerializer(endpoint, context={**self.get_serializer_context(), "show_secret": True}).data
        return Response(data, status=status.HTTP_201_CREATED)

    @extend_schema(
        tags=["webhooks"],
        summary="Send a `webhook.test` event to this endpoint now",
        request=None,
        responses={200: WebhookDeliverySerializer},
    )
    @action(detail=True, methods=["post"], url_path="test")
    def test(self, request, pk=None):
        delivery = webhook_service.send_test(self.get_object())
        return Response(WebhookDeliverySerializer(delivery).data)

    @extend_schema(
        tags=["webhooks"],
        summary="Delivery log of this endpoint (newest first, paginated)",
        responses={200: WebhookDeliveryLogSerializer(many=True)},
    )
    @action(detail=True, methods=["get"], url_path="deliveries")
    def deliveries(self, request, pk=None):
        queryset = self.get_object().deliveries.select_related("invoice").order_by("-created_at", "-id")
        page = self.paginate_queryset(queryset)
        return self.get_paginated_response(WebhookDeliveryLogSerializer(page, many=True).data)


class DashboardStatsView(APIView):
    """Counts and attention lists for the dashboard home page. Dashboard users only; viewers may read."""

    permission_classes = [IsAuthenticated, OrganizationPermission]
    allow_api_key = False

    @extend_schema(tags=["dashboard"], summary="Home dashboard numbers for the current organization", responses={200: dict})
    def get(self, request):
        return Response(dashboard_service.build_stats(request.organization))
