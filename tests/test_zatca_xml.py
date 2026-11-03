"""UBL 2.1 builder: structure, escaping, amounts. Plus golden skeletons and the SDK-sample hash check."""
import os
import re
import uuid
from pathlib import Path

import pytest
from lxml import etree

from einvoicing.constants import INITIAL_PIH
from einvoicing.zatca import signing as zs
from einvoicing.zatca.xml_builder import NS_INVOICE, XMLBuildError, build_invoice_xml

pytestmark = pytest.mark.django_db

GOLDEN_DIR = Path(__file__).parent / "golden"
NS = zs.NS


def _prepare(invoice, icv=1, pih=INITIAL_PIH):
    invoice.icv, invoice.pih = icv, pih
    return build_invoice_xml(invoice)


def _root(xml):
    return zs.parse_xml(xml)


def _text(root, path):
    nodes = root.xpath(path, namespaces=NS)
    assert nodes, f"no node for {path}"
    return nodes[0].text


def _skeleton(xml) -> str:
    """Structure without values: indented tags + attribute names (+ values of the codelist-like attributes)."""
    root = _root(xml)
    lines = []

    def walk(element, depth):
        tag = etree.QName(element).localname
        prefix = {zs.NS_CAC: "cac", zs.NS_CBC: "cbc", zs.NS_EXT: "ext"}.get(etree.QName(element).namespace, "")
        attrs = " ".join(f'{k}="{v}"' if k in ("schemeID", "schemeAgencyID", "unitCode", "currencyID", "mimeCode", "name") else k
                         for k, v in sorted(element.attrib.items()))
        lines.append(f"{'  ' * depth}{prefix + ':' if prefix else ''}{tag}{' ' + attrs if attrs else ''}")
        for child in element:
            walk(child, depth + 1)

    walk(root, 0)
    return "\n".join(lines) + "\n"


def _golden(name, xml):
    path = GOLDEN_DIR / f"{name}.skeleton.txt"
    actual = _skeleton(xml)
    if os.environ.get("UPDATE_GOLDEN") or not path.exists():
        GOLDEN_DIR.mkdir(exist_ok=True)
        path.write_text(actual, encoding="utf-8")
    assert actual == path.read_text(encoding="utf-8")


# --- Golden structures (same element order and attributes as ZATCA's sample documents) ------------


def test_golden_simplified_invoice(make_invoice, simplified_payload):
    _golden("simplified_invoice", _prepare(make_invoice(simplified_payload)))


def test_golden_standard_invoice(make_invoice, standard_payload):
    _golden("standard_invoice", _prepare(make_invoice(standard_payload)))


def test_golden_credit_note(make_invoice, standard_payload):
    payload = {**standard_payload, "document_type": "credit_note", "billing_reference": "INV-0001", "instruction_note": "Returned goods"}
    _golden("credit_note", _prepare(make_invoice(payload)))


# --- Header --------------------------------------------------------------------------------------


def test_simplified_invoice_header(make_invoice, simplified_payload):
    invoice = make_invoice(simplified_payload)
    root = _root(_prepare(invoice, icv=7, pih="PREVHASH="))
    assert root.tag == f"{{{NS_INVOICE}}}Invoice"
    assert _text(root, "cbc:ProfileID") == "reporting:1.0"
    assert _text(root, "cbc:ID") == invoice.invoice_number
    assert _text(root, "cbc:UUID") == str(invoice.uuid)
    assert _text(root, "cbc:IssueDate") == "2026-11-02"
    assert _text(root, "cbc:IssueTime") == "14:30:00"
    code = root.find("cbc:InvoiceTypeCode", NS)
    assert (code.text, code.get("name")) == ("388", "0200000")
    assert _text(root, "cbc:DocumentCurrencyCode") == "SAR"
    assert _text(root, "cbc:TaxCurrencyCode") == "SAR"
    assert _text(root, "cac:AdditionalDocumentReference[cbc:ID='ICV']/cbc:UUID") == "7"
    assert _text(root, "cac:AdditionalDocumentReference[cbc:ID='PIH']//cbc:EmbeddedDocumentBinaryObject") == "PREVHASH="
    qr = root.xpath("cac:AdditionalDocumentReference[cbc:ID='QR']//cbc:EmbeddedDocumentBinaryObject", namespaces=NS)[0]
    assert not qr.text and qr.get("mimeCode") == "text/plain"
    assert _text(root, "cac:Signature/cbc:ID") == "urn:oasis:names:specification:ubl:signature:Invoice"
    assert _text(root, "cac:Signature/cbc:SignatureMethod") == "urn:oasis:names:specification:ubl:dsig:enveloped:xades"


