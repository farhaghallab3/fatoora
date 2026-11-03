"""Keys, CSRs and certificates for ZATCA EGS onboarding.

CSR layout (ZATCA E-Invoicing Detailed Technical Guideline / Developer Portal Manual / SDK csr-config):

    Subject:  C=SA, OU=<branch name | 10-digit TIN for VAT groups>, O=<taxpayer name>, CN=<EGS common name>
    Extension 1.3.6.1.4.1.311.20.2 (certificate template name) = DER PrintableString,
              e.g. "TSTZATCA-Code-Signing" (sandbox)
    SubjectAlternativeName: DirectoryName with
        SN (2.5.4.4)                 EGS serial number "1-<solution>|2-<model>|3-<serial>"
        UID (0.9.2342.19200300.100.1.1)  15-digit VAT number
        title (2.5.4.12)             invoice type flags TSCZ, e.g. "1100"
        registeredAddress (2.5.4.26) short national address or city
        businessCategory (2.5.4.15)  industry
    Key: EC secp256k1, signature ecdsa-with-SHA256.
"""
import base64
from datetime import datetime

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID, ObjectIdentifier

from .environments import for_organization
from .exceptions import CSRDataError

TEMPLATE_NAME_OID = ObjectIdentifier("1.3.6.1.4.1.311.20.2")
SN_OID = ObjectIdentifier("2.5.4.4")
UID_OID = ObjectIdentifier("0.9.2342.19200300.100.1.1")
TITLE_OID = ObjectIdentifier("2.5.4.12")
REGISTERED_ADDRESS_OID = ObjectIdentifier("2.5.4.26")
BUSINESS_CATEGORY_OID = ObjectIdentifier("2.5.4.15")

# X.520 upper bound for these attributes; ZATCA rejects longer values as Invalid-CSR.
MAX_CSR_VALUE_BYTES = 64

# TSCZ flags: T = standard (B2B), S = simplified (B2C), C and Z reserved ("0").
INVOICE_TYPE_FLAGS = {
    "both": "1100",
    "standard_only": "1000",
    "simplified_only": "0100",
}


# --- Keys ---------------------------------------------------------------------------------------


def generate_private_key() -> str:
    """New EC private key on secp256k1, as unencrypted PEM ("BEGIN EC PRIVATE KEY")."""
    key = ec.generate_private_key(ec.SECP256K1())
    return key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.TraditionalOpenSSL,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("ascii")


def load_private_key(pem: str) -> ec.EllipticCurvePrivateKey:
    key = serialization.load_pem_private_key(pem.encode("ascii"), password=None)
    if not isinstance(key, ec.EllipticCurvePrivateKey) or not isinstance(key.curve, ec.SECP256K1):
        raise CSRDataError("EGS private key is not an EC secp256k1 key.", code="invalid_private_key")
    return key


# --- CSR ----------------------------------------------------------------------------------------


def is_vat_group(vat_number: str) -> bool:
    """VAT groups have "1" as the 11th digit of the 15-digit VAT number."""
    return len(vat_number) >= 11 and vat_number[10] == "1"


def invoice_type_flags(invoice_types: str) -> str:
    return INVOICE_TYPE_FLAGS[invoice_types]


def encode_template_name(name: str) -> bytes:
    """DER PrintableString (tag 0x13) — the encoding produced by ZATCA's SDK / openssl
    `certificateTemplateName = ASN1:PRINTABLESTRING:<name>`."""
    raw = name.encode("ascii")
    if len(raw) > 127:
        raise ValueError("Template name too long for short-form DER length.")
    return bytes([0x13, len(raw)]) + raw


def csr_values(egs_unit) -> dict[str, str]:
    """The values that go into the CSR, validated. Raises CSRDataError on bad data."""
    org = egs_unit.organization
    vat = org.vat_number
    if is_vat_group(vat):
        tin = (egs_unit.vat_group_member_tin or "").strip()
        if not (len(tin) == 10 and tin.isdigit()):
            raise CSRDataError("VAT group member TIN required.", code="vat_group_tin_required")
        org_unit = tin
    else:
        org_unit = egs_unit.name

    values = {
        "country": org.country_code or "SA",
        "organizational_unit": org_unit,
        "organization": org.name,
        "common_name": egs_unit.common_name,
        "serial_number": egs_unit.serial_number,
        "vat_number": vat,
        "invoice_type": invoice_type_flags(egs_unit.invoice_types),
        "registered_address": (org.short_address or "").strip() or org.city,
        "business_category": (org.industry or "").strip() or "Other",
    }
    for field, value in values.items():
        if not value or not str(value).strip():
            raise CSRDataError(f"CSR field {field} is empty.", code="csr_value_missing", field=field)
        if len(str(value).encode("utf-8")) > MAX_CSR_VALUE_BYTES:
            raise CSRDataError(
                f"CSR field {field} is too long.", code="csr_value_too_long", field=field, max=MAX_CSR_VALUE_BYTES
            )
    return values


