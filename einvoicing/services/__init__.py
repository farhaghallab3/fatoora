"""Business logic for e-invoicing. Views and serializers call into here."""
from django.db import IntegrityError, transaction

from ..models import EGSUnit, Invoice, InvoiceLine


class EGSUnitError(Exception):
    def __init__(self, code: str, **params):
        super().__init__(code)
        self.code = code
        self.params = params


# --- EGS units ---------------------------------------------------------------------------------


def resolve_egs_unit(organization, egs_unit_id: int | None, invoice_type: str) -> EGSUnit:
    """Pick the EGS unit for a new invoice. Always scoped to the organization."""
    units = list(EGSUnit.objects.filter(organization=organization, is_active=True))
    if egs_unit_id is not None:
        unit = next((u for u in units if u.pk == egs_unit_id), None)
        if unit is None:
            raise EGSUnitError("egs_unit_not_found")
    else:
        if not units:
            raise EGSUnitError("no_egs_unit")
        candidates = [u for u in units if u.supports(invoice_type)] or units
        if len(candidates) > 1:
            raise EGSUnitError("egs_unit_required")
        unit = candidates[0]
    if not unit.supports(invoice_type):
        raise EGSUnitError("egs_unit_invoice_type", invoice_type=invoice_type)
    return unit


def egs_unit_has_invoices(unit: EGSUnit) -> bool:
    return unit.invoices.exists()


def reserve_icv(egs_unit_id: int) -> tuple[int, str]:
    """Atomically increment the unit's ICV and return (new_icv, previous_invoice_hash).

    Must be called inside the transaction that signs the invoice and later calls
    advance_chain(), so the row lock is held until the chain is updated. Concurrent callers
    block on SELECT ... FOR UPDATE, so ICVs are never duplicated or skipped.
    """
    if not transaction.get_connection().in_atomic_block:
        raise RuntimeError("reserve_icv() must be called inside transaction.atomic().")
    unit = EGSUnit.objects.select_for_update().get(pk=egs_unit_id)
    unit.icv_counter += 1
    unit.save(update_fields=["icv_counter", "updated_at"])
    return unit.icv_counter, unit.last_invoice_hash


def advance_chain(egs_unit_id: int, invoice_hash: str) -> None:
    """Record the hash of the invoice just signed as the next invoice's PIH."""
    EGSUnit.objects.filter(pk=egs_unit_id).update(last_invoice_hash=invoice_hash)


# --- Invoices ----------------------------------------------------------------------------------


def find_existing_invoice(organization, external_id) -> Invoice | None:
    if not external_id or not isinstance(external_id, str):
        return None
    return Invoice.objects.filter(organization=organization, external_id=external_id).first()


def create_invoice(organization, data: dict, raw_payload: dict, *, is_demo: bool = False) -> tuple[Invoice, bool]:
    """Save a validated payload as Invoice + lines with status "validated".

    Idempotent on (organization, external_id): returns (invoice, created). If a concurrent
    request created the same external_id first, that invoice is returned with created=False.
    """
    totals = data["totals"]
    buyer = data.get("buyer") or {}
    try:
        with transaction.atomic():
            invoice = Invoice.objects.create(
                organization=organization,
                egs_unit=data["egs_unit"],
                external_id=data["external_id"],
                invoice_number=data["invoice_number"],
                invoice_type=data["invoice_type"],
                document_type=data["document_type"],
                issue_date=data["issue_date"],
                issue_time=data["issue_time"],
                currency=data["currency"],
                buyer_name=buyer.get("name") or None,
                buyer_vat_number=buyer.get("vat_number") or None,
                buyer_crn=buyer.get("crn") or None,
                buyer_street=buyer.get("street") or None,
                buyer_building_number=buyer.get("building_number") or None,
                buyer_city=buyer.get("city") or None,
                buyer_district=buyer.get("district") or None,
                buyer_additional_number=buyer.get("additional_number") or None,
                buyer_province=buyer.get("province") or None,
                buyer_postal_code=buyer.get("postal_code") or None,
                buyer_country_code=buyer.get("country_code") if buyer else None,
                billing_reference=data.get("billing_reference") or None,
                instruction_note=data.get("instruction_note") or None,
                status=Invoice.Status.VALIDATED,
                submit_disabled=data.get("auto_submit") is False,  # explicit opt-out at creation
                raw_payload=raw_payload,
                is_demo=is_demo,
                **totals.as_dict(),
            )
            InvoiceLine.objects.bulk_create(
                [
                    InvoiceLine(
                        invoice=invoice,
                        line_number=number,
                        name=line["name"],
                        quantity=line["quantity"],
                        unit_price=line["unit_price"],
                        discount=line.get("discount") or 0,
                        tax_category=line["tax_category"],
                        tax_percent=line["tax_percent"],
                        exemption_reason_code=line.get("exemption_reason_code"),
                        exemption_reason_text=line.get("exemption_reason_text"),
                        line_extension_amount=amounts.line_extension_amount,
                        tax_amount=amounts.tax_amount,
                        rounding_amount=amounts.rounding_amount,
                    )
                    for number, (line, amounts) in enumerate(zip(data["lines"], totals.lines), start=1)
                ]
            )
    except IntegrityError:
        existing = find_existing_invoice(organization, data["external_id"])
        if existing is None:
            raise
        return existing, False
    return invoice, True
