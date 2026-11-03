"""Our XML / hash / signature checked against ZATCA's own SDK (`fatoora` CLI, Java).

Skipped when the SDK or Java is missing. Uses the SDK's dummy certificate and private key
(Data/Certificates), which match each other, so everything here is offline.

    pytest tests/test_sdk_validation.py -s       # -s shows the full SDK output
"""
import base64
import re
from pathlib import Path

import pytest
from lxml import etree

from einvoicing.constants import INITIAL_PIH
from einvoicing.zatca import sdk
from einvoicing.zatca import signing as zs
from einvoicing.zatca.xml_builder import build_invoice_xml

pytestmark = pytest.mark.django_db

NS = zs.NS


def _sdk_usable() -> str:
    try:
        sdk.run_fatoora("-help", timeout=60)
        return ""
    except sdk.SDKError as exc:
        return str(exc)


_reason = _sdk_usable()
pytestmark = [pytest.mark.django_db, pytest.mark.skipif(bool(_reason), reason=_reason or "ok")]


@pytest.fixture(scope="module")
def sdk_material():
    certs = sdk.sdk_path() / "Data" / "Certificates"
    cert_b64 = "".join((certs / "cert.pem").read_text().split())
    key_b64 = "".join((certs / "ec-secp256k1-priv-key.pem").read_text().split())
    key_pem = "-----BEGIN EC PRIVATE KEY-----\n" + key_b64 + "\n-----END EC PRIVATE KEY-----\n"
    token = base64.b64encode(cert_b64.encode()).decode()  # binarySecurityToken = base64(base64 DER)
    return zs.SigningMaterial.from_token(key_pem, token)


def _document(kind, make_invoice, simplified_payload, standard_payload):
    if kind == "simplified_invoice":
        return make_invoice(simplified_payload)
    if kind == "standard_invoice":
        return make_invoice(standard_payload)
    note = {**standard_payload, "document_type": "credit_note", "billing_reference": "INV-0001", "instruction_note": "Returned goods"}
    return make_invoice(note)


KINDS = ["simplified_invoice", "standard_invoice", "standard_credit_note"]


@pytest.fixture
def signed_documents(sdk_material, make_invoice, simplified_payload, standard_payload, tmp_path):
    """{kind: (unsigned_path, signed_path, invoice_hash, signed_xml)} produced by OUR code."""
    documents, pih = {}, INITIAL_PIH
    for icv, kind in enumerate(KINDS, start=1):
        invoice = _document(kind, make_invoice, simplified_payload, standard_payload)
        invoice.icv, invoice.pih = icv, pih
        unsigned = build_invoice_xml(invoice)
        signed, invoice_hash, signature = zs.sign_invoice(unsigned, sdk_material)
        signed = zs.embed_qr(signed, zs.build_qr(invoice, invoice_hash, signature, sdk_material))
        pih = invoice_hash
        unsigned_path, signed_path = tmp_path / f"{kind}.xml", tmp_path / f"{kind}_signed.xml"
        unsigned_path.write_text(unsigned, encoding="utf-8")
        signed_path.write_text(signed, encoding="utf-8")
        documents[kind] = (unsigned_path, signed_path, invoice_hash, signed)
    return documents


@pytest.mark.parametrize("kind", KINDS)
def test_sdk_generate_hash_equals_our_hash(kind, signed_documents):
    unsigned_path, signed_path, invoice_hash, _ = signed_documents[kind]
    for path in (unsigned_path, signed_path):
        assert sdk.generate_hash(path) == invoice_hash, path.name


def _stages(output: str) -> dict:
    """{"XSD": "PASSED", "KSA": "FAILED", ...} from the SDK log, plus the error codes it printed."""
    stages = dict(re.findall(r"\[(XSD|EN|KSA|QR|SIGNATURE|PIH)\] validation result : (\w+)", output))
    stages["codes"] = re.findall(r"CODE : ([\w-]+),", output)
    stages["global"] = re.search(r"GLOBAL VALIDATION RESULT = (\w+)", output).group(1)
    return stages


