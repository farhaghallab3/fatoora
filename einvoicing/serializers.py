from decimal import Decimal

from django.core.exceptions import ValidationError as DjangoValidationError
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from core.errors import bilingual
from core.validators import building_number_validator, postal_code_validator, vat_number_validator

from . import calculations, services
from .constants import EXEMPTION_REASON_CODES, TAX_PERCENT_BY_CATEGORY
from .models import EGSUnit, Invoice, InvoiceLine, OnboardingLog, Submission, WebhookEndpoint
from .zatca.crypto import is_vat_group
from .zatca.messages import localize

MONEY = {"max_digits": 15, "decimal_places": 2}
EXEMPT_CATEGORIES = {"Z", "E", "O"}


# --- EGS units ------------------------------------------------------------------------------


class EGSUnitSerializer(serializers.ModelSerializer):
    has_private_key = serializers.SerializerMethodField()
    has_compliance_csid = serializers.SerializerMethodField()
    has_production_csid = serializers.SerializerMethodField()

    class Meta:
        model = EGSUnit
        fields = [
            "id",
            "name",
            "common_name",
            "vat_group_member_tin",
            "serial_number",
            "invoice_types",
            "onboarding_status",
            "compliance_request_id",
            "onboarding_error",
            "onboarded_at",
            "certificate_expires_at",
            "icv_counter",
            "last_invoice_hash",
            "has_private_key",
            "has_compliance_csid",
            "has_production_csid",
            "credentials_need_attention",
            "queue_paused_at",
            "queue_pause_reason",
            "is_active",
            "created_at",
            "updated_at",
        ]
        read_only_fields = [
            "id",
            "credentials_need_attention",
            "queue_paused_at",
            "queue_pause_reason",
            "serial_number",
            "onboarding_status",
            "compliance_request_id",
            "onboarding_error",
            "onboarded_at",
            "certificate_expires_at",
            "icv_counter",
            "last_invoice_hash",
            "created_at",
            "updated_at",
        ]

    def validate_vat_group_member_tin(self, value):
        value = (value or "").strip()
        if value and not (len(value) == 10 and value.isdigit()):
            raise serializers.ValidationError(bilingual("invalid", message_en="TIN must be exactly 10 digits."))
        return value

    def validate(self, attrs):
        """A VAT-group organization (11th digit of the VAT number is 1) must give the member TIN: the unit cannot be
        onboarded without it, so it is required when the unit is created and can never be blanked afterwards."""
        organization = self.instance.organization if self.instance else getattr(self.context.get("request"), "organization", None)
        if organization is not None and is_vat_group(organization.vat_number):
            creating = self.instance is None
            if "vat_group_member_tin" in attrs or creating:
                if not attrs.get("vat_group_member_tin"):
                    raise serializers.ValidationError({"vat_group_member_tin": bilingual("vat_group_tin_field_required")})
        return attrs

    def update(self, instance, validated_data):
        instance = super().update(instance, validated_data)
        # The stored "TIN required" failure is out of date as soon as a valid TIN is saved: the user is not stuck on it.
        error = instance.onboarding_error or {}
        if validated_data.get("vat_group_member_tin") and error.get("code") == "vat_group_tin_required":
            instance.onboarding_error = None
            instance.save(update_fields=["onboarding_error", "updated_at"])
        return instance

    def get_has_private_key(self, obj) -> bool:
        return bool(obj.private_key)

    def get_has_compliance_csid(self, obj) -> bool:
        return bool(obj.compliance_csid_token)

    def get_has_production_csid(self, obj) -> bool:
        return bool(obj.production_csid_token)


# --- ZATCA onboarding -------------------------------------------------------------------------


class GenerateCSRRequestSerializer(serializers.Serializer):
    force = serializers.BooleanField(
        required=False, default=False, help_text="Regenerate even if a production CSID already exists."
    )


class GenerateCSRResponseSerializer(serializers.Serializer):
    status = serializers.CharField(help_text="Onboarding status (csr_generated).")
    common_name = serializers.CharField()
    csr = serializers.CharField(help_text="PEM certificate signing request (public, safe to show).")


