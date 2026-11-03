"""ZATCA-compliant UBL 2.1 invoice XML (Phase 2).

`build_invoice_xml(invoice)` returns the *unsigned* XML. Everything that signing later fills in is
already present as an empty placeholder, in exactly the position the signed document has it:

- ``ext:UBLExtensions``  (empty ExtensionContent; the XAdES signature goes here)
- ``cac:Signature``      (static reference, stays as is)
- the ``QR`` AdditionalDocumentReference (empty EmbeddedDocumentBinaryObject; filled after signing)

These three are exactly what the invoice hash removes (see signing.compute_invoice_hash), so the
hash of the unsigned document equals the hash of the signed one, whitespace included.

All values are set through lxml (``.text`` / attributes), never by string concatenation, so
everything is escaped. Characters that are illegal in XML 1.0 are dropped from free text.

Element order follows the UBL 2.1 Invoice schema (the validator is order-sensitive).
"""
import re
from decimal import ROUND_HALF_UP, Decimal

from lxml import etree

from .. import calculations

NS_INVOICE = "urn:oasis:names:specification:ubl:schema:xsd:Invoice-2"
NS_CAC = "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2"
NS_CBC = "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2"
NS_EXT = "urn:oasis:names:specification:ubl:schema:xsd:CommonExtensionComponents-2"

NSMAP = {None: NS_INVOICE, "cac": NS_CAC, "cbc": NS_CBC, "ext": NS_EXT}

SIGNATURE_ID = "urn:oasis:names:specification:ubl:signature:Invoice"
SIGNATURE_METHOD = "urn:oasis:names:specification:ubl:dsig:enveloped:xades"
EXTENSION_URI = "urn:oasis:names:specification:ubl:dsig:enveloped:xades"

# InvoiceTypeCode/@name = NNPNESB: 2 digits transaction type (01 standard, 02 simplified), then
# 1-digit flags: third party, nominal, exports, summary, self-billed. We only issue plain invoices.
TYPE_CODE_NAMES = {"standard": "0100000", "simplified": "0200000"}

_XML_ILLEGAL = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f￾￿]")
_SIX_PLACES = Decimal("0.000001")


class XMLBuildError(ValueError):
    """The invoice cannot be turned into ZATCA XML. `code` is stable for callers/tests."""

    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code


# --- Formatting ---------------------------------------------------------------------------------


def fmt_amount(value) -> str:
    """Always two decimals (ROUND_HALF_UP), e.g. "15.00"."""
    return str(calculations.money(value))


def fmt_quantity(value) -> str:
    """Quantities use six decimals in ZATCA's samples ("33.000000")."""
    return str(Decimal(value).quantize(_SIX_PLACES, rounding=ROUND_HALF_UP))


def fmt_price(value) -> str:
    """Unit price: at least two decimals, up to six, trailing zeros trimmed ("3.00", "0.125")."""
    text = str(Decimal(value).quantize(_SIX_PLACES, rounding=ROUND_HALF_UP))
    whole, _, frac = text.partition(".")
    return f"{whole}.{frac.rstrip('0').ljust(2, '0')}"


def clean(text) -> str:
    return _XML_ILLEGAL.sub("", str(text))


# --- lxml helpers -------------------------------------------------------------------------------


_PREFIX_NS = {"cac": NS_CAC, "cbc": NS_CBC, "ext": NS_EXT}


def _q(prefix: str, name: str) -> str:
    return f"{{{_PREFIX_NS[prefix]}}}{name}"


def _el(parent, prefix: str, tag: str, text=None, /, **attrs):
    element = etree.SubElement(parent, _q(prefix, tag))
    if text is not None:
        element.text = clean(text)
    for key, value in attrs.items():
        element.set(key, clean(value))
    return element


def _amount(parent, name: str, value, currency: str):
    return _el(parent, "cbc", name, fmt_amount(value), currencyID=currency)