def test_root_children_follow_ubl_order(make_invoice, simplified_payload):
    root = _root(_prepare(make_invoice(simplified_payload)))
    names = [etree.QName(c).localname for c in root]
    order = [
        "UBLExtensions", "ProfileID", "ID", "UUID", "IssueDate", "IssueTime", "InvoiceTypeCode", "DocumentCurrencyCode",
        "TaxCurrencyCode", "AdditionalDocumentReference", "AdditionalDocumentReference", "AdditionalDocumentReference",
        "Signature", "AccountingSupplierParty", "AccountingCustomerParty", "Delivery", "PaymentMeans", "TaxTotal",
        "TaxTotal", "LegalMonetaryTotal", "InvoiceLine", "InvoiceLine",
    ]
    assert names == order


def test_standard_invoice_flags_and_buyer(make_invoice, standard_payload):
    root = _root(_prepare(make_invoice(standard_payload)))
    assert root.find("cbc:InvoiceTypeCode", NS).get("name") == "0100000"
    buyer = "cac:AccountingCustomerParty/cac:Party"
    assert _text(root, f"{buyer}/cac:PartyIdentification/cbc:ID") == "1010020000"
    assert _text(root, f"{buyer}/cac:PostalAddress/cbc:StreetName") == "Prince Sultan St"
    assert _text(root, f"{buyer}/cac:PostalAddress/cbc:BuildingNumber") == "4321"
    assert _text(root, f"{buyer}/cac:PostalAddress/cbc:CitySubdivisionName") == "Al Rawdah"
    assert _text(root, f"{buyer}/cac:PostalAddress/cbc:CityName") == "Jeddah"
    assert _text(root, f"{buyer}/cac:PostalAddress/cbc:PostalZone") == "23435"
    assert _text(root, f"{buyer}/cac:PostalAddress/cac:Country/cbc:IdentificationCode") == "SA"
    assert _text(root, f"{buyer}/cac:PartyTaxScheme/cbc:CompanyID") == "399999999900003"
    assert _text(root, f"{buyer}/cac:PartyLegalEntity/cbc:RegistrationName") == "Buyer Co"
    assert _text(root, "cac:Delivery/cbc:ActualDeliveryDate") == "2026-11-02"


def test_supplier_party(make_invoice, simplified_payload):
    root = _root(_prepare(make_invoice(simplified_payload)))
    supplier = "cac:AccountingSupplierParty/cac:Party"
    ident = root.xpath(f"{supplier}/cac:PartyIdentification/cbc:ID", namespaces=NS)[0]
    assert (ident.text, ident.get("schemeID")) == ("1010010000", "CRN")
    assert _text(root, f"{supplier}/cac:PostalAddress/cbc:StreetName") == "King Fahd Road"
    assert _text(root, f"{supplier}/cac:PartyTaxScheme/cbc:CompanyID") == "300000000000003"
    assert _text(root, f"{supplier}/cac:PartyTaxScheme/cac:TaxScheme/cbc:ID") == "VAT"
    assert _text(root, f"{supplier}/cac:PartyLegalEntity/cbc:RegistrationName") == "Acme Trading"


def test_simplified_without_buyer_has_empty_customer_party(make_invoice, simplified_payload):
    root = _root(_prepare(make_invoice(simplified_payload)))
    party = root.xpath("cac:AccountingCustomerParty/cac:Party", namespaces=NS)[0]
    assert len(party) == 0


def test_standard_without_buyer_name_is_refused(make_invoice, standard_payload):
    invoice = make_invoice(standard_payload)
    invoice.buyer_name = None
    with pytest.raises(XMLBuildError) as info:
        _prepare(invoice)
    assert info.value.code == "buyer_incomplete"