class ComplianceCSIDRequestSerializer(serializers.Serializer):
    otp = serializers.CharField(help_text="6-digit OTP generated in the Fatoora portal.")

    def validate_otp(self, value):
        value = value.strip()
        if not (len(value) == 6 and value.isdigit()):
            raise serializers.ValidationError(bilingual("invalid_otp"))
        return value


class CertificateInfoSerializer(serializers.Serializer):
    type = serializers.ChoiceField(choices=["compliance", "production"])
    serial_number = serializers.CharField()
    issuer = serializers.CharField()
    subject = serializers.CharField()
    expires_at = serializers.DateTimeField()


class ComplianceCSIDResponseSerializer(serializers.Serializer):
    status = serializers.CharField()
    compliance_request_id = serializers.CharField()
    certificate_expires_at = serializers.DateTimeField(allow_null=True)
    certificate = CertificateInfoSerializer(allow_null=True)


class ComplianceCheckResultSerializer(serializers.Serializer):
    document = serializers.CharField(help_text="e.g. standard_invoice, simplified_credit_note.")
    uuid = serializers.UUIDField()
    invoice_hash = serializers.CharField()
    passed = serializers.BooleanField()
    status = serializers.CharField(help_text="ZATCA validationResults.status: PASS, WARNING or ERROR.")
    http_status = serializers.IntegerField(allow_null=True)
    reporting_status = serializers.CharField(allow_blank=True)
    clearance_status = serializers.CharField(allow_blank=True)
    warnings = serializers.ListField(child=serializers.JSONField())
    errors = serializers.ListField(child=serializers.JSONField())


class ComplianceChecksResponseSerializer(serializers.Serializer):
    status = serializers.CharField(help_text="Onboarding status (compliance_checked).")
    passed = serializers.BooleanField()
    results = ComplianceCheckResultSerializer(many=True)


class ProductionCSIDResponseSerializer(serializers.Serializer):
    status = serializers.CharField(help_text="Onboarding status (production_csid).")
    onboarded_at = serializers.DateTimeField()
    certificate_expires_at = serializers.DateTimeField(allow_null=True)
    certificate = CertificateInfoSerializer(allow_null=True)


class OnboardingLogSerializer(serializers.ModelSerializer):
    class Meta:
        model = OnboardingLog
        fields = ["id", "step", "success", "response_status_code", "request_summary", "response_body", "created_at"]
        read_only_fields = fields


class OnboardingStatusSerializer(serializers.Serializer):
    status = serializers.CharField()
    common_name = serializers.CharField()
    compliance_request_id = serializers.CharField()
    certificate_expires_at = serializers.DateTimeField(allow_null=True)
    certificate = CertificateInfoSerializer(allow_null=True)
    onboarded_at = serializers.DateTimeField(allow_null=True)
    has_csr = serializers.BooleanField()
    has_compliance_csid = serializers.BooleanField()
    has_production_csid = serializers.BooleanField()
    last_error = serializers.JSONField(allow_null=True)
    logs = OnboardingLogSerializer(many=True, help_text="Last 20 onboarding steps, newest first. Secrets redacted.")


# --- Invoice payload (input) ------------------------------------------------------------------


class BuyerSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=255, required=False, allow_blank=True, allow_null=True)
    vat_number = serializers.CharField(max_length=15, required=False, allow_blank=True, allow_null=True)
    crn = serializers.CharField(max_length=50, required=False, allow_blank=True, allow_null=True)
    street = serializers.CharField(max_length=255, required=False, allow_blank=True, allow_null=True)
    building_number = serializers.CharField(max_length=10, required=False, allow_blank=True, allow_null=True)
    city = serializers.CharField(max_length=100, required=False, allow_blank=True, allow_null=True)
    district = serializers.CharField(max_length=100, required=False, allow_blank=True, allow_null=True)
    additional_number = serializers.RegexField(
        r"^\d{4}$",
        required=False,
        allow_blank=True,
        allow_null=True,
        help_text="4-digit national address additional number (KSA-19). ZATCA's SDK rules (BR-KSA-63) require it "
        "for Saudi buyers on standard invoices; the live sandbox does not.",
    )
    province = serializers.CharField(
        max_length=100,
        required=False,
        allow_blank=True,
        allow_null=True,
        help_text="Region / province (CountrySubentity). ZATCA's SDK rules (BR-KSA-10) require it for the buyer address of standard invoices; the live sandbox does not.",
    )
    postal_code = serializers.CharField(max_length=10, required=False, allow_blank=True, allow_null=True)
    country_code = serializers.RegexField(r"^[A-Z]{2}$", required=False, default="SA")

    def validate(self, attrs):
        # Saudi buyers: enforce the same formats as for sellers.
        if attrs.get("country_code", "SA") != "SA":
            return attrs
        errors = {}
        for field_name, validator in (
            ("vat_number", vat_number_validator),
            ("building_number", building_number_validator),
            ("postal_code", postal_code_validator),
        ):
            value = attrs.get(field_name)
            if value:
                try:
                    validator(value)
                except DjangoValidationError as exc:
                    errors[field_name] = [bilingual(exc.code)]
        if errors:
            raise serializers.ValidationError(errors)
        return attrs


class InvoiceLineInputSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=500)
    quantity = serializers.DecimalField(max_digits=18, decimal_places=6, min_value=Decimal("0.000001"))
    unit_price = serializers.DecimalField(max_digits=18, decimal_places=6, min_value=Decimal("0"))
    discount = serializers.DecimalField(**MONEY, min_value=Decimal("0"), required=False, default=Decimal("0"))
    tax_category = serializers.ChoiceField(choices=InvoiceLine.TaxCategory.choices)
    tax_percent = serializers.DecimalField(max_digits=5, decimal_places=2, required=False)
    exemption_reason_code = serializers.CharField(max_length=50, required=False, allow_blank=True, allow_null=True)
    exemption_reason_text = serializers.CharField(max_length=1000, required=False, allow_blank=True, allow_null=True)
    # Optional client-side line amounts; checked against the server calculation when sent.
    line_extension_amount = serializers.DecimalField(**MONEY, required=False)
    tax_amount = serializers.DecimalField(**MONEY, required=False)

    def validate(self, attrs):
        errors = {}
        category = attrs["tax_category"]
        expected_percent = TAX_PERCENT_BY_CATEGORY[category]
        percent = attrs.get("tax_percent")
        if percent is None:
            attrs["tax_percent"] = expected_percent
        elif percent != expected_percent:
            errors["tax_percent"] = [bilingual("invalid_tax_percent", category=category, expected=expected_percent)]

        code = attrs.get("exemption_reason_code") or None
        text = attrs.get("exemption_reason_text") or None
        if category in EXEMPT_CATEGORIES:
            if not code or not text:
                errors["exemption_reason_code"] = [bilingual("exemption_reason_required", category=category)]
            elif code not in EXEMPTION_REASON_CODES[category]:
                errors["exemption_reason_code"] = [
                    bilingual("invalid_exemption_reason_code", code=code, category=category)
                ]
        elif code or text:
            errors["exemption_reason_code"] = [bilingual("exemption_reason_not_allowed")]

        if attrs.get("discount", Decimal("0")) > attrs["quantity"] * attrs["unit_price"]:
            errors["discount"] = [bilingual("discount_exceeds_amount")]

        if errors:
            raise serializers.ValidationError(errors)
        attrs["exemption_reason_code"], attrs["exemption_reason_text"] = code, text
        return attrs


class DemoInvoiceSerializer(serializers.Serializer):
    """What the dashboard's "Send test invoice" form sends: the unit, the type, the lines and (standard only) the buyer.
    Everything else (ids, date, totals) is generated on the server; see services/demo.py."""

    egs_unit_id = serializers.IntegerField(required=False, allow_null=True)
    invoice_type = serializers.ChoiceField(choices=Invoice.InvoiceType.choices)
    buyer = BuyerSerializer(required=False, allow_null=True)
    lines = InvoiceLineInputSerializer(many=True, allow_empty=False, max_length=20)


