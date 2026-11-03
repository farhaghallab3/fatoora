"""ZATCA EGS onboarding: key + CSR, Compliance CSID, compliance checks, Production CSID.

Flow: portal OTP -> generate_csr() -> obtain_compliance_csid() -> run_compliance_checks()
-> obtain_production_csid().

Every step locks the EGS unit row (SELECT ... FOR UPDATE NOWAIT) so two clicks cannot run two
onboardings at once; the second one gets `onboarding_in_progress`. Failures are written (status,
onboarding_error, OnboardingLog) in the same transaction, which is committed, and only then raised.
"""
import base64
import logging

from django.conf import settings
from django.db import OperationalError, transaction
from django.utils import timezone

from core.errors import bilingual

from ..models import EGSUnit, OnboardingLog
from ..zatca import crypto
from ..zatca import samples as zatca_samples
from ..zatca import signing as zatca_signing
from ..zatca.client import ZatcaClient
from ..zatca.environments import for_organization
from ..zatca.exceptions import CSRDataError, ZatcaAPIError, ZatcaError, ZatcaInvalidResponseError
from ..zatca.xml_builder import XMLBuildError, build_invoice_xml

logger = logging.getLogger(__name__)

Status = EGSUnit.OnboardingStatus
Step = OnboardingLog.Step

# HTTP status our API answers with for each failure code (default 400).
HTTP_STATUS = {
    "onboarding_in_progress": 409,
    "onboarding_invalid_state": 409,
    "production_csid_exists": 409,
    "egs_unit_inactive": 409,
    "compliance_csid_required": 409,
    "compliance_checks_required": 409,
    "zatca_unavailable": 502,
    "zatca_invalid_response": 502,
}


class OnboardingError(Exception):
    """A failed onboarding step. `payload` is the bilingual error (plus a `zatca` block when
    ZATCA answered), ready to return from the API."""

    def __init__(self, code: str, *, zatca: dict | None = None, extra: dict | None = None, **params):
        super().__init__(code)
        self.code = code
        self.params = params
        self.zatca = zatca
        self.extra = extra
        self.http_status = HTTP_STATUS.get(code, 400)

    @property
    def payload(self) -> dict:
        data = bilingual(self.code, **self.params)
        if self.zatca is not None:
            data["zatca"] = self.zatca
        if self.extra:
            data.update(self.extra)
        return data


# --- Helpers -----------------------------------------------------------------------------------


def _lock(egs_unit: EGSUnit) -> EGSUnit:
    """Re-read and lock the unit (scoped to its organization). Fails fast if another onboarding holds it."""
    try:
        return (
            EGSUnit.objects.select_for_update(nowait=True, of=("self",))
            .select_related("organization")
            .get(pk=egs_unit.pk, organization_id=egs_unit.organization_id)
        )
    except OperationalError as exc:
        raise OnboardingError("onboarding_in_progress") from exc


def default_common_name(unit: EGSUnit) -> str:
    return f"{settings.EGS_SOLUTION_NAME}-{unit.pk}-{unit.organization.vat_number}"[: crypto.MAX_CSR_VALUE_BYTES]


def validate_otp(otp) -> str:
    otp = str(otp or "").strip()
    if not (len(otp) == 6 and otp.isdigit()):
        raise OnboardingError("invalid_otp")
    return otp


def _log(unit, step, *, success, request_summary=None, status_code=None, response_body=None) -> OnboardingLog:
    return OnboardingLog.objects.create(
        egs_unit=unit,
        step=step,
        success=success,
        request_summary=request_summary or {},
        response_status_code=status_code,
        response_body=response_body,
    )


def _zatca_block(exc: ZatcaError) -> dict:
    block = {"status_code": getattr(exc, "status_code", None)}
    if isinstance(exc, ZatcaAPIError):
        block.update(code=exc.zatca_code, message=exc.zatca_message)
    return block


def _error_from_zatca(exc: ZatcaError) -> OnboardingError:
    if isinstance(exc, ZatcaAPIError):
        detail = exc.zatca_message or exc.zatca_code or f"HTTP {exc.status_code}"
        return OnboardingError(exc.code, zatca=_zatca_block(exc), detail=detail)
    return OnboardingError(exc.code, zatca=_zatca_block(exc))


