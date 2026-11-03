"""Sign a validated invoice and chain it (ICV / PIH).

One transaction does everything that touches the chain:

    lock invoice → reserve_icv (locks the EGS unit row) → set icv + pih → build XML → sign → QR
    → save → advance_chain(new hash)

If any step raises, the transaction rolls back, so the ICV counter and the last hash are exactly
as before. An invoice that already has signed XML is never signed again: its ICV/PIH/hash are part
of the chain and ZATCA is sent the *same* bytes on every retry (Phase 4).
"""
import logging

from django.db import transaction

from core.errors import bilingual

from django.utils import timezone

from ..models import EGSUnit, Invoice
from ..zatca import signing as zatca_signing
from ..zatca.xml_builder import XMLBuildError, build_invoice_xml
from billing import services as billing

from . import advance_chain, reserve_icv, submission, webhooks

logger = logging.getLogger(__name__)

HTTP_STATUS = {
    "egs_unit_not_onboarded": 409,
    "quota_exceeded": 402,
    "subscription_inactive": 402,
    "invoice_not_signable": 409,
    "xml_build_failed": 422,
    "signing_failed": 500,
}


class SigningServiceError(Exception):
    def __init__(self, code: str, **params):
        super().__init__(code)
        self.code = code
        self.params = params
        self.http_status = HTTP_STATUS.get(code, 400)

    @property
    def payload(self) -> dict:
        return bilingual(self.code, **self.params)


def is_onboarded(unit: EGSUnit) -> bool:
    return (
        unit.onboarding_status == EGSUnit.OnboardingStatus.PRODUCTION_CSID
        and bool(unit.production_csid_token)
        and unit.onboarded_at is not None
    )


def sign_and_store(invoice: Invoice, *, submit: bool = True) -> Invoice:
    """Sign `invoice` with its EGS unit's production certificate. Returns the (re-read) invoice.

    Already-signed invoices are returned unchanged (never re-signed). Submission is the default: with submit=True the
    invoice is also queued for ZATCA (clearance / reporting) once the transaction has committed (for an already
    signed invoice that only requests the submission). submit=False records `submit_disabled` so that neither the
    queue nor crash recovery sends it until someone calls /submit/.
    """
    with transaction.atomic():
        locked = (
            Invoice.objects.select_for_update(of=("self",))
            .select_related("organization", "egs_unit")
            .get(pk=invoice.pk, organization_id=invoice.organization_id)
        )
        if locked.xml_signed:
            if submit and locked.status in (Invoice.Status.SIGNED, Invoice.Status.SUBMITTING):
                locked = submission.request_submission(locked)
            return locked
        if locked.status != Invoice.Status.VALIDATED:
            raise SigningServiceError("invoice_not_signable", status=locked.status)

        unit = locked.egs_unit
        if not is_onboarded(unit):
            raise SigningServiceError("egs_unit_not_onboarded")
        try:
            material = zatca_signing.material_for(unit, use="production")
        except (zatca_signing.SigningError, ValueError) as exc:
            logger.exception("Invoice %s: cannot load signing material", locked.uuid)
            raise SigningServiceError("signing_failed") from exc

        # Plan quota: counts this invoice (row-locked counter, same transaction, so a failure below rolls it back).
        # Only SIGNING is metered. Submitting an already signed invoice is never blocked (see billing/services.py).
        try:
            billing.reserve_signing(locked.organization)
        except billing.BillingError as exc:
            raise SigningServiceError(exc.code, **exc.params) from exc

        icv, pih = reserve_icv(unit.pk)
        locked.icv, locked.pih = icv, pih
        try:
            xml_unsigned = build_invoice_xml(locked)
            xml_signed, invoice_hash, signature = zatca_signing.sign_invoice(xml_unsigned, material)
            qr = zatca_signing.build_qr(locked, invoice_hash, signature, material)
            xml_signed = zatca_signing.embed_qr(xml_signed, qr)
        except XMLBuildError as exc:
            raise SigningServiceError("xml_build_failed", detail=str(exc)) from exc
        except zatca_signing.SigningError as exc:
            logger.exception("Invoice %s: signing failed", locked.uuid)
            raise SigningServiceError("signing_failed") from exc

        locked.xml_unsigned = xml_unsigned
        locked.xml_signed = xml_signed
        locked.invoice_hash = invoice_hash
        locked.qr_code = qr
        locked.status = Invoice.Status.SIGNED
        locked.signed_at = timezone.now()
        locked.submit_disabled = not submit
        if submit:
            locked.submit_requested_at = locked.signed_at
        locked.save(
            update_fields=[
                "icv", "pih", "xml_unsigned", "xml_signed", "invoice_hash", "qr_code", "status",
                "signed_at", "submit_requested_at", "submit_disabled", "updated_at",
            ]
        )
        advance_chain(unit.pk, invoice_hash)
        webhooks.emit(locked, "invoice.signed")
        if submit:
            submission.schedule_submission(locked.pk)
    logger.info("Invoice %s signed (ICV %s)", locked.uuid, locked.icv)
    return locked