class InvoiceCreateSerializer(serializers.Serializer):
    """The JSON payload an external system sends to create an invoice."""

    external_id = serializers.CharField(max_length=255)
    egs_unit_id = serializers.IntegerField(
        required=False, allow_null=True, help_text="Optional when the organization has one active EGS unit."
    )
    invoice_number = serializers.CharField(max_length=255)
    invoice_type = serializers.ChoiceField(choices=Invoice.InvoiceType.choices)
    document_type = serializers.ChoiceField(choices=Invoice.DocumentType.choices, default="invoice")
    issue_date = serializers.DateField()
    issue_time = serializers.TimeField()
    currency = serializers.RegexField(r"^[A-Z]{3}$", required=False, default="SAR")
    buyer = BuyerSerializer(required=False, allow_null=True)
    billing_reference = serializers.CharField(max_length=255, required=False, allow_blank=True, allow_null=True)
    instruction_note = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    auto_submit = serializers.BooleanField(
        required=False,
        default=True,
        help_text="Default true: sign (implies auto_sign) and queue the invoice for ZATCA, clearance for standard "
        "invoices and reporting for simplified ones. The response is returned immediately; follow the status or use "
        "webhooks. Pass false to only validate and store (add auto_sign to also sign without sending).",
    )
    auto_sign = serializers.BooleanField(
        required=False,
        default=False,
        help_text="Sign the invoice right after it is saved (the EGS unit must be onboarded). "
        "If signing fails the invoice is still saved as validated and the response has `signing_error`.",
    )
    lines = InvoiceLineInputSerializer(many=True, allow_empty=False)
    allowance_total = serializers.DecimalField(**MONEY, min_value=Decimal("0"), required=False, default=Decimal("0"))
    line_extension_amount = serializers.DecimalField(**MONEY)
    tax_exclusive_amount = serializers.DecimalField(**MONEY)
    tax_amount = serializers.DecimalField(**MONEY)
    tax_inclusive_amount = serializers.DecimalField(**MONEY)
    payable_amount = serializers.DecimalField(**MONEY)

    BUYER_REQUIRED_FIELDS = ("name", "vat_number", "street", "building_number", "city", "district", "postal_code")

    def validate(self, attrs):
        errors: dict = {}

        self._validate_buyer(attrs, errors)
        self._validate_note_fields(attrs, errors)

        lines = attrs["lines"]
        groups = {(line["tax_category"], line["tax_percent"]) for line in lines}
        allowance = attrs.get("allowance_total") or Decimal("0")
        if allowance and len(groups) > 1:
            errors.setdefault("allowance_total", []).append(bilingual("allowance_multiple_categories"))

        if not errors:
            totals = calculations.calculate_totals(lines, allowance)
            if totals.tax_exclusive_amount < 0:
                errors.setdefault("allowance_total", []).append(bilingual("allowance_exceeds_amount"))
            else:
                self._compare_totals(attrs, totals, errors)
                attrs["totals"] = totals

        if not errors:
            try:
                attrs["egs_unit"] = services.resolve_egs_unit(
                    self.context["organization"], attrs.get("egs_unit_id"), attrs["invoice_type"]
                )
            except services.EGSUnitError as exc:
                errors["egs_unit_id"] = [bilingual(exc.code, **exc.params)]

        if errors:
            raise serializers.ValidationError(errors)
        return attrs

    def _validate_buyer(self, attrs, errors):
        if attrs["invoice_type"] != Invoice.InvoiceType.STANDARD:
            return
        buyer = attrs.get("buyer")
        if not buyer:
            errors["buyer"] = [bilingual("buyer_required")]
            return
        missing = {
            name: [bilingual("buyer_field_required", field=name)]
            for name in self.BUYER_REQUIRED_FIELDS
            if not buyer.get(name)
        }
        if missing:
            errors["buyer"] = missing

    def _validate_note_fields(self, attrs, errors):
        if attrs["document_type"] == Invoice.DocumentType.INVOICE:
            return
        if not attrs.get("billing_reference"):
            errors["billing_reference"] = [bilingual("billing_reference_required")]
        if not attrs.get("instruction_note"):
            errors["instruction_note"] = [bilingual("instruction_note_required")]

    def _compare_totals(self, attrs, totals, errors):
        for index, (line, amounts) in enumerate(zip(attrs["lines"], totals.lines), start=1):
            for name in ("line_extension_amount", "tax_amount"):
                received = line.get(name)
                expected = getattr(amounts, name)
                if received is not None and not calculations.within_tolerance(expected, received):
                    line_errors = errors.setdefault("lines", {}).setdefault(str(index - 1), {})
                    line_errors[name] = [
                        bilingual("line_total_mismatch", line=index, field=name, expected=expected, received=received)
                    ]
        for name in totals.TOTAL_FIELDS:
            expected = getattr(totals, name)
            received = attrs[name]
            if not calculations.within_tolerance(expected, received):
                errors.setdefault(name, []).append(
                    bilingual("total_mismatch", field=name, expected=expected, received=received)
                )