@pytest.mark.parametrize("document_type, code", [("credit_note", "381"), ("debit_note", "383")])
def test_notes_have_billing_reference_and_reason(make_invoice, standard_payload, document_type, code):
    payload = {**standard_payload, "document_type": document_type, "billing_reference": "INV-ORIG-9", "instruction_note": "Price correction"}
    root = _root(_prepare(make_invoice(payload)))
    assert root.find("cbc:InvoiceTypeCode", NS).text == code
    assert _text(root, "cac:BillingReference/cac:InvoiceDocumentReference/cbc:ID") == "INV-ORIG-9"
    assert _text(root, "cac:PaymentMeans/cbc:InstructionNote") == "Price correction"


def test_plain_invoice_has_no_billing_reference_or_note(make_invoice, simplified_payload):
    root = _root(_prepare(make_invoice(simplified_payload)))
    assert not root.xpath("cac:BillingReference", namespaces=NS)
    assert not root.xpath("cac:PaymentMeans/cbc:InstructionNote", namespaces=NS)


# --- Amounts and taxes ---------------------------------------------------------------------------


def test_two_tax_totals_and_monetary_total(make_invoice, simplified_payload):
    root = _root(_prepare(make_invoice(simplified_payload)))
    totals = root.xpath("cac:TaxTotal", namespaces=NS)
    assert len(totals) == 2
    first, second = totals
    assert [etree.QName(c).localname for c in first] == ["TaxAmount"]
    assert first.find("cbc:TaxAmount", NS).get("currencyID") == "SAR"
    assert first.find("cbc:TaxAmount", NS).text == "6.00"
    assert second.find("cbc:TaxAmount", NS).text == "6.00"
    subtotal = second.find("cac:TaxSubtotal", NS)
    assert subtotal.find("cbc:TaxableAmount", NS).text == "40.00"
    assert subtotal.find("cbc:TaxAmount", NS).text == "6.00"
    category = subtotal.find("cac:TaxCategory", NS)
    assert category.find("cbc:ID", NS).text == "S" and category.find("cbc:ID", NS).get("schemeID") == "UN/ECE 5305"
    assert category.find("cbc:Percent", NS).text == "15.00"
    assert category.find("cac:TaxScheme/cbc:ID", NS).get("schemeID") == "UN/ECE 5153"

    monetary = "cac:LegalMonetaryTotal/cbc:"
    assert _text(root, monetary + "LineExtensionAmount") == "40.00"
    assert _text(root, monetary + "TaxExclusiveAmount") == "40.00"
    assert _text(root, monetary + "TaxInclusiveAmount") == "46.00"
    assert _text(root, monetary + "AllowanceTotalAmount") == "0.00"
    assert _text(root, monetary + "PrepaidAmount") == "0.00"
    assert _text(root, monetary + "PayableAmount") == "46.00"


def test_invoice_lines(make_invoice, simplified_payload):
    root = _root(_prepare(make_invoice(simplified_payload)))
    first, second = root.xpath("cac:InvoiceLine", namespaces=NS)
    assert first.find("cbc:ID", NS).text == "1"
    qty = first.find("cbc:InvoicedQuantity", NS)
    assert (qty.text, qty.get("unitCode")) == ("2.000000", "PCE")
    assert first.find("cbc:LineExtensionAmount", NS).text == "20.00"
    assert first.find("cac:TaxTotal/cbc:TaxAmount", NS).text == "3.00"
    assert first.find("cac:TaxTotal/cbc:RoundingAmount", NS).text == "23.00"
    assert first.find("cac:Item/cbc:Name", NS).text == "Coffee"
    assert first.find("cac:Item/cac:ClassifiedTaxCategory/cbc:Percent", NS).text == "15.00"
    assert first.find("cac:Price/cbc:PriceAmount", NS).text == "10.00"
    assert not first.xpath("cac:AllowanceCharge", namespaces=NS)
    # Second line: 25.50 - 5.50 line discount
    assert second.find("cac:Price/cbc:PriceAmount", NS).text == "25.50"
    assert second.find("cbc:LineExtensionAmount", NS).text == "20.00"
    allowance = second.find("cac:AllowanceCharge", NS)
    assert allowance.find("cbc:ChargeIndicator", NS).text == "false"
    assert allowance.find("cbc:Amount", NS).text == "5.50"


