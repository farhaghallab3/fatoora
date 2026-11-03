"""Helpers for faking ZATCA responses in tests."""
import base64
from datetime import datetime, timedelta, timezone

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

FAKE_SECRET = "s3cr3t-Fake-CSID-Secret+/="
FAKE_REQUEST_ID = 1234567890123
SANDBOX_URL = "https://gw-fatoora.zatca.gov.sa/e-invoicing/developer-portal"
NOT_AFTER = datetime(2031, 11, 1, 12, 0, tzinfo=timezone.utc)


def issue_token(csr_pem: str) -> str:
    """Sign the CSR's public key like ZATCA would and return a binarySecurityToken
    (base64 of the base64 DER certificate)."""
    csr = x509.load_pem_x509_csr(csr_pem.encode())
    ca_key = ec.generate_private_key(ec.SECP256K1())
    cert = (
        x509.CertificateBuilder()
        .subject_name(csr.subject)
        .issuer_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "eInvoicing")]))
        .public_key(csr.public_key())
        .serial_number(1730000000001)
        .not_valid_before(datetime(2026, 11, 1, tzinfo=timezone.utc))
        .not_valid_after(NOT_AFTER)
        .sign(ca_key, hashes.SHA256())
    )
    der_b64 = base64.b64encode(cert.public_bytes(serialization.Encoding.DER))
    return base64.b64encode(der_b64).decode()


def compliance_success_body(csr_pem: str) -> dict:
    return {
        "requestID": FAKE_REQUEST_ID,
        "dispositionMessage": "ISSUED",
        "binarySecurityToken": issue_token(csr_pem),
        "secret": FAKE_SECRET,
        "errors": None,
    }
