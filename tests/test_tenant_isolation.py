import pytest

from api_keys.services import create_api_key
from einvoicing.models import Invoice

from .conftest import jwt_client

pytestmark = pytest.mark.django_db


@pytest.fixture
def invoice_b(other_org_client, simplified_payload):
    response = other_org_client.post("/api/v1/invoices/", simplified_payload, format="json")
    assert response.status_code == 201
    return Invoice.objects.get(uuid=response.json()["uuid"])


def test_org_a_cannot_list_org_b_invoices(org_client, invoice_b):
    response = org_client.get("/api/v1/invoices/")
    assert response.status_code == 200
    assert response.json()["count"] == 0


def test_org_a_cannot_retrieve_org_b_invoice(org_client, invoice_b):
    response = org_client.get(f"/api/v1/invoices/{invoice_b.uuid}/")
    assert response.status_code == 404
    assert response.json()["code"] == "not_found"


def test_same_external_id_in_two_orgs_creates_two_invoices(org_client, invoice_b, simplified_payload):
    response = org_client.post("/api/v1/invoices/", simplified_payload, format="json")
    assert response.status_code == 201
    assert response.json()["uuid"] != str(invoice_b.uuid)
    assert Invoice.objects.count() == 2


def test_org_a_cannot_use_org_b_egs_unit(org_client, other_egs_unit, simplified_payload):
    simplified_payload["egs_unit_id"] = other_egs_unit.pk
    response = org_client.post("/api/v1/invoices/", simplified_payload, format="json")
    assert response.status_code == 400
    assert response.json()["errors"]["egs_unit_id"][0]["code"] == "egs_unit_not_found"


def test_dashboard_user_only_sees_own_org(org, other_org, egs_unit, other_egs_unit, make_user, invoice_b):
    client = jwt_client(make_user(org))
    assert client.get("/api/v1/invoices/").json()["count"] == 0
    assert client.get(f"/api/v1/invoices/{invoice_b.uuid}/").status_code == 404

    units = client.get("/api/v1/egs-units/").json()["results"]
    assert [u["id"] for u in units] == [egs_unit.pk]
    assert client.get(f"/api/v1/egs-units/{other_egs_unit.pk}/").status_code == 404
    assert client.patch(f"/api/v1/egs-units/{other_egs_unit.pk}/", {"name": "x"}, format="json").status_code == 404
    assert client.delete(f"/api/v1/egs-units/{other_egs_unit.pk}/").status_code == 404

    assert client.get("/api/v1/organization/").json()["id"] == org.pk


def test_org_a_cannot_see_or_revoke_org_b_api_keys(org, other_org, make_user):
    key_b, _ = create_api_key(organization=other_org, name="B key")
    client = jwt_client(make_user(org))
    assert client.get("/api/v1/api-keys/").json()["count"] == 0
    assert client.delete(f"/api/v1/api-keys/{key_b.pk}/").status_code == 404
    key_b.refresh_from_db()
    assert key_b.is_active


def test_organization_header_cannot_select_foreign_org(org, other_org, make_user):
    client = jwt_client(make_user(org))
    response = client.get("/api/v1/organization/", HTTP_X_ORGANIZATION_ID=str(other_org.pk))
    assert response.status_code == 403
    assert response.json()["code"] == "no_organization"


def test_user_in_two_orgs_selects_with_header(org, other_org, make_user):
    from tenants.models import Membership

    user = make_user(org)
    Membership.objects.create(user=user, organization=other_org, role=Membership.Role.VIEWER)
    client = jwt_client(user)
    assert client.get("/api/v1/organization/").json()["id"] == org.pk
    response = client.get("/api/v1/organization/", HTTP_X_ORGANIZATION_ID=str(other_org.pk))
    assert response.json()["id"] == other_org.pk
    # Viewer in the other org: read-only there.
    response = client.patch(
        "/api/v1/organization/", {"name": "Hacked"}, format="json", HTTP_X_ORGANIZATION_ID=str(other_org.pk)
    )
    assert response.status_code == 403