def test_all_money_has_two_decimals_and_sar(make_invoice, simplified_payload):
    root = _root(_prepare(make_invoice(simplified_payload)))
    for el in root.iter():
        if el.get("currencyID") is not None:
            assert el.get("currencyID") == "SAR"
            if etree.QName(el).localname != "PriceAmount":
                assert re.fullmatch(r"-?\d+\.\d{2}", el.text), (etree.QName(el).localname, el.text)


def test_unit_price_keeps_extra_decimals(make_invoice, simplified_payload):
    simplified_payload["lines"] = [{"name": "Bolt", "quantity": "100", "unit_price": "0.125", "tax_category": "S"}]
    simplified_payload.update(line_extension_amount="12.50", tax_exclusive_amount="12.50", tax_amount="1.88",
                              tax_inclusive_amount="14.38", payable_amount="14.38")
    root = _root(_prepare(make_invoice(simplified_payload)))
    assert _text(root, "cac:InvoiceLine/cac:Price/cbc:PriceAmount") == "0.125"
    assert _text(root, "cac:InvoiceLine/cbc:LineExtensionAmount") == "12.50"


def test_exemption_reason_on_zero_rated_category(make_invoice, simplified_payload):
    simplified_payload["lines"] = [
        {"name": "Coffee", "quantity": "1", "unit_price": "10.00", "tax_category": "S"},
        {"name": "Medicine", "quantity": "1", "unit_price": "5.00", "tax_category": "Z",
         "exemption_reason_code": "VATEX-SA-35", "exemption_reason_text": "Medicines and medical equipment"},
    ]
    simplified_payload.update(line_extension_amount="15.00", tax_exclusive_amount="15.00", tax_amount="1.50",
                              tax_inclusive_amount="16.50", payable_amount="16.50")
    root = _root(_prepare(make_invoice(simplified_payload)))
    subtotals = root.xpath("cac:TaxTotal/cac:TaxSubtotal", namespaces=NS)
    assert [s.find("cac:TaxCategory/cbc:ID", NS).text for s in subtotals] == ["S", "Z"]
    zero = subtotals[1].find("cac:TaxCategory", NS)
    assert [etree.QName(c).localname for c in zero] == ["ID", "Percent", "TaxExemptionReasonCode", "TaxExemptionReason", "TaxScheme"]
    assert zero.find("cbc:TaxExemptionReasonCode", NS).text == "VATEX-SA-35"
    assert zero.find("cbc:TaxExemptionReason", NS).text == "Medicines and medical equipment"
    assert subtotals[1].find("cbc:TaxableAmount", NS).text == "5.00"
    # Standard-rate subtotal and the lines' ClassifiedTaxCategory carry no exemption reason.
    assert not subtotals[0].xpath("cac:TaxCategory/cbc:TaxExemptionReasonCode", namespaces=NS)
    assert not root.xpath("cac:InvoiceLine//cbc:TaxExemptionReasonCode", namespaces=NS)


def test_document_allowance(make_invoice, simplified_payload):
    simplified_payload["lines"] = [{"name": "Coffee", "quantity": "10", "unit_price": "10.00", "tax_category": "S"}]
    simplified_payload.update(allowance_total="10.00", line_extension_amount="100.00", tax_exclusive_amount="90.00",
                              tax_amount="13.50", tax_inclusive_amount="103.50", payable_amount="103.50")
    root = _root(_prepare(make_invoice(simplified_payload)))
    allowance = root.find("cac:AllowanceCharge", NS)
    assert allowance.find("cbc:ChargeIndicator", NS).text == "false"
    assert allowance.find("cbc:Amount", NS).text == "10.00"
    assert allowance.find("cac:TaxCategory/cbc:ID", NS).text == "S"
    assert _text(root, "cac:LegalMonetaryTotal/cbc:AllowanceTotalAmount") == "10.00"
    assert _text(root, "cac:TaxTotal/cac:TaxSubtotal/cbc:TaxableAmount") == "90.00"
    # The allowance sits between PaymentMeans and TaxTotal (UBL order).
    names = [etree.QName(c).localname for c in root]
    assert names.index("PaymentMeans") < names.index("AllowanceCharge") < names.index("TaxTotal")