# --- Webhooks ---------------------------------------------------------------------------------


class WebhookEndpointSerializer(serializers.ModelSerializer):
    """`secret` is generated by the server and returned only in the response that creates the endpoint."""

    secret = serializers.CharField(read_only=True)

    class Meta:
        model = WebhookEndpoint
        fields = ["id", "url", "events", "description", "is_active", "secret", "created_at", "updated_at"]
        read_only_fields = ["id", "secret", "created_at", "updated_at"]

    def validate_url(self, value):
        from .services import webhooks

        try:
            return webhooks.validate_url(value)
        except webhooks.WebhookURLError as exc:
            raise serializers.ValidationError(bilingual("webhook_url_invalid", detail=str(exc)))

    def validate_events(self, value):
        from .services import webhooks

        if not isinstance(value, list):
            raise serializers.ValidationError(bilingual("invalid", message_en="events must be a list of event names."))
        unknown = [event for event in value if event not in webhooks.EVENTS]
        if unknown:
            raise serializers.ValidationError(bilingual("invalid_webhook_event", event=", ".join(map(str, unknown))))
        return list(dict.fromkeys(value))

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if not self.context.get("show_secret"):
            data.pop("secret", None)
        return data


class WebhookDeliveryLogSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    event = serializers.CharField()
    status = serializers.CharField()
    attempt_count = serializers.IntegerField()
    response_status_code = serializers.IntegerField(allow_null=True)
    error = serializers.CharField(allow_blank=True)
    invoice_uuid = serializers.SerializerMethodField()
    created_at = serializers.DateTimeField()
    delivered_at = serializers.DateTimeField(allow_null=True)
    next_attempt_at = serializers.DateTimeField(allow_null=True)

    def get_invoice_uuid(self, obj) -> str | None:
        return str(obj.invoice.uuid) if obj.invoice_id else None


class WebhookDeliverySerializer(serializers.Serializer):
    id = serializers.IntegerField()
    event = serializers.CharField()
    status = serializers.CharField()
    attempt_count = serializers.IntegerField()
    response_status_code = serializers.IntegerField(allow_null=True)
    error = serializers.CharField(allow_blank=True)
    created_at = serializers.DateTimeField()
    delivered_at = serializers.DateTimeField(allow_null=True)


# --- Invoice (output) --------------------------------------------------------------------------


class InvoiceSignResponseSerializer(serializers.Serializer):
    uuid = serializers.UUIDField()
    icv = serializers.IntegerField()
    invoice_hash = serializers.CharField()
    qr_code = serializers.CharField(help_text="Base64 TLV QR payload.")
    status = serializers.CharField()