# --- Step 1: key + CSR -------------------------------------------------------------------------


def generate_csr(egs_unit: EGSUnit, *, force: bool = False) -> EGSUnit:
    """Create the private key if missing, build the CSR and set status csr_generated.

    Regenerating clears a previous compliance CSID (it belongs to the old request). Refused when
    a production CSID exists unless force=True (the production CSID is kept until Phase 3 replaces it).
    """
    failure = None
    with transaction.atomic():
        unit = _lock(egs_unit)
        if not unit.is_active:
            raise OnboardingError("egs_unit_inactive")
        if unit.production_csid_token and not force:
            raise OnboardingError("production_csid_exists")

        key_created = not unit.private_key
        if key_created:
            unit.private_key = crypto.generate_private_key()
        if not unit.common_name:
            unit.common_name = default_common_name(unit)

        environment = for_organization(unit.organization)
        summary = {
            "environment": environment.name,
            "template_name": environment.template_name,
            "key_created": key_created,
            "force": force,
        }
        try:
            csr_pem = crypto.build_csr(unit)
        except CSRDataError as exc:
            failure = OnboardingError(exc.code, **exc.params)
            unit.onboarding_error = failure.payload
            unit.save(update_fields=["private_key", "common_name", "onboarding_error", "updated_at"])
            _log(unit, Step.GENERATE_CSR, success=False, request_summary=summary, response_body=failure.payload)
        else:
            unit.csr = csr_pem
            unit.onboarding_status = Status.CSR_GENERATED
            unit.onboarding_error = None
            unit.compliance_csid_token = ""
            unit.compliance_csid_secret = ""
            unit.compliance_request_id = ""
            if not unit.production_csid_token:
                unit.certificate = ""
                unit.certificate_expires_at = None
            unit.save()
            values = crypto.csr_values(unit)
            _log(
                unit,
                Step.GENERATE_CSR,
                success=True,
                request_summary=summary,
                response_body={
                    "common_name": values["common_name"],
                    "organizational_unit": values["organizational_unit"],
                    "invoice_type": values["invoice_type"],
                },
            )
    if failure is not None:
        raise failure
    logger.info("EGS unit %s: CSR generated (key_created=%s)", unit.pk, key_created)
    return unit


# --- Step 2: Compliance CSID -------------------------------------------------------------------


def obtain_compliance_csid(egs_unit: EGSUnit, otp: str, *, client: ZatcaClient | None = None) -> EGSUnit:
    """Send the CSR + OTP to ZATCA and store the Compliance CSID (encrypted) and certificate.

    Requires status csr_generated, or failed with a CSR present. On failure: status failed,
    onboarding_error set, OnboardingLog written, then OnboardingError raised.
    """
    otp = validate_otp(otp)
    failure = None
    with transaction.atomic():
        unit = _lock(egs_unit)
        if not unit.is_active:
            raise OnboardingError("egs_unit_inactive")
        ready = unit.onboarding_status == Status.CSR_GENERATED or (
            unit.onboarding_status == Status.FAILED and bool(unit.csr)
        )
        if not ready or not unit.csr:
            raise OnboardingError("onboarding_invalid_state", status=unit.onboarding_status)

        zatca = client or ZatcaClient(unit.organization)
        try:
            result = zatca.request_compliance_csid(unit.csr, otp)
            try:
                cert = crypto.parse_certificate(result.binary_security_token)
            except ValueError as exc:
                raise ZatcaInvalidResponseError(
                    "binarySecurityToken is not a valid certificate.", status_code=result.call.status_code
                ).with_call(result.call) from exc
        except ZatcaError as exc:
            failure = _error_from_zatca(exc)
            call = exc.call
            unit.onboarding_status = Status.FAILED
            unit.onboarding_error = failure.payload
            unit.save(update_fields=["onboarding_status", "onboarding_error", "updated_at"])
            _log(
                unit,
                Step.COMPLIANCE_CSID,
                success=False,
                request_summary=call.request_summary if call else {},
                status_code=call.status_code if call else None,
                response_body=call.response_body if call else None,
            )
            logger.warning("EGS unit %s: compliance CSID failed (%s)", unit.pk, failure.code)
        else:
            unit.compliance_csid_token = result.binary_security_token
            unit.compliance_csid_secret = result.secret
            unit.compliance_request_id = result.request_id
            unit.certificate = cert["pem"]
            unit.certificate_expires_at = cert["not_valid_after"]
            unit.onboarding_status = Status.COMPLIANCE_CSID
            unit.onboarding_error = None
            unit.save()
            _log(
                unit,
                Step.COMPLIANCE_CSID,
                success=True,
                request_summary=result.call.request_summary,
                status_code=result.call.status_code,
                response_body=result.call.response_body,
            )
            logger.info("EGS unit %s: compliance CSID issued (requestID %s)", unit.pk, result.request_id)
    if failure is not None:
        raise failure
    return unit


