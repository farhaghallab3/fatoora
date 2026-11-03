"""Invoice hash, XAdES-BES (ECDSA) signature and QR code for ZATCA Phase 2.

Pipeline (see einvoicing.services.signing.sign_and_store for the transactional wrapper):

    unsigned XML ──compute_invoice_hash──► hash ──ECDSA──► SignatureValue
                                            └─► ds:Reference #1 (invoiceSignedData)
    SignedProperties (cert digest, signing time, issuer/serial) ──digest──► ds:Reference #2
    ──► UBLExtensions/…/ds:Signature written into the document
    ──build_qr (TLV)──► embed_qr into the QR AdditionalDocumentReference (not covered by the hash)

QUIRKS (all of them are ZATCA behaviours that are not what a textbook XMLDSig/XAdES implementation
does; each is repeated next to the code that implements it):

 Q1  Hash = SHA-256 of the C14N form of the document *after removing* ext:UBLExtensions,
     cac:Signature and the QR cac:AdditionalDocumentReference, base64 of the RAW digest. The
     removal is an XPath *node* removal: the whitespace text nodes around the removed elements stay,
     and they are part of the canonical form.
 Q2  C14N: ZATCA declares C14N 1.1. lxml only implements C14N 1.0 (inclusive) and 2.0. 1.0 and 1.1
     produce identical bytes unless the document uses xml:id / xml:base / xml:lang inheritance,
     which UBL invoices never do, so we use 1.0.
 Q3  SignatureValue = ECDSA-SHA256 over the 32 raw digest bytes (so the digest is hashed a second
     time by the ECDSA primitive), DER encoded, base64. It is NOT a signature over canonical SignedInfo.
 Q4  Certificate digest (xades:CertDigest) = base64( HEX-string-of-SHA-256 ) of the *base64 text of the
     DER certificate* (the one-line body without PEM headers), not of the DER bytes. Note the double
     encoding: the 64-character hex string is base64-encoded, giving 88 characters.
 Q5  SignedProperties digest uses the same hex-then-base64 encoding (Q4) and is computed over the
     element exactly as it appears in the document, INCLUDING its indentation whitespace (4 spaces per
     level; the element sits at nesting depth 9, so its children start at 40 spaces). Because the
     whitespace is part of the hashed text, the document must be serialized with that indentation
     and must not be re-formatted afterwards. The text is the *exclusive* canonical form (xmlns:xades
     on SignedProperties, xmlns:ds repeated on every ds: element) EXCEPT that the empty
     ds:DigestMethod is written as ``<ds:DigestMethod .../>``, not as a start/end pair. That last detail
     is not canonical XML: the SDK (3.0.8, `fatoora -sign` / `-validate`) hashes a literal template
     string, and its validator reports ``wrong xadesSignedPropertiesDigestValue`` for true C14N.
     (The live ZATCA sandbox does not check this digest at all, so the SDK is the reference here.)
 Q6  SigningTime is UTC, "YYYY-MM-DDTHH:MM:SSZ".
 Q7  X509IssuerName is written in the Java/openssl order and style: "CN=…, DC=extgazt, DC=gov, DC=local"
     (RDNs separated by ", ", most specific first); X509SerialNumber is the decimal serial.
 Q8  QR tags 6 (hash) and 7 (signature) carry the base64 TEXT (UTF-8 bytes), tags 8 (public key,
     DER SubjectPublicKeyInfo) and 9 (certificate signature) carry raw bytes. Tag 9 only on simplified.
     Lengths are in bytes of the UTF-8 encoding, so Arabic seller names are twice as long as they look.
"""
import base64
import hashlib
from dataclasses import dataclass
from datetime import datetime, timezone

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from lxml import etree

from . import crypto
from .xml_builder import NS_CAC, NS_CBC, NS_EXT, clean

