"""Hash, XAdES signature, ZATCA quirks and QR (TLV)."""
import base64
import hashlib
import re
from datetime import datetime, timezone

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from lxml import etree

from einvoicing.constants import INITIAL_PIH
from einvoicing.zatca import signing as zs
from einvoicing.zatca.xml_builder import build_invoice_xml

pytestmark = pytest.mark.django_db

NS = zs.NS


@pytest.fixture
def material(onboarded_unit):
    return zs.material_for(onboarded_unit, use="production")


def _signed(invoice, material, *, icv=1, pih=INITIAL_PIH, signing_time=None):
    invoice.icv, invoice.pih = icv, pih
    xml = build_invoice_xml(invoice)
    signed, invoice_hash, signature = zs.sign_invoice(xml, material, signing_time=signing_time)
    qr = zs.build_qr(invoice, invoice_hash, signature, material)
    return zs.embed_qr(signed, qr), invoice_hash, signature, qr


# --- Signature -----------------------------------------------------------------------------------


def test_signature_verifies_with_certificate_public_key(make_invoice, simplified_payload, material):
    signed, invoice_hash, signature, _ = _signed(make_invoice(simplified_payload), material)
    root = zs.parse_xml(signed)
    cert_b64 = root.xpath("//ds:X509Certificate", namespaces=NS)[0].text
    cert = x509.load_der_x509_certificate(base64.b64decode(cert_b64))
    sig_value = root.xpath("//ds:SignatureValue", namespaces=NS)[0].text
    assert sig_value == signature
    # Independent check: ECDSA-SHA256 over the raw digest bytes.
    cert.public_key().verify(base64.b64decode(sig_value), base64.b64decode(invoice_hash), ec.ECDSA(hashes.SHA256()))


def test_verify_signed_xml_all_green(make_invoice, simplified_payload, material):
    signed, invoice_hash, _, _ = _signed(make_invoice(simplified_payload), material)
    result = zs.verify_signed_xml(signed)
    assert result == {
        "invoice_hash": invoice_hash,
        "invoice_hash_ok": True,
        "signature_ok": True,
        "signed_properties_ok": True,
        "certificate_digest_ok": True,
    }


def test_tampering_is_detected(make_invoice, simplified_payload, material):
    signed, *_ = _signed(make_invoice(simplified_payload), material)
    tampered = signed.replace('<cbc:PayableAmount currencyID="SAR">46.00', '<cbc:PayableAmount currencyID="SAR">1.00')
    assert tampered != signed
    result = zs.verify_signed_xml(tampered)
    assert not result["invoice_hash_ok"] and not result["signature_ok"]


def test_signature_is_der_ecdsa_over_digest_not_over_text(material):
    digest = base64.b64encode(hashlib.sha256(b"x").digest()).decode()
    sig = base64.b64decode(zs.ecdsa_sign_hash(material.private_key, digest))
    assert sig[0] == 0x30  # DER SEQUENCE
    material.certificate.public_key().verify(sig, hashlib.sha256(b"x").digest(), ec.ECDSA(hashes.SHA256()))


def test_signed_hash_equals_hash_of_unsigned_xml(make_invoice, simplified_payload, material):
    invoice = make_invoice(simplified_payload)
    invoice.icv, invoice.pih = 1, INITIAL_PIH
    unsigned = build_invoice_xml(invoice)
    signed, invoice_hash, _ = zs.sign_invoice(unsigned, material)
    assert invoice_hash == zs.compute_invoice_hash(unsigned) == zs.compute_invoice_hash(signed)
    assert zs.compute_invoice_hash(zs.embed_qr(signed, "QR==")) == invoice_hash


def test_cannot_sign_twice(make_invoice, simplified_payload, material):
    signed, *_ = _signed(make_invoice(simplified_payload), material)
    with pytest.raises(zs.SigningError) as info:
        zs.sign_invoice(signed, material)
    assert info.value.code == "already_signed"


def test_unsigned_xml_without_placeholder_is_refused(material):
    with pytest.raises(zs.SigningError):
        zs.sign_invoice("<Invoice/>", material)


# --- Quirks ----------------------------------------------------------------------------------------


def test_quirk_certificate_digest_is_base64_of_hex_digest_of_base64_text(make_invoice, simplified_payload, material):
    signed, *_ = _signed(make_invoice(simplified_payload), material)
    stated = zs.parse_xml(signed).xpath("//xades:CertDigest/ds:DigestValue", namespaces=NS)[0].text
    hex_digest = hashlib.sha256(material.certificate_b64.encode()).hexdigest()
    assert base64.b64decode(stated).decode() == hex_digest  # a 64-char hex string, not 32 raw bytes
    assert len(stated) == 88


