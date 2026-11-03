"""POST /api/v1/invoices/demo/ : the dashboard's "Send test invoice" (sandbox / simulation, owner/admin)."""
import httpx
import pytest
import respx

from billing.models import UsageCounter
from einvoicing.models import Invoice
from einvoicing.services import submission
from einvoicing.services.demo import ALTERNATIVE_BUYER_VAT, SAMPLE_BUYER
from tenants.models import Membership

from .conftest import api_key_client, jwt_client
from .test_submission import CLEAR_URL, REPORT_URL, REPORTED, cleared_body

pytestmark = pytest.mark.django_db

URL = "/api/v1/invoices/demo/"
LINES = [
    {"name": "قهوة عربية", "quantity": "2", "unit_price": "25.00", "tax_category": "S"},
    {"name": "تمر", "quantity": "1", "unit_price": "40.00", "tax_category": "S"},
]


@pytest.fixture
def queued(monkeypatch):
    calls = []
    monkeypatch.setattr(submission, "schedule_submission", lambda invoice_id, countdown=0: calls.append(invoice_id))
    monkeypatch.setattr(submission, "enqueue_submission", lambda invoice_id, countdown=0: calls.append(invoice_id))
    return calls


@pytest.fixture
def owner(org, make_user):
    return jwt_client(make_user(org))


def body(invoice_type="simplified", **extra):
    return {"invoice_type": invoice_type, "lines": LINES, **extra}


# --- Happy path -------------------------------------------------------------------------------------------------


@respx.mock
def test_simplified_demo_goes_through_validation_signing_and_reporting(owner, onboarded_unit, queued):
    response = owner.post(URL, body(), format="json")
    assert response.status_code == 201, response.content
    data = response.json()
    assert data["is_demo"] is True and data["status"] == "signed" and data["icv"] == 1 and data["invoice_hash"] and data["qr_code"]
    assert data["external_id"].startswith("DEMO-") and data["invoice_number"] == data["external_id"]
    assert [line["name"] for line in data["lines"]] == ["قهوة عربية", "تمر"]
    # totals were calculated by the server: 2 x 25 + 40 = 90, VAT 15 % = 13.50
    assert (data["line_extension_amount"], data["tax_amount"], data["payable_amount"]) == ("90.00", "13.50", "103.50")
    assert queued == [Invoice.objects.get(uuid=data["uuid"]).pk]  # auto-submit queued it, as for an API invoice

    route = respx.post(REPORT_URL).mock(return_value=httpx.Response(200, json=REPORTED))
    assert submission.submit_invoice(queued[0])["result"] == "reported"
    assert route.called
    assert Invoice.objects.get(uuid=data["uuid"]).status == "reported"


@respx.mock
def test_standard_demo_gets_a_valid_sample_buyer_and_is_cleared(owner, onboarded_unit, queued, org):
    data = owner.post(URL, body("standard"), format="json").json()
    invoice = Invoice.objects.get(uuid=data["uuid"])
    assert invoice.invoice_type == "standard" and invoice.is_demo
    assert invoice.buyer_name == SAMPLE_BUYER["name"]
    assert invoice.buyer_vat_number != org.vat_number  # a buyer must differ from the seller (BR-CUSTOM-VALIDATION-01)
    assert invoice.buyer_vat_number == ALTERNATIVE_BUYER_VAT  # the seller in the tests already uses the sample VAT
    assert all([invoice.buyer_street, invoice.buyer_building_number, invoice.buyer_additional_number, invoice.buyer_city, invoice.buyer_district, invoice.buyer_province, invoice.buyer_postal_code])
    route = respx.post(CLEAR_URL).mock(return_value=httpx.Response(200, json=cleared_body(invoice)))
    assert submission.submit_invoice(invoice.pk)["result"] == "cleared"
    assert route.called


def test_the_sample_buyer_vat_differs_from_the_seller():
    from einvoicing.services.demo import sample_buyer

    assert sample_buyer("399999999900003")["vat_number"] == "300000000000003"
    assert sample_buyer("300000000000003")["vat_number"] == ALTERNATIVE_BUYER_VAT


