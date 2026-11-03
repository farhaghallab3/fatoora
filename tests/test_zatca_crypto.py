import base64

import pytest
from cryptography import x509
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives import serialization

from einvoicing.models import EGSUnit
from einvoicing.zatca import crypto
from einvoicing.zatca.exceptions import CSRDataError

from .zatca_helpers import NOT_AFTER, issue_token

pytestmark = pytest.mark.django_db

VAT_GROUP_VAT = "399999999910003"  # 11th digit is 1


def _unit(org, **kwargs):
    unit = EGSUnit.objects.create(organization=org, name="Riyadh Branch", common_name="EGS-1-300000000000003", **kwargs)
    unit.private_key = crypto.generate_private_key()
    return unit


def _san_attrs(csr):
    san = csr.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    (directory_name,) = san.get_values_for_type(x509.DirectoryName)
    return {attr.oid.dotted_string: attr.value for attr in directory_name}


def test_generated_key_is_secp256k1():
    key = serialization.load_pem_private_key(crypto.generate_private_key().encode(), password=None)
    assert isinstance(key, ec.EllipticCurvePrivateKey)
    assert isinstance(key.curve, ec.SECP256K1)


def test_csr_parses_and_signature_verifies(org):
    unit = _unit(org)
    csr = x509.load_pem_x509_csr(crypto.build_csr(unit).encode())
    assert csr.is_signature_valid
    assert csr.signature_hash_algorithm.name == "sha256"
    assert isinstance(csr.public_key().curve, ec.SECP256K1)
    # CSR key matches the stored private key
    private = crypto.load_private_key(unit.private_key)
    assert csr.public_key().public_numbers() == private.public_key().public_numbers()


def test_csr_subject(org):
    org.name = "Acme Trading"
    csr = x509.load_pem_x509_csr(crypto.build_csr(_unit(org)).encode())
    assert csr.subject.rfc4514_string() == "CN=EGS-1-300000000000003,O=Acme Trading,OU=Riyadh Branch,C=SA"


@pytest.mark.parametrize(
    "environment, template",
    [("sandbox", "TSTZATCA-Code-Signing"), ("simulation", "PREZATCA-Code-Signing"), ("production", "ZATCA-Code-Signing")],
)
def test_csr_template_extension_is_printable_string(org, environment, template):
    org.environment = environment
    org.save()
    csr = x509.load_pem_x509_csr(crypto.build_csr(_unit(org)).encode())
    ext = csr.extensions.get_extension_for_oid(crypto.TEMPLATE_NAME_OID)
    assert ext.critical is False
    # DER PrintableString: tag 0x13, length, ASCII value
    assert ext.value.value == bytes([0x13, len(template)]) + template.encode()


def test_csr_has_all_five_san_attributes(org):
    org.short_address = "RRRD2929"
    org.industry = "Retail"
    unit = _unit(org)
    csr = x509.load_pem_x509_csr(crypto.build_csr(unit).encode())
    assert _san_attrs(csr) == {
        "2.5.4.4": unit.serial_number,
        "0.9.2342.19200300.100.1.1": org.vat_number,
        "2.5.4.12": "1100",
        "2.5.4.26": "RRRD2929",
        "2.5.4.15": "Retail",
    }
    assert unit.serial_number.startswith("1-FatooraConnect|2-1.0|3-")


def test_registered_address_falls_back_to_city_and_industry_defaults_to_other(org):
    csr = x509.load_pem_x509_csr(crypto.build_csr(_unit(org)).encode())
    attrs = _san_attrs(csr)
    assert attrs["2.5.4.26"] == "Riyadh"
    assert attrs["2.5.4.15"] == "Other"


@pytest.mark.parametrize(
    "invoice_types, flags",
    [("both", "1100"), ("standard_only", "1000"), ("simplified_only", "0100")],
)
def test_title_flags(org, invoice_types, flags):
    csr = x509.load_pem_x509_csr(crypto.build_csr(_unit(org, invoice_types=invoice_types)).encode())
    assert _san_attrs(csr)["2.5.4.12"] == flags


def test_vat_group_uses_member_tin_as_ou(make_org):
    org = make_org(vat_number=VAT_GROUP_VAT)
    unit = _unit(org, vat_group_member_tin="3123456789")
    csr = x509.load_pem_x509_csr(crypto.build_csr(unit).encode())
    ou = csr.subject.get_attributes_for_oid(x509.NameOID.ORGANIZATIONAL_UNIT_NAME)[0].value
    assert ou == "3123456789"
    assert _san_attrs(csr)["0.9.2342.19200300.100.1.1"] == VAT_GROUP_VAT


def test_vat_group_without_tin_is_refused(make_org):
    unit = _unit(make_org(vat_number=VAT_GROUP_VAT))
    with pytest.raises(CSRDataError) as info:
        crypto.build_csr(unit)
    assert info.value.code == "vat_group_tin_required"


def test_non_group_vat_uses_branch_name_even_if_tin_set(org):
    unit = _unit(org, vat_group_member_tin="3123456789")
    assert crypto.csr_values(unit)["organizational_unit"] == "Riyadh Branch"


def test_values_longer_than_64_bytes_are_refused(org):
    org.name = "ش" * 33  # 66 bytes in UTF-8
    with pytest.raises(CSRDataError) as info:
        crypto.build_csr(_unit(org))
    assert info.value.code == "csr_value_too_long"
    assert info.value.params["field"] == "organization"


def test_csr_api_payload_is_base64_of_pem(org):
    pem = crypto.build_csr(_unit(org))
    assert base64.b64decode(crypto.csr_to_api_payload(pem)).decode() == pem


def test_parse_certificate(org):
    unit = _unit(org)
    pem = crypto.build_csr(unit)
    info = crypto.parse_certificate(issue_token(pem))
    cert = x509.load_pem_x509_certificate(info["pem"].encode())
    assert info["serial_number"] == "1730000000001"
    assert info["issuer"] == "CN=eInvoicing"
    assert info["not_valid_after"] == NOT_AFTER
    assert info["signature"] == cert.signature
    public = crypto.load_private_key(unit.private_key).public_key()
    assert info["public_key"] == public.public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    assert base64.b64decode(info["base64_der"]) == cert.public_bytes(serialization.Encoding.DER)


def test_parse_certificate_rejects_garbage():
    with pytest.raises(ValueError):
        crypto.parse_certificate("not-base64!!")