NS_DS = "http://www.w3.org/2000/09/xmldsig#"
NS_XADES = "http://uri.etsi.org/01903/v1.3.2#"
NS_SIG = "urn:oasis:names:specification:ubl:schema:xsd:CommonSignatureComponents-2"
NS_SAC = "urn:oasis:names:specification:ubl:schema:xsd:SignatureAggregateComponents-2"
NS_SBC = "urn:oasis:names:specification:ubl:schema:xsd:SignatureBasicComponents-2"

NS = {"cac": NS_CAC, "cbc": NS_CBC, "ext": NS_EXT, "ds": NS_DS, "xades": NS_XADES}

ALG_C14N11 = "http://www.w3.org/2006/12/xml-c14n11"
ALG_ECDSA_SHA256 = "http://www.w3.org/2001/04/xmldsig-more#ecdsa-sha256"
ALG_SHA256 = "http://www.w3.org/2001/04/xmlenc#sha256"
ALG_XPATH = "http://www.w3.org/TR/1999/REC-xpath-19991116"

# Nodes removed before hashing (Q1).
HASH_EXCLUDE_XPATH = (
    "//ext:UBLExtensions",
    "//cac:Signature",
    "//cac:AdditionalDocumentReference[cbc:ID='QR']",
)

SIGNATURE_ID = "urn:oasis:names:specification:ubl:signature:Invoice"


class SigningError(ValueError):
    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code


# --- Parsing / serializing ----------------------------------------------------------------------


def parse_xml(xml: str | bytes):
    """Parse without resolving entities or touching the network (XXE-safe)."""
    parser = etree.XMLParser(resolve_entities=False, no_network=True, remove_blank_text=False, huge_tree=False)
    data = xml.encode("utf-8") if isinstance(xml, str) else xml
    return etree.fromstring(data, parser)


def serialize(root) -> str:
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + etree.tostring(root, encoding="unicode")


def _remove_keep_tail(element) -> None:
    """Remove a node the way an XPath transform does: its following whitespace text node stays."""
    parent = element.getparent()
    if parent is None:
        raise SigningError("cannot_remove_root")
    if element.tail:
        previous = element.getprevious()
        if previous is not None:
            previous.tail = (previous.tail or "") + element.tail
        else:
            parent.text = (parent.text or "") + element.tail
    parent.remove(element)


# --- Hash (Q1, Q2) ------------------------------------------------------------------------------


def canonical_bytes_for_hash(xml: str | bytes) -> bytes:
    root = parse_xml(xml)
    for path in HASH_EXCLUDE_XPATH:
        for element in root.xpath(path, namespaces=NS):
            _remove_keep_tail(element)
    return etree.tostring(root, method="c14n", with_comments=False)


def compute_invoice_hash(xml: str | bytes) -> str:
    """Base64 of the raw SHA-256 digest of the canonicalized invoice (without extensions/signature/QR)."""
    return base64.b64encode(hashlib.sha256(canonical_bytes_for_hash(xml)).digest()).decode("ascii")


# --- Signing material ---------------------------------------------------------------------------


@dataclass
class SigningMaterial:
    private_key: ec.EllipticCurvePrivateKey
    certificate: x509.Certificate
    certificate_b64: str  # one-line base64 of the DER certificate (no PEM headers)
    public_key_der: bytes
    certificate_signature: bytes

    @classmethod
    def from_token(cls, private_key_pem: str, binary_security_token: str) -> "SigningMaterial":
        if not private_key_pem or not binary_security_token:
            raise SigningError("signing_material_missing", "The EGS unit has no private key or certificate.")
        info = crypto.parse_certificate(binary_security_token)
        cert = crypto.certificate_from_token(binary_security_token)
        key = crypto.load_private_key(private_key_pem)
        return cls(
            private_key=key,
            certificate=cert,
            certificate_b64=info["base64_der"],
            public_key_der=info["public_key"],
            certificate_signature=info["signature"],
        )