# --- Step 3: compliance checks -----------------------------------------------------------------


def run_compliance_checks(egs_unit: EGSUnit, *, client: ZatcaClient | None = None) -> dict:
    """Send one signed sample of every document type the unit issues to ZATCA's compliance API.

    The samples are signed with the COMPLIANCE certificate and chained on a throwaway ICV/PIH chain;
    the unit's real icv_counter / last_invoice_hash are never touched. Each result is written to
    OnboardingLog. Warnings are fine (and stored); any error fails the step. All documents are
    always sent, so one run shows every problem.

    Returns {"passed": True, "results": [...]} and sets status compliance_checked; on failure raises
    OnboardingError whose payload carries the same `results`.
    """
    failure = None
    with transaction.atomic():
        unit = _lock(egs_unit)
        if not unit.is_active:
            raise OnboardingError("egs_unit_inactive")
        if unit.onboarding_status not in (Status.COMPLIANCE_CSID, Status.COMPLIANCE_CHECKED) or not (
            unit.compliance_csid_token and unit.compliance_csid_secret
        ):
            raise OnboardingError("compliance_csid_required", status=unit.onboarding_status)

        zatca = client or ZatcaClient(unit.organization)
        results: list[dict] = []
        try:
            material = zatca_signing.material_for(unit, use="compliance")
            icv, pih = zatca_samples.initial_chain()
            for sample in zatca_samples.build_samples(unit):
                icv += 1
                invoice = sample.invoice
                invoice.icv, invoice.pih = icv, pih
                signed, invoice_hash, signature = zatca_signing.sign_invoice(build_invoice_xml(invoice), material)
                qr = zatca_signing.build_qr(invoice, invoice_hash, signature, material)
                signed = zatca_signing.embed_qr(signed, qr)
                pih = invoice_hash  # throwaway chain

                check = zatca.compliance_check_invoice(
                    unit.compliance_csid_token,
                    unit.compliance_csid_secret,
                    invoice_hash=invoice_hash,
                    uuid=str(invoice.uuid),
                    invoice_b64=base64.b64encode(signed.encode("utf-8")).decode("ascii"),
                )
                results.append(
                    {
                        "document": sample.label,
                        "uuid": str(invoice.uuid),
                        "invoice_hash": invoice_hash,
                        "passed": check.passed,
                        "status": check.status,
                        "http_status": check.http_status,
                        "reporting_status": check.reporting_status,
                        "clearance_status": check.clearance_status,
                        "warnings": check.warnings,
                        "errors": check.errors,
                    }
                )
                _log(
                    unit,
                    Step.COMPLIANCE_CHECK,
                    success=check.passed,
                    request_summary={**(check.call.request_summary if check.call else {}), "document": sample.label},
                    status_code=check.http_status,
                    response_body=check.call.response_body if check.call else None,
                )
        except ZatcaError as exc:
            failure = _error_from_zatca(exc)
            call = exc.call
            _log(
                unit,
                Step.COMPLIANCE_CHECK,
                success=False,
                request_summary=call.request_summary if call else {},
                status_code=call.status_code if call else None,
                response_body=call.response_body if call else failure.payload,
            )
        except (XMLBuildError, zatca_signing.SigningError) as exc:
            failure = OnboardingError("compliance_sample_failed", detail=str(exc))
            _log(unit, Step.COMPLIANCE_CHECK, success=False, response_body=failure.payload)

        if failure is None and all(r["passed"] for r in results):
            unit.onboarding_status = Status.COMPLIANCE_CHECKED
            unit.onboarding_error = None
            unit.save(update_fields=["onboarding_status", "onboarding_error", "updated_at"])
            logger.info("EGS unit %s: %s compliance checks passed", unit.pk, len(results))
        else:
            if failure is None:
                failure = OnboardingError("compliance_checks_failed")
            failure.extra = {"results": results}
            unit.onboarding_error = failure.payload
            unit.save(update_fields=["onboarding_error", "updated_at"])
            logger.warning("EGS unit %s: compliance checks failed (%s)", unit.pk, failure.code)
    if failure is not None:
        raise failure
    return {"passed": True, "results": results}


