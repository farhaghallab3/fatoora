"""Arabic explanations + hints for common ZATCA codes, the sandbox test-VAT switch, and the CRN rule."""
import pytest

from einvoicing.models import Invoice
from einvoicing.zatca.messages import KNOWN, SANDBOX_TEST_VAT, localize
from tenants.models import Membership

from .conftest import jwt_client

pytestmark = pytest.mark.django_db

REQUIRED_CODES = [
    "certificate-permissions", "BR-KSA-F-13", "invoiceHash_QRCODE_INVALID", "BR-KSA-09", "BR-KSA-63", "BR-KSA-64",
    "BR-KSA-65", "BR-KSA-10", "BR-CUSTOM-VALIDATION-01", "BR-KSA-36",
]


# --- ZATCA messages ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize("code", REQUIRED_CODES)
def test_known_codes_get_an_arabic_explanation_and_hints_and_keep_zatcas_english(code):
    english = "ZATCA's own English text"
    [message] = localize([{"code": code, "category": "KSA", "message": english}])
    assert message["message_en"] == english  # never replaced: the dashboard shows it under the Arabic
    assert message["message_ar"] and english not in message["message_ar"]  # a real explanation, not the generic prefix
    assert "رفضت الهيئة المستند" not in message["message_ar"]
    assert message["hint_ar"] and message["hint_en"]
    assert any("؀" <= ch <= "ۿ" for ch in message["message_ar"] + message["hint_ar"])
    assert not any("؀" <= ch <= "ۿ" for ch in message["hint_en"])


def test_specific_explanations_mention_the_right_thing():
    by_code = {m["code"]: m for m in localize([{"code": c, "message": "x"} for c in REQUIRED_CODES])}
    assert SANDBOX_TEST_VAT in by_code["certificate-permissions"]["hint_ar"] and SANDBOX_TEST_VAT in by_code["certificate-permissions"]["hint_en"]
    assert "10" in by_code["BR-KSA-F-13"]["message_ar"] and "10 digits" in by_code["BR-KSA-F-13"]["hint_en"]
    assert "المنطقة" in by_code["BR-KSA-10"]["message_ar"]
    assert "نفسه" in by_code["BR-CUSTOM-VALIDATION-01"]["message_ar"]
    assert "الإضافي" in by_code["BR-KSA-63"]["message_ar"]


def test_unknown_codes_keep_the_generic_fallback_and_have_no_hint():
    [message] = localize([{"code": "SOME-NEW-CODE", "category": "X", "message": "Something odd"}])
    assert message["message_ar"].startswith("رفضت الهيئة المستند أو نبّهت إلى الملاحظة (SOME-NEW-CODE)")
    assert message["message_ar"].endswith("Something odd")
    assert message["hint_ar"] == "" and message["hint_en"] == ""
    assert localize(["plain string"])[0]["message_ar"] == "plain string"
    assert localize(None) == []


def test_old_arabic_only_codes_still_work():
    [message] = localize([{"code": "invalid-pih", "message": "bad pih"}])
    assert message["message_ar"] == "هاش الفاتورة السابقة (PIH) غير صحيح." and message["hint_ar"] == ""


def test_every_known_entry_is_complete():
    for code, (arabic, hint_ar, hint_en) in KNOWN.items():
        assert arabic and hint_ar and hint_en, code


def test_invoice_api_returns_the_explanations(org, egs_unit, org_client, simplified_payload):
    uuid = org_client.post("/api/v1/invoices/", simplified_payload, format="json").json()["uuid"]
    Invoice.objects.filter(uuid=uuid).update(
        status="rejected",
        zatca_errors=[{"code": "BR-KSA-F-13", "category": "KSA", "message": "The CRN must be 10 digits"}],
        zatca_warnings=[{"code": "NEW-CODE", "category": "KSA", "message": "Heads up"}],
    )
    body = org_client.get(f"/api/v1/invoices/{uuid}/").json()
    error = body["zatca_errors"][0]
    assert error["message_en"] == "The CRN must be 10 digits" and "10" in error["message_ar"] and error["hint_ar"] and error["hint_en"]
    assert body["zatca_warnings"][0]["hint_ar"] == ""


# --- Sandbox test VAT -------------------------------------------------------------------------------------------


def test_owner_can_switch_a_sandbox_organization_to_the_test_vat(make_org, make_user):
    org = make_org(vat_number="300000000000003", environment="sandbox")
    owner = jwt_client(make_user(org))
    response = owner.patch("/api/v1/organization/", {"vat_number": SANDBOX_TEST_VAT}, format="json")
    assert response.status_code == 200 and response.json()["vat_number"] == SANDBOX_TEST_VAT
    org.refresh_from_db()
    assert org.vat_number == SANDBOX_TEST_VAT


def test_admin_can_viewer_cannot(make_org, make_user):
    org = make_org(vat_number="300000000000003", environment="sandbox")
    viewer = jwt_client(make_user(org, role=Membership.Role.VIEWER))
    assert viewer.patch("/api/v1/organization/", {"vat_number": SANDBOX_TEST_VAT}, format="json").status_code == 403
    admin = jwt_client(make_user(org, role=Membership.Role.ADMIN))
    assert admin.patch("/api/v1/organization/", {"vat_number": SANDBOX_TEST_VAT}, format="json").status_code == 200


@pytest.mark.parametrize("environment", ["simulation", "production"])
def test_vat_number_cannot_change_outside_the_sandbox(make_org, make_user, environment):
    org = make_org(vat_number="300000000000003", environment=environment)
    owner = jwt_client(make_user(org))
    response = owner.patch("/api/v1/organization/", {"vat_number": SANDBOX_TEST_VAT}, format="json")
    assert response.status_code == 400
    error = response.json()["errors"]["vat_number"]
    assert (error[0] if isinstance(error, list) else error)["code"] == "vat_locked"
    org.refresh_from_db()
    assert org.vat_number == "300000000000003"
    # saving the same VAT together with other fields is fine
    assert owner.patch("/api/v1/organization/", {"vat_number": "300000000000003", "name": "Renamed"}, format="json").status_code == 200


# --- CRN -----------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("crn", ["123456789", "12345678901", "10100100A0", "1010 10000", "", "١٢٣٤٥٦٧٨٩٠"])
def test_crn_must_be_exactly_ten_digits_in_settings(org, make_user, crn):
    owner = jwt_client(make_user(org))
    response = owner.patch("/api/v1/organization/", {"commercial_registration_number": crn}, format="json")
    assert response.status_code == 400, crn
    assert "commercial_registration_number" in response.json()["errors"]


def test_a_wrong_crn_can_be_corrected_in_settings(org, make_user):
    owner = jwt_client(make_user(org))
    response = owner.patch("/api/v1/organization/", {"commercial_registration_number": "1010010001"}, format="json")
    assert response.status_code == 200
    org.refresh_from_db()
    assert org.commercial_registration_number == "1010010001"


def test_registration_rejects_a_bad_crn(api_client):
    payload = {
        "email": "new@example.com", "password": "S3cure-pass-123",
        "organization": {
            "name": "Acme", "vat_number": "300000000000003", "commercial_registration_number": "12345",
            "street": "King Fahd Road", "building_number": "1234", "city": "Riyadh", "district": "Olaya", "postal_code": "12345",
        },
    }
    response = api_client.post("/api/v1/auth/register/", payload, format="json")
    assert response.status_code == 400
    assert "commercial_registration_number" in str(response.json())