def material_for(egs_unit, *, use: str = "production") -> SigningMaterial:
    """Key + certificate of an EGS unit. use="production" (real invoices) or "compliance" (sample documents)."""
    if use == "compliance":
        token = egs_unit.compliance_csid_token
    elif use == "production":
        token = egs_unit.production_csid_token
    else:
        raise ValueError(use)
    if not token:
        raise SigningError("signing_material_missing", f"The EGS unit has no {use} CSID.")
    return SigningMaterial.from_token(egs_unit.private_key, token)


def issuer_name(cert: x509.Certificate) -> str:
    """Q7: "CN=…, DC=extgazt, DC=gov, DC=local" — reverse of the encoded RDN order, ", " separated."""
    return ", ".join(attr.rfc4514_string() for attr in reversed(list(cert.issuer)))


def certificate_digest(certificate_b64: str) -> str:
    """Q4: base64 of the hex SHA-256 of the base64 certificate text."""
    return base64.b64encode(hashlib.sha256(certificate_b64.encode("ascii")).hexdigest().encode("ascii")).decode("ascii")


def ecdsa_sign_hash(private_key: ec.EllipticCurvePrivateKey, invoice_hash_b64: str) -> str:
    """Q3: ECDSA-SHA256 over the raw digest bytes, DER signature, base64."""
    signature = private_key.sign(base64.b64decode(invoice_hash_b64), ec.ECDSA(hashes.SHA256()))
    return base64.b64encode(signature).decode("ascii")


# --- XAdES block --------------------------------------------------------------------------------


def _ds(parent, tag: str, text=None, /, **attrs):
    element = etree.SubElement(parent, f"{{{NS_DS}}}{tag}")
    if text is not None:
        element.text = clean(text)
    for key, value in attrs.items():
        element.set(key, value)
    return element


def _xades(parent, tag: str, text=None, /, **attrs):
    element = etree.SubElement(parent, f"{{{NS_XADES}}}{tag}")
    if text is not None:
        element.text = clean(text)
    for key, value in attrs.items():
        element.set(key, value)
    return element


def signed_properties_text(signed_properties) -> bytes:
    """Q5: the exact text the SDK hashes (exclusive C14N, but with the empty DigestMethod as ``/>``)."""
    canonical = etree.tostring(signed_properties, method="c14n", exclusive=True, with_comments=False)
    return canonical.replace(b"></ds:DigestMethod>", b"/>")


def signed_properties_digest(signed_properties) -> str:
    """Q5: hex-then-base64 SHA-256 of signed_properties_text()."""
    canonical = signed_properties_text(signed_properties)
    return base64.b64encode(hashlib.sha256(canonical).hexdigest().encode("ascii")).decode("ascii")


