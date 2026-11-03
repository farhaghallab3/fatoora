import pytest
from rest_framework.test import APIClient

from api_keys.models import APIKey
from api_keys.services import create_api_key, hash_key

from .conftest import jwt_client

pytestmark = pytest.mark.django_db


def test_create_key_shows_full_key_once_and_stores_only_hash(org, make_user):
    client = jwt_client(make_user(org))
    response = client.post("/api/v1/api-keys/", {"name": "Laravel ERP"}, format="json")
    assert response.status_code == 201
    body = response.json()
    raw_key = body["key"]
    assert raw_key.startswith("fc_test_")  # sandbox org -> test key
    assert body["prefix"] == raw_key[:16]

    api_key = APIKey.objects.get()
    assert api_key.hashed_key == hash_key(raw_key)
    assert raw_key not in str(APIKey.objects.values().get())

    listed = client.get("/api/v1/api-keys/").json()["results"][0]
    assert "key" not in listed
    detail = client.get(f"/api/v1/api-keys/{api_key.pk}/").json()
    assert "key" not in detail


def test_production_org_gets_live_key(make_org, make_user):
    org = make_org(environment="production")
    client = jwt_client(make_user(org))
    response = client.post("/api/v1/api-keys/", {"name": "Prod"}, format="json")
    assert response.json()["key"].startswith("fc_live_")


def test_api_key_authenticates_and_sets_organization(org, egs_unit):
    api_key, raw_key = create_api_key(organization=org, name="POS")
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Api-Key {raw_key}")
    response = client.get("/api/v1/invoices/")
    assert response.status_code == 200
    api_key.refresh_from_db()
    assert api_key.last_used_at is not None


@pytest.mark.parametrize(
    "header",
    ["Api-Key fc_test_doesnotexist", "Api-Key", "Api-Key a b", "Api-Key not_our_format"],
)
def test_invalid_api_key_is_rejected_with_401(org, header):
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=header)
    response = client.get("/api/v1/invoices/")
    assert response.status_code == 401
    body = response.json()
    assert body["code"] in {"invalid_api_key", "malformed_api_key_header"}
    assert body["message_ar"]
    assert response["WWW-Authenticate"]


def test_no_credentials_is_401(api_client):
    response = api_client.get("/api/v1/invoices/")
    assert response.status_code == 401
    assert response.json()["code"] == "not_authenticated"


def test_revoked_key_is_rejected(org, make_user):
    api_key, raw_key = create_api_key(organization=org, name="POS")
    owner_client = jwt_client(make_user(org))
    assert owner_client.delete(f"/api/v1/api-keys/{api_key.pk}/").status_code == 204
    api_key.refresh_from_db()
    assert api_key.is_active is False

    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Api-Key {raw_key}")
    assert client.get("/api/v1/invoices/").status_code == 401


def test_key_of_inactive_organization_is_rejected(org):
    _, raw_key = create_api_key(organization=org, name="POS")
    org.is_active = False
    org.save()
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Api-Key {raw_key}")
    assert client.get("/api/v1/invoices/").status_code == 401


def test_api_key_cannot_manage_api_keys_or_organization(org_client):
    response = org_client.post("/api/v1/api-keys/", {"name": "Sneaky"}, format="json")
    assert response.status_code == 403
    assert response.json()["code"] == "dashboard_only"
    assert org_client.get("/api/v1/organization/").status_code == 403
    assert org_client.get("/api/v1/egs-units/").status_code == 403


def test_viewer_cannot_create_api_keys(org, make_user):
    from tenants.models import Membership

    client = jwt_client(make_user(org, role=Membership.Role.VIEWER))
    response = client.post("/api/v1/api-keys/", {"name": "Nope"}, format="json")
    assert response.status_code == 403
    assert response.json()["code"] == "insufficient_role"
    assert client.get("/api/v1/api-keys/").status_code == 200