def test_no_allowance_element_without_allowance(make_invoice, simplified_payload):
    root = _root(_prepare(make_invoice(simplified_payload)))
    assert not root.xpath("cac:AllowanceCharge", namespaces=NS)


# --- Escaping / robustness -----------------------------------------------------------------------


def test_values_are_escaped_and_illegal_chars_dropped(make_invoice, simplified_payload):
    simplified_payload["lines"][0]["name"] = 'Tea <b>&</b> "milk"\x0b'
    xml = _prepare(make_invoice(simplified_payload))
    assert "<b>" not in xml and "&lt;b&gt;&amp;&lt;/b&gt;" in xml
    assert _text(_root(xml), "cac:InvoiceLine/cac:Item/cbc:Name") == 'Tea <b>&</b> "milk"'


def test_arabic_text_roundtrips(make_invoice, simplified_payload):
    simplified_payload["lines"][0]["name"] = "قهوة عربية"
    xml = _prepare(make_invoice(simplified_payload))
    assert xml.startswith('<?xml version="1.0" encoding="UTF-8"?>')
    assert _text(_root(xml), "cac:InvoiceLine/cac:Item/cbc:Name") == "قهوة عربية"


def test_requires_icv_and_pih(make_invoice, simplified_payload):
    with pytest.raises(XMLBuildError) as info:
        build_invoice_xml(make_invoice(simplified_payload))
    assert info.value.code == "chain_not_set"


def test_non_sar_is_refused(make_invoice, simplified_payload):
    invoice = make_invoice(simplified_payload)
    invoice.currency = "USD"
    with pytest.raises(XMLBuildError) as info:
        _prepare(invoice)
    assert info.value.code == "unsupported_currency"


def test_build_is_deterministic(make_invoice, simplified_payload):
    invoice = make_invoice(simplified_payload)
    assert _prepare(invoice) == _prepare(invoice)


# --- Hash ----------------------------------------------------------------------------------------


def test_hash_ignores_extensions_signature_and_qr(make_invoice, simplified_payload):
    xml = _prepare(make_invoice(simplified_payload))
    base = zs.compute_invoice_hash(xml)
    altered = xml.replace("<cbc:ID>urn:oasis:names:specification:ubl:signature:Invoice</cbc:ID>", "<cbc:ID>other</cbc:ID>")
    assert zs.compute_invoice_hash(altered) == base
    with_qr = zs.embed_qr(xml, "SOMEQR==")
    assert zs.compute_invoice_hash(with_qr) == base


def test_hash_changes_when_content_changes(make_invoice, simplified_payload):
    invoice = make_invoice(simplified_payload)
    xml = _prepare(invoice)
    assert invoice.invoice_number in xml
    assert zs.compute_invoice_hash(xml.replace(invoice.invoice_number, "OTHER-1")) != zs.compute_invoice_hash(xml)


def test_hash_is_base64_of_32_byte_digest(make_invoice, simplified_payload):
    import base64

    assert len(base64.b64decode(zs.compute_invoice_hash(_prepare(make_invoice(simplified_payload))))) == 32


def test_hash_keeps_whitespace_of_removed_nodes():
    """XPath-style removal leaves the neighbouring whitespace text nodes in the canonical form."""
    xml = (
        '<Invoice xmlns="urn:oasis:names:specification:ubl:schema:xsd:Invoice-2" '
        'xmlns:cac="urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2" '
        'xmlns:cbc="urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2" '
        'xmlns:ext="urn:oasis:names:specification:ubl:schema:xsd:CommonExtensionComponents-2">\n'
        "  <ext:UBLExtensions>x</ext:UBLExtensions>\n  <cbc:ID>1</cbc:ID>\n</Invoice>"
    )
    canonical = zs.canonical_bytes_for_hash(xml).decode()
    assert canonical.endswith(">\n  \n  <cbc:ID>1</cbc:ID>\n</Invoice>")


