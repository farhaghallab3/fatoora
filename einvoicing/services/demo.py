"""Demo ("send test invoice") invoices: a payload built on the server, then pushed through the SAME path as an API invoice
(InvoiceCreateSerializer validation -> create_invoice -> sign_and_store -> submission). Nothing here signs or submits
anything itself, so a demo invoice is validated, chained, counted against the plan and sent to ZATCA like any other.

Allowed only for sandbox and simulation organizations (never production): see the `demo` action in views.py.
"""
from decimal import Decimal

from django.utils import timezone

from .. import calculations

DEMO_ENVIRONMENTS = ("sandbox", "simulation")

# A complete sample buyer for standard (B2B) invoices: valid VAT number, full national address.
SAMPLE_BUYER = {
    "name": "شركة العميل التجريبية للتجارة",
    "vat_number": "300000000000003",
    "street": "طريق الملك فهد",
    "building_number": "1234",
    "additional_number": "5678",
    "district": "العليا",
    "city": "الرياض",
    "province": "منطقة الرياض",
    "postal_code": "12345",
    "country_code": "SA",
}
# Used when the seller itself has the sample buyer's VAT number (a buyer must differ from the seller: BR-CUSTOM-VALIDATION-01).
ALTERNATIVE_BUYER_VAT = "311111111100003"


def sample_buyer(seller_vat_number: str) -> dict:
    buyer = dict(SAMPLE_BUYER)
    if buyer["vat_number"] == seller_vat_number:
        buyer["vat_number"] = ALTERNATIVE_BUYER_VAT
    return buyer


def _text(value) -> str:
    return format(value, "f") if isinstance(value, Decimal) else str(value)


def build_payload(organization, validated: dict, now=None) -> dict:
    """The JSON an API client would have sent, with the totals calculated here and an auto-generated id."""
    now = timezone.localtime(now or timezone.now())
    invoice_type = validated["invoice_type"]
    lines = []
    for line in validated["lines"]:
        item = {
            "name": line["name"],
            "quantity": _text(line["quantity"]),
            "unit_price": _text(line["unit_price"]),
            "discount": _text(line.get("discount") or Decimal("0")),
            "tax_category": line["tax_category"],
            "tax_percent": _text(line["tax_percent"]),
        }
        for optional in ("exemption_reason_code", "exemption_reason_text"):
            if line.get(optional):
                item[optional] = line[optional]
        lines.append(item)
    totals = calculations.calculate_totals(validated["lines"])
    identifier = f"DEMO-{now.strftime('%Y%m%d%H%M%S%f')[:17]}"  # DEMO-<timestamp to the millisecond>
    payload = {
        "external_id": identifier,
        "invoice_number": identifier,
        "invoice_type": invoice_type,
        "document_type": "invoice",
        "issue_date": now.date().isoformat(),
        "issue_time": now.strftime("%H:%M:%S"),
        "currency": "SAR",
        "lines": lines,
        "auto_submit": True,
        **{name: _text(value) for name, value in totals.as_dict().items()},
    }
    if validated.get("egs_unit_id") is not None:
        payload["egs_unit_id"] = validated["egs_unit_id"]
    if invoice_type == "standard":
        payload["buyer"] = {k: v for k, v in (validated.get("buyer") or sample_buyer(organization.vat_number)).items() if v not in (None, "")}
    return payload