def test_quirk_signed_properties_digest_covers_exact_indentation(make_invoice, simplified_payload, material):
    """The hashed text is the SignedProperties as written in the document: xmlns:xades on the element,
    xmlns:ds repeated on every ds: element, children indented from 40 spaces, closing tag at 36."""
    when = datetime(2026, 11, 2, 11, 30, 5, tzinfo=timezone.utc)
    signed, *_ = _signed(make_invoice(simplified_payload), material, signing_time=when)
    ds = 'xmlns:ds="http://www.w3.org/2000/09/xmldsig#"'
    i = " "
    expected = (
        '<xades:SignedProperties xmlns:xades="http://uri.etsi.org/01903/v1.3.2#" Id="xadesSignedProperties">\n'
        f"{i * 40}<xades:SignedSignatureProperties>\n"
        f"{i * 44}<xades:SigningTime>2026-11-02T11:30:05Z</xades:SigningTime>\n"
        f"{i * 44}<xades:SigningCertificate>\n"
        f"{i * 48}<xades:Cert>\n"
        f"{i * 52}<xades:CertDigest>\n"
        f'{i * 56}<ds:DigestMethod {ds} Algorithm="http://www.w3.org/2001/04/xmlenc#sha256"/>\n'
        f"{i * 56}<ds:DigestValue {ds}>{zs.certificate_digest(material.certificate_b64)}</ds:DigestValue>\n"
        f"{i * 52}</xades:CertDigest>\n"
        f"{i * 52}<xades:IssuerSerial>\n"
        f"{i * 56}<ds:X509IssuerName {ds}>{zs.issuer_name(material.certificate)}</ds:X509IssuerName>\n"
        f"{i * 56}<ds:X509SerialNumber {ds}>{material.certificate.serial_number}</ds:X509SerialNumber>\n"
        f"{i * 52}</xades:IssuerSerial>\n"
        f"{i * 48}</xades:Cert>\n"
        f"{i * 44}</xades:SigningCertificate>\n"
        f"{i * 40}</xades:SignedSignatureProperties>\n"
        f"{i * 36}</xades:SignedProperties>"
    )
    stated = zs.parse_xml(signed).xpath("//ds:Reference[@URI='#xadesSignedProperties']/ds:DigestValue", namespaces=NS)[0].text
    assert base64.b64decode(stated).decode() == hashlib.sha256(expected.encode()).hexdigest()


def test_signing_time_format_is_utc_z(make_invoice, simplified_payload, material):
    signed, *_ = _signed(make_invoice(simplified_payload), material)
    value = zs.parse_xml(signed).xpath("//xades:SigningTime", namespaces=NS)[0].text
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", value)


def test_issuer_name_uses_zatca_order_and_separator():
    key = ec.generate_private_key(ec.SECP256K1())
    issuer = x509.Name(
        [
            x509.NameAttribute(NameOID.DOMAIN_COMPONENT, "local"),
            x509.NameAttribute(NameOID.DOMAIN_COMPONENT, "gov"),
            x509.NameAttribute(NameOID.DOMAIN_COMPONENT, "extgazt"),
            x509.NameAttribute(NameOID.COMMON_NAME, "PRZEINVOICESCA4-CA"),
        ]
    )
    cert = (
        x509.CertificateBuilder()
        .subject_name(issuer).issuer_name(issuer).public_key(key.public_key()).serial_number(7)
        .not_valid_before(datetime(2026, 1, 1)).not_valid_after(datetime(2030, 1, 1)).sign(key, hashes.SHA256())
    )
    assert zs.issuer_name(cert) == "CN=PRZEINVOICESCA4-CA, DC=extgazt, DC=gov, DC=local"


def test_issuer_serial_is_decimal(make_invoice, simplified_payload, material):
    signed, *_ = _signed(make_invoice(simplified_payload), material)
    root = zs.parse_xml(signed)
    assert root.xpath("//xades:IssuerSerial/ds:X509SerialNumber", namespaces=NS)[0].text == str(material.certificate.serial_number)