def _tax_category(parent, name: str, category: str, percent, *, reason_code=None, reason_text=None):
    """cac:TaxCategory / cac:ClassifiedTaxCategory. Exemption reason only on the document-level ones."""
    cat = _el(parent, "cac", name)
    _el(cat, "cbc", "ID", category, schemeID="UN/ECE 5305", schemeAgencyID="6")
    _el(cat, "cbc", "Percent", fmt_amount(percent))
    if reason_code:
        _el(cat, "cbc", "TaxExemptionReasonCode", reason_code)
    if reason_text:
        _el(cat, "cbc", "TaxExemptionReason", reason_text)
    scheme = _el(cat, "cac", "TaxScheme")
    _el(scheme, "cbc", "ID", "VAT", schemeID="UN/ECE 5153", schemeAgencyID="6")
    return cat


def invoice_lines(invoice) -> list:
    """Lines of a saved invoice, or of an unsaved sample (compliance checks) that carries `_sample_lines`."""
    sample = getattr(invoice, "_sample_lines", None)
    if sample is not None:
        return list(sample)
    return list(invoice.lines.all())


# --- Parties ------------------------------------------------------------------------------------


def _postal_address(parent, *, street, building, district, city, postal_code, country, additional_number="", province=""):
    address = _el(parent, "cac", "PostalAddress")
    _el(address, "cbc", "StreetName", street)
    _el(address, "cbc", "BuildingNumber", building)
    if additional_number:
        _el(address, "cbc", "PlotIdentification", additional_number)  # KSA-23 "additional number"
    _el(address, "cbc", "CitySubdivisionName", district)
    _el(address, "cbc", "CityName", city)
    _el(address, "cbc", "PostalZone", postal_code)
    if province:
        _el(address, "cbc", "CountrySubentity", province)
    _el(_el(address, "cac", "Country"), "cbc", "IdentificationCode", country)


def _supplier(root, invoice):
    org = invoice.organization
    party = _el(_el(root, "cac", "AccountingSupplierParty"), "cac", "Party")
    _el(_el(party, "cac", "PartyIdentification"), "cbc", "ID", org.commercial_registration_number, schemeID="CRN")
    _postal_address(
        party,
        street=org.street,
        building=org.building_number,
        district=org.district,
        city=org.city,
        postal_code=org.postal_code,
        country=org.country_code or "SA",
        additional_number=org.additional_number,
        province=org.province,
    )
    tax = _el(party, "cac", "PartyTaxScheme")
    _el(tax, "cbc", "CompanyID", org.vat_number)
    _el(_el(tax, "cac", "TaxScheme"), "cbc", "ID", "VAT")
    _el(_el(party, "cac", "PartyLegalEntity"), "cbc", "RegistrationName", org.name)


def _customer(root, invoice):
    party = _el(_el(root, "cac", "AccountingCustomerParty"), "cac", "Party")
    if invoice.invoice_type == "standard":
        if not (invoice.buyer_name and invoice.buyer_vat_number):
            raise XMLBuildError("buyer_incomplete", "Standard invoices need the buyer name and VAT number.")
    if invoice.buyer_crn:
        _el(_el(party, "cac", "PartyIdentification"), "cbc", "ID", invoice.buyer_crn, schemeID="CRN")
    if invoice.buyer_street or invoice.buyer_city:
        _postal_address(
            party,
            street=invoice.buyer_street or "",
            building=invoice.buyer_building_number or "",
            district=invoice.buyer_district or "",
            city=invoice.buyer_city or "",
            postal_code=invoice.buyer_postal_code or "",
            country=invoice.buyer_country_code or "SA",
            additional_number=invoice.buyer_additional_number or "",
            province=invoice.buyer_province or "",
        )
    if invoice.buyer_vat_number:
        tax = _el(party, "cac", "PartyTaxScheme")
        _el(tax, "cbc", "CompanyID", invoice.buyer_vat_number)
        _el(_el(tax, "cac", "TaxScheme"), "cbc", "ID", "VAT")
    if invoice.buyer_name:
        _el(_el(party, "cac", "PartyLegalEntity"), "cbc", "RegistrationName", invoice.buyer_name)


# --- Tax grouping -------------------------------------------------------------------------------