class BuyerOutputSerializer(serializers.Serializer):
    name = serializers.CharField(source="buyer_name", allow_null=True)
    vat_number = serializers.CharField(source="buyer_vat_number", allow_null=True)
    crn = serializers.CharField(source="buyer_crn", allow_null=True)
    street = serializers.CharField(source="buyer_street", allow_null=True)
    building_number = serializers.CharField(source="buyer_building_number", allow_null=True)
    city = serializers.CharField(source="buyer_city", allow_null=True)
    district = serializers.CharField(source="buyer_district", allow_null=True)
    additional_number = serializers.CharField(source="buyer_additional_number", allow_null=True)
    province = serializers.CharField(source="buyer_province", allow_null=True)
    postal_code = serializers.CharField(source="buyer_postal_code", allow_null=True)
    country_code = serializers.CharField(source="buyer_country_code", allow_null=True)


class InvoiceLineSerializer(serializers.ModelSerializer):
    class Meta:
        model = InvoiceLine
        fields = [
            "line_number",
            "name",
            "quantity",
            "unit_price",
            "discount",
            "tax_category",
            "tax_percent",
            "exemption_reason_code",
            "exemption_reason_text",
            "line_extension_amount",
            "tax_amount",
            "rounding_amount",
        ]
        read_only_fields = fields


class SubmissionSerializer(serializers.ModelSerializer):
    class Meta:
        model = Submission
        fields = [
            "attempt_number",
            "endpoint",
            "outcome",
            "response_status_code",
            "validation_status",
            "warnings",
            "errors",
            "error_message",
            "duration_ms",
            "created_at",
        ]
        read_only_fields = fields


class InvoiceListSerializer(serializers.ModelSerializer):
    egs_unit_id = serializers.IntegerField(read_only=True)

    class Meta:
        model = Invoice
        fields = [
            "uuid",
            "external_id",
            "invoice_number",
            "invoice_type",
            "document_type",
            "issue_date",
            "issue_time",
            "currency",
            "egs_unit_id",
            "payable_amount",
            "tax_amount",
            "status",
            "is_demo",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class InvoiceDetailSerializer(InvoiceListSerializer):
    buyer = serializers.SerializerMethodField()
    lines = InvoiceLineSerializer(many=True, read_only=True)
    submissions = SubmissionSerializer(many=True, read_only=True)
    zatca_warnings = serializers.SerializerMethodField()
    zatca_errors = serializers.SerializerMethodField()
    attempts = serializers.IntegerField(source="attempt_count", read_only=True)
    links = serializers.SerializerMethodField()

    class Meta(InvoiceListSerializer.Meta):
        fields = InvoiceListSerializer.Meta.fields + [
            "buyer",
            "billing_reference",
            "instruction_note",
            "line_extension_amount",
            "allowance_total",
            "tax_exclusive_amount",
            "tax_inclusive_amount",
            "icv",
            "pih",
            "invoice_hash",
            "qr_code",
            "cleared_qr_code",
            "signed_at",
            "submit_requested_at",
            "submit_disabled",
            "is_demo",
            "submitted_at",
            "zatca_status",
            "zatca_warnings",
            "zatca_errors",
            "accepted_as_duplicate",
            "attempts",
            "next_retry_at",
            "last_error",
            "links",
            "lines",
            "submissions",
        ]
        read_only_fields = fields

    @extend_schema_field(serializers.ListField(child=serializers.DictField()))
    def get_zatca_warnings(self, obj):
        return localize(obj.zatca_warnings)

    @extend_schema_field(serializers.ListField(child=serializers.DictField()))
    def get_zatca_errors(self, obj):
        return localize(obj.zatca_errors)

    @extend_schema_field(serializers.DictField(child=serializers.CharField(allow_null=True)))
    def get_links(self, obj):
        request = self.context.get("request")
        base = f"/api/v1/invoices/{obj.uuid}/"
        build = request.build_absolute_uri if request is not None else (lambda path: path)
        return {
            "self": build(base),
            "xml": build(base + "xml/") if obj.xml_signed else None,
            "cleared_xml": build(base + "cleared-xml/") if obj.cleared_xml else None,
        }

    @extend_schema_field(BuyerOutputSerializer(allow_null=True))
    def get_buyer(self, obj):
        if not any(getattr(obj, f"buyer_{name}") for name in ("name", "vat_number")):
            return None
        return BuyerOutputSerializer(obj).data