def test_signature_block_layout(make_invoice, simplified_payload, material):
    signed, *_ = _signed(make_invoice(simplified_payload), material)
    root = zs.parse_xml(signed)
    ext = root.xpath("ext:UBLExtensions/ext:UBLExtension", namespaces=NS)[0]
    assert ext.find("ext:ExtensionURI", NS).text == "urn:oasis:names:specification:ubl:dsig:enveloped:xades"
    reference = root.xpath("//ds:Reference[@Id='invoiceSignedData']", namespaces=NS)[0]
    xpaths = [x.text for x in reference.xpath("ds:Transforms/ds:Transform/ds:XPath", namespaces=NS)]
    assert xpaths == [
        "not(//ancestor-or-self::ext:UBLExtensions)",
        "not(//ancestor-or-self::cac:Signature)",
        "not(//ancestor-or-self::cac:AdditionalDocumentReference[cbc:ID='QR'])",
    ]
    assert root.xpath("//ds:SignatureMethod/@Algorithm", namespaces=NS) == ["http://www.w3.org/2001/04/xmldsig-more#ecdsa-sha256"]
    assert root.xpath("//ds:CanonicalizationMethod/@Algorithm", namespaces=NS) == ["http://www.w3.org/2006/12/xml-c14n11"]
    assert root.xpath("//ds:Reference[@Type]/@URI", namespaces=NS) == ["#xadesSignedProperties"]
    assert root.xpath("//xades:QualifyingProperties/@Target", namespaces=NS) == ["signature"]
    assert root.xpath("//sbc:ReferencedSignatureID", namespaces={**NS, "sbc": zs.NS_SBC})[0].text == zs.SIGNATURE_ID


def test_signed_xml_is_stable_after_reparse(make_invoice, simplified_payload, material):
    signed, *_ = _signed(make_invoice(simplified_payload), material)
    assert zs.serialize(zs.parse_xml(signed)) == signed


# --- QR -----------------------------------------------------------------------------------------


def test_qr_simplified_has_nine_tags(make_invoice, simplified_payload, material):
    invoice = make_invoice(simplified_payload)
    signed, invoice_hash, signature, qr = _signed(invoice, material)
    tags = zs.decode_tlv(base64.b64decode(qr))
    assert sorted(tags) == list(range(1, 10))
    assert tags[1].decode() == "Acme Trading"
    assert tags[2].decode() == "300000000000003"
    assert tags[3].decode() == "2026-11-02T14:30:00"
    assert tags[4].decode() == "46.00"
    assert tags[5].decode() == "6.00"
    assert tags[6].decode() == invoice_hash
    assert tags[7].decode() == signature
    assert tags[8] == material.public_key_der
    assert tags[9] == material.certificate_signature
    # The QR is also embedded in the document.
    embedded = zs.parse_xml(signed).xpath("//cac:AdditionalDocumentReference[cbc:ID='QR']//cbc:EmbeddedDocumentBinaryObject", namespaces=NS)[0]
    assert embedded.text == qr


def test_qr_standard_has_no_certificate_signature_tag(make_invoice, standard_payload, material):
    *_, qr = _signed(make_invoice(standard_payload), material)
    assert sorted(zs.decode_tlv(base64.b64decode(qr))) == list(range(1, 9))


def test_qr_lengths_are_bytes_not_characters(make_invoice, simplified_payload, material, org):
    org.name = "شركة أكمي للتجارة المحدودة"  # 25 characters, 2 bytes per Arabic letter
    org.save()
    invoice = make_invoice(simplified_payload)
    invoice.organization = org
    *_, qr = _signed(invoice, material)
    raw = base64.b64decode(qr)
    assert raw[0] == 1
    byte_length = len(org.name.encode("utf-8"))
    assert byte_length > len(org.name)
    assert raw[1] == byte_length
    assert raw[2 : 2 + byte_length].decode("utf-8") == org.name
    assert zs.decode_tlv(raw)[1].decode("utf-8") == org.name


def test_qr_value_longer_than_255_bytes_is_refused():
    with pytest.raises(zs.SigningError) as info:
        zs.tlv(1, "ش" * 130)
    assert info.value.code == "qr_value_too_long"


def test_tlv_roundtrip():
    data = zs.tlv(1, "abc") + zs.tlv(2, b"\x00\xff")
    assert zs.decode_tlv(data) == {1: b"abc", 2: b"\x00\xff"}


def test_xml_parser_does_not_resolve_entities():
    evil = '<?xml version="1.0"?><!DOCTYPE a [<!ENTITY x SYSTEM "file:///etc/passwd">]><a>&x;</a>'
    root = zs.parse_xml(evil)
    assert not (root.text or "").strip()


def test_c14n_exclusive_helper_matches_expected_namespaces():
    el = etree.fromstring('<a xmlns:p="urn:p" xmlns:q="urn:q"><p:b/></a>')
    assert etree.tostring(el[0], method="c14n", exclusive=True) == b'<p:b xmlns:p="urn:p"></p:b>'