# --- Official SDK samples (skipped when the SDK ships none) ---------------------------------------

from einvoicing.zatca import sdk as zatca_sdk  # noqa: E402

_sample_files = zatca_sdk.sample_xmls()  # Data/Samples (newer SDKs) and Data/Input, recursively


@pytest.mark.skipif(not _sample_files, reason="The configured ZATCA SDK contains no sample XML files")
@pytest.mark.parametrize("sample", _sample_files, ids=lambda p: f"{p.parent.name}/{p.name}")
def test_sdk_sample_hash_matches_the_hash_inside_the_sample(sample):
    """Each signed sample carries the invoice hash computed by ZATCA's SDK in its first ds:Reference."""
    root = zs.parse_xml(sample.read_bytes())
    stated = root.xpath("//ds:Reference[@Id='invoiceSignedData']/ds:DigestValue", namespaces=NS)
    if not stated:
        pytest.skip("sample is not signed")
    assert zs.compute_invoice_hash(sample.read_bytes()) == stated[0].text.strip()


def test_uuid_is_the_invoice_uuid(make_invoice, simplified_payload):
    invoice = make_invoice(simplified_payload)
    assert uuid.UUID(_text(_root(_prepare(invoice)), "cbc:UUID")) == invoice.uuid


# --- Address details required by the SDK's rules (BR-KSA-09/10/63) ------------------------------


def test_address_details_are_emitted_when_present(make_invoice, standard_payload):
    root = _root(_prepare(make_invoice(standard_payload)))
    for party in ("AccountingSupplierParty", "AccountingCustomerParty"):
        address = root.xpath(f"cac:{party}/cac:Party/cac:PostalAddress", namespaces=NS)[0]
        names = [etree.QName(c).localname for c in address]
        assert names == ["StreetName", "BuildingNumber", "PlotIdentification", "CitySubdivisionName", "CityName", "PostalZone", "CountrySubentity", "Country"]
    assert _text(root, "cac:AccountingSupplierParty//cbc:PlotIdentification") == "5678"
    assert _text(root, "cac:AccountingSupplierParty//cbc:CountrySubentity") == "Riyadh Region"
    assert _text(root, "cac:AccountingCustomerParty//cbc:PlotIdentification") == "8765"
    assert _text(root, "cac:AccountingCustomerParty//cbc:CountrySubentity") == "Makkah Region"


def test_address_details_are_omitted_when_unknown(make_invoice, standard_payload, org):
    org.additional_number, org.province = "", ""
    org.save()
    standard_payload["buyer"].pop("additional_number")
    standard_payload["buyer"].pop("province")
    invoice = make_invoice(standard_payload)
    invoice.organization = org
    root = _root(_prepare(invoice))
    assert not root.xpath("//cbc:PlotIdentification | //cbc:CountrySubentity", namespaces=NS)


def test_no_latest_delivery_date(make_invoice, simplified_payload):
    """BR-KSA-36: a supply end date must be strictly later than the supply date; it is optional, so we omit it."""
    root = _root(_prepare(make_invoice(simplified_payload)))
    assert not root.xpath("cac:Delivery/cbc:LatestDeliveryDate", namespaces=NS)
    assert _text(root, "cac:Delivery/cbc:ActualDeliveryDate") == "2026-11-02"


def test_api_buyer_address_details_roundtrip(org_client, standard_payload):
    response = org_client.post("/api/v1/invoices/", standard_payload, format="json")
    assert response.status_code == 201
    buyer = response.json()["buyer"]
    assert buyer["additional_number"] == "8765" and buyer["province"] == "Makkah Region"


def test_api_buyer_additional_number_must_be_four_digits(org_client, standard_payload):
    standard_payload["buyer"]["additional_number"] = "12"
    assert org_client.post("/api/v1/invoices/", standard_payload, format="json").status_code == 400


def test_organization_exposes_address_details(org, make_user):
    from .conftest import jwt_client

    client = jwt_client(make_user(org))
    body = client.get("/api/v1/organization/").json()
    assert body["additional_number"] == "5678" and body["province"] == "Riyadh Region"
    assert client.patch("/api/v1/organization/", {"additional_number": "abc"}, format="json").status_code == 400