def test_the_buyer_and_lines_from_the_form_are_used(owner, onboarded_unit, queued):
    buyer = {**SAMPLE_BUYER, "name": "مشتري آخر", "vat_number": "399999999900003"}
    lines = [{"name": "خدمة توصيل", "quantity": "3", "unit_price": "10.00", "discount": "5.00", "tax_category": "S"}]
    data = owner.post(URL, {"invoice_type": "standard", "buyer": buyer, "lines": lines}, format="json").json()
    invoice = Invoice.objects.get(uuid=data["uuid"])
    assert invoice.buyer_name == "مشتري آخر" and invoice.buyer_vat_number == "399999999900003"
    assert (data["tax_inclusive_amount"], data["lines"][0]["name"]) == ("28.75", "خدمة توصيل")  # (30 - 5) x 1.15


def test_each_demo_gets_its_own_id_and_the_chain_advances(owner, onboarded_unit, queued):
    first = owner.post(URL, body(), format="json").json()
    second = owner.post(URL, body(), format="json").json()
    assert first["external_id"] != second["external_id"]
    assert (first["icv"], second["icv"]) == (1, 2)


def test_demo_counts_toward_usage(owner, onboarded_unit, queued, org):
    owner.post(URL, body(), format="json")
    owner.post(URL, body("standard"), format="json")
    assert UsageCounter.objects.get(organization=org).signed_count == 2


def test_list_flags_demo_invoices(owner, onboarded_unit, queued, org_client, simplified_payload):
    demo_uuid = owner.post(URL, body(), format="json").json()["uuid"]
    real_uuid = org_client.post("/api/v1/invoices/", simplified_payload, format="json").json()["uuid"]
    rows = {row["uuid"]: row for row in owner.get("/api/v1/invoices/").json()["results"]}
    assert rows[demo_uuid]["is_demo"] is True and rows[real_uuid]["is_demo"] is False


# --- Who and where ------------------------------------------------------------------------------------------------


def test_viewers_api_keys_and_anonymous_cannot(org, onboarded_unit, make_user, api_client):
    viewer = jwt_client(make_user(org, role=Membership.Role.VIEWER))
    assert viewer.post(URL, body(), format="json").status_code == 403
    assert api_key_client(org).post(URL, body(), format="json").status_code == 403
    assert api_client.post(URL, body(), format="json").status_code in (401, 403)
    assert not Invoice.objects.exists()


def test_admins_can(org, onboarded_unit, make_user, queued):
    admin = jwt_client(make_user(org, role=Membership.Role.ADMIN))
    assert admin.post(URL, body(), format="json").status_code == 201


@pytest.mark.parametrize("environment", ["sandbox", "simulation"])
def test_allowed_in_sandbox_and_simulation(org, onboarded_unit, owner, queued, environment):
    org.environment = environment
    org.save()
    assert owner.post(URL, body(), format="json").status_code == 201


def test_never_in_production(org, onboarded_unit, owner, queued):
    org.environment = "production"
    org.save()
    response = owner.post(URL, body(), format="json")
    assert response.status_code == 403
    assert response.json()["code"] == "demo_not_available" and response.json()["message_ar"]
    assert not Invoice.objects.exists()


# --- Problems -------------------------------------------------------------------------------------------------------


def test_a_unit_that_is_not_onboarded_is_refused_and_leaves_nothing_behind(owner, egs_unit):
    response = owner.post(URL, body(), format="json")
    assert response.status_code == 409 and response.json()["code"] == "egs_unit_not_onboarded"
    assert not Invoice.objects.exists()


def test_the_unit_can_be_chosen_and_must_belong_to_the_organization(owner, onboarded_unit, other_egs_unit, queued):
    assert owner.post(URL, body(egs_unit_id=onboarded_unit.pk), format="json").status_code == 201
    other = owner.post(URL, body(egs_unit_id=other_egs_unit.pk), format="json")
    assert other.status_code == 400 and "egs_unit_id" in other.json()["errors"]


@pytest.mark.parametrize("payload", [
    {"invoice_type": "simplified", "lines": []},
    {"invoice_type": "other", "lines": LINES},
    {"invoice_type": "simplified", "lines": [{"name": "x", "quantity": "0", "unit_price": "1", "tax_category": "S"}]},
    {"invoice_type": "simplified", "lines": [{"name": "x", "quantity": "1", "unit_price": "1", "tax_category": "ZZ"}]},
    {"invoice_type": "standard", "buyer": {"name": "No address"}, "lines": LINES},  # a standard invoice needs a full buyer
])
def test_invalid_forms_are_400_and_create_nothing(owner, onboarded_unit, payload):
    response = owner.post(URL, payload, format="json")
    assert response.status_code == 400, response.content
    assert not Invoice.objects.exists()