def tax_groups(invoice, lines) -> list[dict]:
    """One group per (category, percent, exemption reason). The document-level allowance reduces the
    first group (validation guarantees that all lines share one category when an allowance exists)."""
    groups: dict = {}
    for line in lines:
        key = (
            line.tax_category,
            calculations.money(line.tax_percent),
            line.exemption_reason_code or "",
            line.exemption_reason_text or "",
        )
        groups[key] = groups.get(key, calculations.ZERO) + line.line_extension_amount
    result = []
    for index, ((category, percent, code, text), taxable) in enumerate(groups.items()):
        if index == 0 and invoice.allowance_total:
            taxable -= invoice.allowance_total
        result.append(
            {
                "category": category,
                "percent": percent,
                "reason_code": code,
                "reason_text": text,
                "taxable": calculations.money(taxable),
                "tax": calculations.money(taxable * percent / Decimal(100)),
            }
        )
    return result


# --- Builder ------------------------------------------------------------------------------------


def build_invoice_xml(invoice) -> str:
    """Unsigned ZATCA UBL 2.1 XML for `invoice` (needs invoice.icv and invoice.pih to be set)."""
    if invoice.icv is None or not invoice.pih:
        raise XMLBuildError("chain_not_set", "icv and pih must be set before building the XML.")
    currency = invoice.currency
    if currency != "SAR":
        raise XMLBuildError("unsupported_currency", "Only SAR invoices are supported.")
    lines = invoice_lines(invoice)
    if not lines:
        raise XMLBuildError("no_lines", "An invoice needs at least one line.")
    is_note = invoice.document_type != "invoice"
    if is_note and not (invoice.billing_reference and invoice.instruction_note):
        raise XMLBuildError("note_fields_missing", "Credit/debit notes need billing_reference and instruction_note.")

    root = etree.Element(_q_invoice("Invoice"), nsmap=NSMAP)

    # Placeholder for the XAdES signature (see module docstring).
    extension = _el(_el(root, "ext", "UBLExtensions"), "ext", "UBLExtension")
    _el(extension, "ext", "ExtensionURI", EXTENSION_URI)
    _el(extension, "ext", "ExtensionContent")

    _el(root, "cbc", "ProfileID", "reporting:1.0")
    _el(root, "cbc", "ID", invoice.invoice_number)
    _el(root, "cbc", "UUID", str(invoice.uuid))
    _el(root, "cbc", "IssueDate", invoice.issue_date.isoformat())
    _el(root, "cbc", "IssueTime", invoice.issue_time.strftime("%H:%M:%S"))
    _el(
        root,
        "cbc",
        "InvoiceTypeCode",
        invoice.document_type_code,
        name=TYPE_CODE_NAMES[invoice.invoice_type],
    )
    _el(root, "cbc", "DocumentCurrencyCode", currency)
    _el(root, "cbc", "TaxCurrencyCode", "SAR")

    if is_note:
        reference = _el(_el(root, "cac", "BillingReference"), "cac", "InvoiceDocumentReference")
        _el(reference, "cbc", "ID", invoice.billing_reference)

    icv = _el(root, "cac", "AdditionalDocumentReference")
    _el(icv, "cbc", "ID", "ICV")
    _el(icv, "cbc", "UUID", str(invoice.icv))

    pih = _el(root, "cac", "AdditionalDocumentReference")
    _el(pih, "cbc", "ID", "PIH")
    _el(_el(pih, "cac", "Attachment"), "cbc", "EmbeddedDocumentBinaryObject", invoice.pih, mimeCode="text/plain")

    qr = _el(root, "cac", "AdditionalDocumentReference")
    _el(qr, "cbc", "ID", "QR")
    _el(_el(qr, "cac", "Attachment"), "cbc", "EmbeddedDocumentBinaryObject", mimeCode="text/plain")

    signature = _el(root, "cac", "Signature")
    _el(signature, "cbc", "ID", SIGNATURE_ID)
    _el(signature, "cbc", "SignatureMethod", SIGNATURE_METHOD)

    _supplier(root, invoice)
    _customer(root, invoice)

    delivery = _el(root, "cac", "Delivery")
    # No LatestDeliveryDate: BR-KSA-36 requires it to be strictly later than the supply date, and it is optional.
    _el(delivery, "cbc", "ActualDeliveryDate", invoice.issue_date.isoformat())

    payment = _el(root, "cac", "PaymentMeans")
    _el(payment, "cbc", "PaymentMeansCode", "10")  # 10 = cash; the codelist value is not validated against reality
    if is_note:
        _el(payment, "cbc", "InstructionNote", invoice.instruction_note)

    groups = tax_groups(invoice, lines)

    if invoice.allowance_total:
        first = groups[0]
        allowance = _el(root, "cac", "AllowanceCharge")
        _el(allowance, "cbc", "ChargeIndicator", "false")
        _el(allowance, "cbc", "AllowanceChargeReason", "discount")
        _amount(allowance, "Amount", invoice.allowance_total, currency)
        _tax_category(
            allowance,
            "TaxCategory",
            first["category"],
            first["percent"],
            reason_code=first["reason_code"],
            reason_text=first["reason_text"],
        )

    # Two TaxTotal elements, as in ZATCA's samples: the plain total in the tax currency, then the
    # same amount with the per-category breakdown.
    _amount(_el(root, "cac", "TaxTotal"), "TaxAmount", invoice.tax_amount, "SAR")
    detailed = _el(root, "cac", "TaxTotal")
    _amount(detailed, "TaxAmount", invoice.tax_amount, "SAR")
    for group in groups:
        subtotal = _el(detailed, "cac", "TaxSubtotal")
        _amount(subtotal, "TaxableAmount", group["taxable"], currency)
        _amount(subtotal, "TaxAmount", group["tax"], currency)
        _tax_category(
            subtotal,
            "TaxCategory",
            group["category"],
            group["percent"],
            reason_code=group["reason_code"],
            reason_text=group["reason_text"],
        )

    total = _el(root, "cac", "LegalMonetaryTotal")
    _amount(total, "LineExtensionAmount", invoice.line_extension_amount, currency)
    _amount(total, "TaxExclusiveAmount", invoice.tax_exclusive_amount, currency)
    _amount(total, "TaxInclusiveAmount", invoice.tax_inclusive_amount, currency)
    _amount(total, "AllowanceTotalAmount", invoice.allowance_total or 0, currency)
    _amount(total, "PrepaidAmount", 0, currency)
    _amount(total, "PayableAmount", invoice.payable_amount, currency)

    for line in lines:
        _invoice_line(root, line, currency)

    etree.indent(root, space="    ")
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + etree.tostring(root, encoding="unicode")