def build_csr(egs_unit) -> str:
    """Build and sign the ZATCA CSR for an EGS unit (its private_key must be set). Returns PEM."""
    if not egs_unit.private_key:
        raise CSRDataError("EGS unit has no private key.", code="csr_value_missing", field="private_key")
    key = load_private_key(egs_unit.private_key)
    values = csr_values(egs_unit)
    template = for_organization(egs_unit.organization).template_name

    subject = x509.Name(
        [
            x509.NameAttribute(NameOID.COUNTRY_NAME, values["country"]),
            x509.NameAttribute(NameOID.ORGANIZATIONAL_UNIT_NAME, values["organizational_unit"]),
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, values["organization"]),
            x509.NameAttribute(NameOID.COMMON_NAME, values["common_name"]),
        ]
    )
    san = x509.SubjectAlternativeName(
        [
            x509.DirectoryName(
                x509.Name(
                    [
                        x509.NameAttribute(SN_OID, values["serial_number"]),
                        x509.NameAttribute(UID_OID, values["vat_number"]),
                        x509.NameAttribute(TITLE_OID, values["invoice_type"]),
                        x509.NameAttribute(REGISTERED_ADDRESS_OID, values["registered_address"]),
                        x509.NameAttribute(BUSINESS_CATEGORY_OID, values["business_category"]),
                    ]
                )
            )
        ]
    )
    csr = (
        x509.CertificateSigningRequestBuilder()
        .subject_name(subject)
        .add_extension(x509.UnrecognizedExtension(TEMPLATE_NAME_OID, encode_template_name(template)), critical=False)
        .add_extension(san, critical=False)
        .sign(key, hashes.SHA256())
    )
    return csr.public_bytes(serialization.Encoding.PEM).decode("ascii")


def csr_to_api_payload(csr_pem: str) -> str:
    """ZATCA's /compliance body wants base64 of the whole PEM text (header lines included)."""
    return base64.b64encode(csr_pem.encode("ascii")).decode("ascii")


# --- Certificates -------------------------------------------------------------------------------


def certificate_from_token(b64_token: str) -> x509.Certificate:
    """binarySecurityToken = base64( base64(DER certificate) )."""
    try:
        inner = base64.b64decode(b64_token, validate=True)
        der = base64.b64decode(inner, validate=True)
        return x509.load_der_x509_certificate(der)
    except (ValueError, TypeError) as exc:
        raise ValueError("binarySecurityToken is not a base64-encoded certificate.") from exc


def parse_certificate(b64_token: str) -> dict:
    """Decode ZATCA's binarySecurityToken.

    Returns:
        pem              PEM certificate
        base64_der       base64 of the DER certificate (what goes in the signed XML's X509Certificate)
        serial_number    decimal string (used in the XAdES IssuerSerial)
        issuer           RFC 4514 issuer name
        not_valid_after  aware datetime (UTC)
        public_key       DER SubjectPublicKeyInfo bytes  -> QR tag 8 (Phase 3)
        signature        certificate signature bytes      -> QR tag 9 (Phase 3)
    """
    cert = certificate_from_token(b64_token)
    der = cert.public_bytes(serialization.Encoding.DER)
    return {
        "pem": cert.public_bytes(serialization.Encoding.PEM).decode("ascii"),
        "base64_der": base64.b64encode(der).decode("ascii"),
        "serial_number": str(cert.serial_number),
        "issuer": cert.issuer.rfc4514_string(),
        "subject": cert.subject.rfc4514_string(),
        "not_valid_after": _not_valid_after(cert),
        "public_key": cert.public_key().public_bytes(
            serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
        ),
        "signature": cert.signature,
    }


def _not_valid_after(cert: x509.Certificate) -> datetime:
    return cert.not_valid_after_utc