# --- Step 4: Production CSID -------------------------------------------------------------------


def obtain_production_csid(egs_unit: EGSUnit, *, client: ZatcaClient | None = None) -> EGSUnit:
    """Exchange the compliance requestID for the Production CSID. Completes onboarding.

    Requires status compliance_checked. Stores the production token/secret (encrypted) and the
    production certificate, sets status production_csid and onboarded_at. From now on invoices are
    signed with the production certificate.
    """
    failure = None
    with transaction.atomic():
        unit = _lock(egs_unit)
        if not unit.is_active:
            raise OnboardingError("egs_unit_inactive")
        if unit.onboarding_status != Status.COMPLIANCE_CHECKED or not unit.compliance_request_id:
            raise OnboardingError("compliance_checks_required", status=unit.onboarding_status)

        zatca = client or ZatcaClient(unit.organization)
        try:
            result = zatca.request_production_csid(
                unit.compliance_csid_token, unit.compliance_csid_secret, compliance_request_id=unit.compliance_request_id
            )
            try:
                cert = crypto.parse_certificate(result.binary_security_token)
            except ValueError as exc:
                raise ZatcaInvalidResponseError(
                    "binarySecurityToken is not a valid certificate.", status_code=result.call.status_code
                ).with_call(result.call) from exc
        except ZatcaError as exc:
            failure = _error_from_zatca(exc)
            call = exc.call
            unit.onboarding_error = failure.payload
            unit.save(update_fields=["onboarding_error", "updated_at"])
            _log(
                unit,
                Step.PRODUCTION_CSID,
                success=False,
                request_summary=call.request_summary if call else {},
                status_code=call.status_code if call else None,
                response_body=call.response_body if call else None,
            )
            logger.warning("EGS unit %s: production CSID failed (%s)", unit.pk, failure.code)
        else:
            unit.production_csid_token = result.binary_security_token
            unit.production_csid_secret = result.secret
            unit.certificate = cert["pem"]
            unit.certificate_expires_at = cert["not_valid_after"]
            unit.onboarding_status = Status.PRODUCTION_CSID
            unit.onboarding_error = None
            unit.onboarded_at = timezone.now()
            # New credentials: a queue paused by a 401 ("credentials need attention") may run again.
            unit.credentials_need_attention = False
            unit.queue_paused_at = None
            unit.queue_pause_reason = ""
            unit.save()
            _log(
                unit,
                Step.PRODUCTION_CSID,
                success=True,
                request_summary=result.call.request_summary,
                status_code=result.call.status_code,
                response_body=result.call.response_body,
            )
            logger.info("EGS unit %s: production CSID issued (requestID %s)", unit.pk, result.request_id)
    if failure is not None:
        raise failure
    return unit


def certificate_info(unit: EGSUnit) -> dict | None:
    """Public certificate details (no secrets) for API responses."""
    if not unit.compliance_csid_token and not unit.production_csid_token:
        return None
    token = unit.production_csid_token or unit.compliance_csid_token
    try:
        cert = crypto.parse_certificate(token)
    except ValueError:
        return None
    return {
        "type": "production" if unit.production_csid_token else "compliance",
        "serial_number": cert["serial_number"],
        "issuer": cert["issuer"],
        "subject": cert["subject"],
        "expires_at": cert["not_valid_after"],
    }


def recent_logs(unit: EGSUnit, limit: int = 20):
    return list(unit.onboarding_logs.order_by("-created_at", "-id")[:limit])