def _q_invoice(name: str) -> str:
    return f"{{{NS_INVOICE}}}{name}"


def _invoice_line(root, line, currency: str):
    element = _el(root, "cac", "InvoiceLine")
    _el(element, "cbc", "ID", line.line_number)
    _el(element, "cbc", "InvoicedQuantity", fmt_quantity(line.quantity), unitCode="PCE")
    _amount(element, "LineExtensionAmount", line.line_extension_amount, currency)
    if line.discount:
        allowance = _el(element, "cac", "AllowanceCharge")
        _el(allowance, "cbc", "ChargeIndicator", "false")
        _el(allowance, "cbc", "AllowanceChargeReason", "discount")
        _amount(allowance, "Amount", line.discount, currency)
    tax_total = _el(element, "cac", "TaxTotal")
    _amount(tax_total, "TaxAmount", line.tax_amount, currency)
    _amount(tax_total, "RoundingAmount", line.rounding_amount, currency)
    item = _el(element, "cac", "Item")
    _el(item, "cbc", "Name", line.name)
    classified = _el(item, "cac", "ClassifiedTaxCategory")
    _el(classified, "cbc", "ID", line.tax_category)
    _el(classified, "cbc", "Percent", fmt_amount(line.tax_percent))
    _el(_el(classified, "cac", "TaxScheme"), "cbc", "ID", "VAT")
    _el(_el(element, "cac", "Price"), "cbc", "PriceAmount", fmt_price(line.unit_price), currencyID=currency)