def sign_invoice(xml: str, material: SigningMaterial, *, signing_time: datetime | None = None):
    """Sign an unsigned invoice. Returns (signed_xml, invoice_hash, signature_b64).

    `xml` must come from build_invoice_xml (it contains the empty UBLExtensions placeholder and is
    indented with 4 spaces — see Q5). The QR is *not* filled here; call build_qr + embed_qr afterwards.
    """
    root = parse_xml(xml)
    content = root.find("ext:UBLExtensions/ext:UBLExtension/ext:ExtensionContent", NS)
    if content is None:
        raise SigningError("placeholder_missing", "The XML has no UBLExtensions placeholder.")
    if len(content):
        raise SigningError("already_signed", "The XML already contains a signature.")

    invoice_hash = compute_invoice_hash(xml)
    signature_b64 = ecdsa_sign_hash(material.private_key, invoice_hash)
    signing_time = (signing_time or datetime.now(timezone.utc)).astimezone(timezone.utc)

    sigs = etree.SubElement(
        content, f"{{{NS_SIG}}}UBLDocumentSignatures", nsmap={"sig": NS_SIG, "sac": NS_SAC, "sbc": NS_SBC}
    )
    info = etree.SubElement(sigs, f"{{{NS_SAC}}}SignatureInformation")
    etree.SubElement(info, f"{{{NS_CBC}}}ID").text = "urn:oasis:names:specification:ubl:signature:1"
    etree.SubElement(info, f"{{{NS_SBC}}}ReferencedSignatureID").text = SIGNATURE_ID
    signature = etree.SubElement(info, f"{{{NS_DS}}}Signature", nsmap={"ds": NS_DS}, Id="signature")

    signed_info = _ds(signature, "SignedInfo")
    _ds(signed_info, "CanonicalizationMethod", Algorithm=ALG_C14N11)
    _ds(signed_info, "SignatureMethod", Algorithm=ALG_ECDSA_SHA256)
    ref_invoice = _ds(signed_info, "Reference", Id="invoiceSignedData", URI="")
    transforms = _ds(ref_invoice, "Transforms")
    for expression in (
        "not(//ancestor-or-self::ext:UBLExtensions)",
        "not(//ancestor-or-self::cac:Signature)",
        "not(//ancestor-or-self::cac:AdditionalDocumentReference[cbc:ID='QR'])",
    ):
        _ds(_ds(transforms, "Transform", Algorithm=ALG_XPATH), "XPath", expression)
    _ds(transforms, "Transform", Algorithm=ALG_C14N11)
    _ds(ref_invoice, "DigestMethod", Algorithm=ALG_SHA256)
    _ds(ref_invoice, "DigestValue", invoice_hash)
    ref_props = _ds(
        signed_info, "Reference", Type="http://www.w3.org/2000/09/xmldsig#SignatureProperties", URI="#xadesSignedProperties"
    )
    _ds(ref_props, "DigestMethod", Algorithm=ALG_SHA256)
    props_digest = _ds(ref_props, "DigestValue", "")  # filled below, once SignedProperties is in place

    _ds(signature, "SignatureValue", signature_b64)
    key_info = _ds(_ds(signature, "KeyInfo"), "X509Data")
    _ds(key_info, "X509Certificate", material.certificate_b64)

    qualifying = _xades_qualifying(_ds(signature, "Object"))
    signed_props = _xades(qualifying, "SignedProperties", Id="xadesSignedProperties")
    sig_props = _xades(signed_props, "SignedSignatureProperties")
    _xades(sig_props, "SigningTime", signing_time.strftime("%Y-%m-%dT%H:%M:%SZ"))
    cert = _xades(_xades(sig_props, "SigningCertificate"), "Cert")
    cert_digest = _xades(cert, "CertDigest")
    _ds(cert_digest, "DigestMethod", Algorithm=ALG_SHA256)
    _ds(cert_digest, "DigestValue", certificate_digest(material.certificate_b64))
    issuer_serial = _xades(cert, "IssuerSerial")
    _ds(issuer_serial, "X509IssuerName", issuer_name(material.certificate))
    _ds(issuer_serial, "X509SerialNumber", str(material.certificate.serial_number))

    # Indent only the new subtree, to the depth it has in the document (Q5).
    depth = len(list(content.iterancestors()))  # Invoice=0 → ExtensionContent is at depth 3
    etree.indent(sigs, space="    ", level=depth + 1)
    indent_outer = "\n" + "    " * (depth + 1)
    content.text = indent_outer
    sigs.tail = "\n" + "    " * depth

    props_digest.text = signed_properties_digest(signed_props)
    return serialize(root), invoice_hash, signature_b64


def _xades_qualifying(parent):
    return etree.SubElement(parent, f"{{{NS_XADES}}}QualifyingProperties", nsmap={"xades": NS_XADES}, Target="signature")


# --- QR (Q8) ------------------------------------------------------------------------------------