# What SDK 3.0.8's QR validator expects differs from the current spec and from the live ZATCA server:
#   - tag 3 carries a trailing "Z" (the live server answers WARNING invoiceTimeStamp_QRCODE_INVALID for it),
#   - tags 7/8/9 are public key / ECDSA R / ECDSA S (the live server answers ERROR publicKey_QRCODE_INVALID,
#     INVOICE_SIGNATURE_VALUE_QRCODE_INVALID, CERTIFICATE_SIGNATURE_QRCODE_INVALID for that layout).
# We follow the live server, so the SDK's QR stage is expected to complain about exactly these things.
SDK_3_0_8_QR_COMPLAINTS = {"timeStamp", "R", "S", "vatTotal"}


def _with_sdk_3_0_8_qr(signed_xml: str, material) -> str:
    from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature

    root = zs.parse_xml(signed_xml)
    ours = zs.decode_tlv(base64.b64decode(root.xpath("//cac:AdditionalDocumentReference[cbc:ID='QR']//cbc:EmbeddedDocumentBinaryObject", namespaces=NS)[0].text))
    r, s = decode_dss_signature(base64.b64decode(ours[7]))

    def java_big_integer(n):
        """BigInteger.toByteArray(): minimal two's complement, i.e. a leading 0x00 when the top bit is set.
        (Verified against the SDK for all four combinations of R/S top bits.)"""
        raw = n.to_bytes((n.bit_length() + 7) // 8, "big")
        return b"\x00" + raw if raw[0] & 0x80 else raw

    tags = [(1, ours[1]), (2, ours[2]), (3, ours[3] + b"Z"), (4, ours[4]), (5, ours[5]), (6, ours[6]), (7, ours[8]),
            (8, java_big_integer(r)), (9, java_big_integer(s))]
    return zs.embed_qr(signed_xml, base64.b64encode(b"".join(zs.tlv(t, v) for t, v in tags)).decode())


def _pih_of(signed_xml: str) -> str:
    root = zs.parse_xml(signed_xml)
    return root.xpath("//cac:AdditionalDocumentReference[cbc:ID='PIH']//cbc:EmbeddedDocumentBinaryObject", namespaces=NS)[0].text


@pytest.mark.parametrize("kind", KINDS)
def test_sdk_validates_our_signed_invoice(kind, signed_documents, capsys):
    """Standard documents: the SDK's GLOBAL VALIDATION RESULT is PASSED. Simplified: XSD, EN 16931 and ZATCA
    rules pass and only SDK 3.0.8's outdated QR check complains (see above)."""
    _, signed_path, _, signed_xml = signed_documents[kind]
    result = sdk.run_fatoora("-validate", "-invoice", str(signed_path), pih=_pih_of(signed_xml))
    with capsys.disabled():
        print(f"\n===== fatoora -validate  [{kind}] (exit code {result.returncode}) =====\n{result.output}\n")
    stages = _stages(result.output)
    assert (stages["XSD"], stages["EN"], stages["KSA"]) == ("PASSED", "PASSED", "PASSED"), stages
    if kind.startswith("simplified"):
        assert stages["QR"] == "FAILED" and stages["codes"] and set(stages["codes"]) <= SDK_3_0_8_QR_COMPLAINTS, stages
    else:  # the SDK does not validate the QR of standard invoices (ZATCA generates it on clearance)
        assert stages["global"] == "PASSED" and stages["codes"] == [] and stages.get("QR", "PASSED") == "PASSED", stages


def test_sdk_global_pass_for_simplified_with_the_sdks_own_qr_layout(signed_documents, sdk_material, tmp_path, capsys):
    """Same simplified document, QR rewritten in SDK 3.0.8's layout: the SDK then also runs the SIGNATURE and
    PIH stages (it skips them after a QR failure) and the whole validation passes."""
    signed_xml = signed_documents["simplified_invoice"][3]
    path = tmp_path / "simplified_sdkqr.xml"
    path.write_text(_with_sdk_3_0_8_qr(signed_xml, sdk_material), encoding="utf-8")
    result = sdk.run_fatoora("-validate", "-invoice", str(path), pih=_pih_of(signed_xml))
    with capsys.disabled():
        print(f"\n===== fatoora -validate  [simplified_invoice, SDK 3.0.8 QR layout] =====\n{result.output}\n")
    stages = _stages(result.output)
    assert stages == {"XSD": "PASSED", "EN": "PASSED", "KSA": "PASSED", "QR": "PASSED", "SIGNATURE": "PASSED", "PIH": "PASSED", "codes": [], "global": "PASSED"}


@pytest.mark.parametrize("kind", KINDS)
def test_sdk_signing_of_our_unsigned_xml_matches_our_quirks(kind, signed_documents, tmp_path):
    """Let the SDK sign the very same unsigned XML; its hash and its XAdES digests must follow our rules."""
    unsigned_path, _, invoice_hash, _ = signed_documents[kind]
    out = tmp_path / f"{kind}_by_sdk.xml"
    result = sdk.run_fatoora("-sign", "-invoice", str(unsigned_path), "-signedInvoice", str(out))
    assert out.exists(), result.output
    sdk_xml = out.read_text(encoding="utf-8")
    root = zs.parse_xml(sdk_xml)

    # 1. The hash the SDK embeds is ours (same canonicalization, same removals).
    stated = root.xpath("//ds:Reference[@Id='invoiceSignedData']/ds:DigestValue", namespaces=NS)[0].text
    assert stated == invoice_hash == zs.compute_invoice_hash(sdk_xml)

    # 2. Our digest functions reproduce the SDK's digests for the SDK's own document.
    cert_b64 = root.xpath("//ds:X509Certificate", namespaces=NS)[0].text.strip()
    cert_digest = root.xpath("//xades:CertDigest/ds:DigestValue", namespaces=NS)[0].text
    assert cert_digest == zs.certificate_digest(cert_b64)
    props = root.xpath("//xades:SignedProperties", namespaces=NS)[0]
    props_digest = root.xpath("//ds:Reference[@URI='#xadesSignedProperties']/ds:DigestValue", namespaces=NS)[0].text
    assert props_digest == zs.signed_properties_digest(props)

    # 3. Issuer name and serial are written the way we write them.
    cert = zs.SigningMaterial  # noqa: F841 - documentation only
    issuer = root.xpath("//xades:IssuerSerial/ds:X509IssuerName", namespaces=NS)[0].text
    serial = root.xpath("//xades:IssuerSerial/ds:X509SerialNumber", namespaces=NS)[0].text
    from cryptography import x509

    parsed = x509.load_der_x509_certificate(base64.b64decode(cert_b64))
    assert issuer == zs.issuer_name(parsed)
    assert serial == str(parsed.serial_number)

    # 4. SigningTime has the same shape as ours.
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ?", root.xpath("//xades:SigningTime", namespaces=NS)[0].text)

    # 5. The SDK's signature verifies with our verifier (it signs the same digest the same way).
    assert zs.verify_signed_xml(sdk_xml)["signature_ok"]


@pytest.mark.parametrize("kind", KINDS)
def test_sdk_qr_shares_the_common_tags_with_ours(kind, signed_documents, tmp_path):
    """`fatoora -qr` on our signed invoice: tags 1, 2, 4, 5, 6 are identical to ours; 3, 7, 8, 9 differ (see above)."""
    _, signed_path, _, signed_xml = signed_documents[kind]
    result = sdk.run_fatoora("-qr", "-invoice", str(signed_path))
    sdk_qr = re.search(r"QR code = (\S+)", result.output).group(1)
    root = zs.parse_xml(signed_xml)
    ours = zs.decode_tlv(base64.b64decode(root.xpath("//cac:AdditionalDocumentReference[cbc:ID='QR']//cbc:EmbeddedDocumentBinaryObject", namespaces=NS)[0].text))
    theirs = zs.decode_tlv(base64.b64decode(sdk_qr))
    for tag in (1, 2, 4, 5, 6):
        assert ours[tag] == theirs[tag], tag
    assert theirs[3] == ours[3] + b"Z"
    assert theirs[7] == ours[8]  # the SDK puts the public key in tag 7


def test_discovers_samples_in_both_layouts(tmp_path):
    (tmp_path / "Data" / "Samples" / "Standard" / "Invoice").mkdir(parents=True)
    (tmp_path / "Data" / "Input").mkdir(parents=True)
    a = tmp_path / "Data" / "Samples" / "Standard" / "Invoice" / "a.xml"
    b = tmp_path / "Data" / "Input" / "b.XML"
    c = tmp_path / "Data" / "Input" / "ignore.properties"
    for p in (a, b, c):
        p.write_text("<x/>")
    assert sdk.sample_xmls(tmp_path) == sorted([a, b])
    assert sdk.sample_xmls(tmp_path / "missing") == []
