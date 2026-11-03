"""Sample documents for ZATCA's compliance checks.

ZATCA wants one signed sample of every document type the EGS will issue before it grants the
Production CSID: standard and/or simplified x invoice, credit note, debit note. The samples are
built in memory (unsaved model instances, never written to the database) and chained on a
throwaway ICV/PIH chain that starts from ZATCA's initial PIH, so the unit's real chain is untouched.
"""
import uuid as uuid_module
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from .. import calculations
from ..constants import INITIAL_PIH
from ..models import EGSUnit, Invoice, InvoiceLine

RIYADH = timezone(timedelta(hours=3))

DOCUMENT_ORDER = (
    (Invoice.DocumentType.INVOICE, "invoice"),
    (Invoice.DocumentType.CREDIT_NOTE, "credit_note"),
    (Invoice.DocumentType.DEBIT_NOTE, "debit_note"),
)

SAMPLE_BUYER = {
    "buyer_name": "Sample Buyer Company",
    "buyer_vat_number": "399999999800003",
    "buyer_crn": "1010010001",
    "buyer_street": "Prince Sultan Street",
    "buyer_building_number": "2322",
    "buyer_city": "Jeddah",
    "buyer_district": "Al Rawdah",
    "buyer_additional_number": "9012",
    "buyer_province": "Makkah Region",
    "buyer_postal_code": "23435",
    "buyer_country_code": "SA",
}


@dataclass
class SampleDocument:
    label: str  # e.g. "standard_credit_note"
    invoice: Invoice  # unsaved; carries _sample_lines


def invoice_types_for(unit: EGSUnit) -> list[str]:
    if unit.invoice_types == EGSUnit.InvoiceTypes.BOTH:
        return ["standard", "simplified"]
    return [unit.invoice_types.removesuffix("_only")]


def build_samples(unit: EGSUnit, *, now: datetime | None = None) -> list[SampleDocument]:
    """Unsaved sample invoices (without icv/pih) for every document type this unit issues."""
    now = (now or datetime.now(RIYADH)).astimezone(RIYADH)
    samples = []
    for invoice_type in invoice_types_for(unit):
        base_number = f"SAMPLE-{invoice_type[:3].upper()}-{now:%H%M%S}"
        for position, (document_type, name) in enumerate(DOCUMENT_ORDER, start=1):
            samples.append(
                SampleDocument(
                    label=f"{invoice_type}_{name}",
                    invoice=_sample_invoice(unit, invoice_type, document_type, f"{base_number}-{position}", base_number, now),
                )
            )
    return samples


def _sample_invoice(unit, invoice_type, document_type, number, original_number, now) -> Invoice:
    raw_lines = [
        {
            "quantity": Decimal("2"),
            "unit_price": Decimal("100.00"),
            "discount": Decimal("0"),
            "tax_category": "S",
            "tax_percent": Decimal("15.00"),
        }
    ]
    totals = calculations.calculate_totals(raw_lines)
    is_note = document_type != Invoice.DocumentType.INVOICE
    invoice = Invoice(
        organization=unit.organization,
        egs_unit=unit,
        external_id=number,
        uuid=uuid_module.uuid4(),
        invoice_number=number,
        invoice_type=invoice_type,
        document_type=document_type,
        issue_date=now.date(),
        issue_time=now.time().replace(microsecond=0),
        currency="SAR",
        billing_reference=f"{original_number}-1" if is_note else None,
        instruction_note="Sample document for ZATCA compliance check" if is_note else None,
        **(SAMPLE_BUYER if invoice_type == Invoice.InvoiceType.STANDARD else {}),
        **totals.as_dict(),
    )
    invoice._sample_lines = [
        InvoiceLine(
            invoice=invoice,
            line_number=1,
            name="Sample item",
            quantity=raw["quantity"],
            unit_price=raw["unit_price"],
            discount=raw["discount"],
            tax_category=raw["tax_category"],
            tax_percent=raw["tax_percent"],
            line_extension_amount=amounts.line_extension_amount,
            tax_amount=amounts.tax_amount,
            rounding_amount=amounts.rounding_amount,
        )
        for raw, amounts in zip(raw_lines, totals.lines)
    ]
    return invoice


def initial_chain() -> tuple[int, str]:
    """(icv, pih) before the first sample: the throwaway chain starts like any new EGS unit."""
    return 0, INITIAL_PIH