def tlv(tag: int, value: str | bytes) -> bytes:
    raw = value.encode("utf-8") if isinstance(value, str) else value
    if len(raw) > 255:
        raise SigningError("qr_value_too_long", f"QR tag {tag} is {len(raw)} bytes (maximum 255).")
    return bytes([tag, len(raw)]) + raw


def decode_tlv(data: bytes) -> dict[int, bytes]:
    """Inverse of the encoding, for tests and the validate command."""
    result, index = {}, 0
    while index < len(data):
        tag, length = data[index], data[index + 1]
        result[tag] = data[index + 2 : index + 2 + length]
        index += 2 + length
    return result


def build_qr(invoice, invoice_hash: str, signature: str, material: SigningMaterial) -> str:
    """Base64 TLV QR payload. Tags 1-8 on every invoice, tag 9 on simplified invoices only."""
    timestamp = f"{invoice.issue_date.isoformat()}T{invoice.issue_time.strftime('%H:%M:%S')}"
    parts = [
        tlv(1, invoice.organization.name),
        tlv(2, invoice.organization.vat_number),
        tlv(3, timestamp),
        tlv(4, f"{invoice.tax_inclusive_amount:.2f}"),
        tlv(5, f"{invoice.tax_amount:.2f}"),
        tlv(6, invoice_hash),
        tlv(7, signature),
        tlv(8, material.public_key_der),
    ]
    if invoice.invoice_type == "simplified":
        parts.append(tlv(9, material.certificate_signature))
    return base64.b64encode(b"".join(parts)).decode("ascii")


def embed_qr(signed_xml: str, qr: str) -> str:
    """Write the QR payload into the QR AdditionalDocumentReference (not covered by the hash, Q1)."""
    root = parse_xml(signed_xml)
    nodes = root.xpath("//cac:AdditionalDocumentReference[cbc:ID='QR']/cac:Attachment/cbc:EmbeddedDocumentBinaryObject", namespaces=NS)
    if not nodes:
        raise SigningError("qr_placeholder_missing")
    nodes[0].text = qr
    return serialize(root)


# --- Verification (tests, zatca_validate, sanity checks) ------------------------------------------


def verify_signed_xml(signed_xml: str) -> dict:
    """Check a signed invoice the way a validator would. Returns the individual results; raises nothing.

    invoice_hash_ok       Reference #1 digest equals our recomputed hash
    signature_ok          SignatureValue verifies against the embedded certificate's public key
    signed_properties_ok  Reference #2 digest equals the digest of SignedProperties
    certificate_digest_ok CertDigest equals the digest of the embedded certificate
    """
    root = parse_xml(signed_xml)

    def text(path):
        nodes = root.xpath(path, namespaces=NS)
        return nodes[0].text if nodes else None

    recomputed = compute_invoice_hash(signed_xml)
    stated_hash = text("//ds:Reference[@Id='invoiceSignedData']/ds:DigestValue")
    cert_b64 = text("//ds:X509Certificate")
    signature = text("//ds:SignatureValue")
    result = {"invoice_hash": recomputed, "invoice_hash_ok": stated_hash == recomputed}
    try:
        cert = x509.load_der_x509_certificate(base64.b64decode(cert_b64))
        cert.public_key().verify(base64.b64decode(signature), base64.b64decode(recomputed), ec.ECDSA(hashes.SHA256()))
        result["signature_ok"] = True
    except Exception as exc:  # noqa: BLE001 - any failure means "does not verify"
        result["signature_ok"] = False
        result["signature_error"] = f"{type(exc).__name__}: {exc}"
    props = root.xpath("//xades:SignedProperties", namespaces=NS)
    stated_props = text("//ds:Reference[@URI='#xadesSignedProperties']/ds:DigestValue")
    result["signed_properties_ok"] = bool(props) and signed_properties_digest(props[0]) == stated_props
    result["certificate_digest_ok"] = text("//xades:CertDigest/ds:DigestValue") == certificate_digest(cert_b64 or "")
    return result
