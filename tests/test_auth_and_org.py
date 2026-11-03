import pytest
from rest_framework.test import APIClient

from accounts.models import User
from tenants.models import Membership, Organization

from .conftest import ORG_DEFAULTS, jwt_client

pytestmark = pytest.mark.django_db

REGISTER_PAYLOAD = {
    "email": "Owner@Example.com",
    "password": "S3cure-pass-123",
    "first_name": "Farah",
    "organization": ORG_DEFAULTS,
}


def test_register_creates_user_org_and_owner_membership(api_client):
    response = api_client.post("/api/v1/auth/register/", REGISTER_PAYLOAD, format="json")
    assert response.status_code == 201, response.json()
    body = response.json()
    assert body["access"] and body["refresh"]
    user = User.objects.get(email="owner@example.com")
    org = Organization.objects.get(pk=body["organization"]["id"])
    membership = Membership.objects.get(user=user, organization=org)
    assert membership.role == "owner"
    assert org.environment == "sandbox"
    assert org.country_code == "SA"


def test_register_duplicate_email(api_client):
    api_client.post("/api/v1/auth/register/", REGISTER_PAYLOAD, format="json")
    response = api_client.post("/api/v1/auth/register/", REGISTER_PAYLOAD, format="json")
    assert response.status_code == 400
    assert response.json()["errors"]["email"][0]["code"] == "email_taken"


def test_register_is_atomic_on_invalid_org(api_client):
    payload = {**REGISTER_PAYLOAD, "organization": {**ORG_DEFAULTS, "postal_code": "1"}}
    response = api_client.post("/api/v1/auth/register/", payload, format="json")
    assert response.status_code == 400
    assert not User.objects.exists()


def test_login_refresh_and_use_jwt(api_client):
    api_client.post("/api/v1/auth/register/", REGISTER_PAYLOAD, format="json")
    response = api_client.post(
        "/api/v1/auth/login/", {"email": "owner@example.com", "password": "S3cure-pass-123"}, format="json"
    )
    assert response.status_code == 200
    tokens = response.json()

    refreshed = api_client.post("/api/v1/auth/refresh/", {"refresh": tokens["refresh"]}, format="json")
    assert refreshed.status_code == 200

    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")
    response = client.get("/api/v1/organization/")
    assert response.status_code == 200
    assert response.json()["vat_number"] == ORG_DEFAULTS["vat_number"]


def test_login_wrong_password_is_bilingual(api_client):
    api_client.post("/api/v1/auth/register/", REGISTER_PAYLOAD, format="json")
    response = api_client.post("/api/v1/auth/login/", {"email": "owner@example.com", "password": "nope"}, format="json")
    assert response.status_code == 401
    assert response.json()["code"] == "no_active_account"
    assert response.json()["message_ar"]


def test_bad_jwt_is_bilingual():
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION="Bearer not-a-token")
    response = client.get("/api/v1/organization/")
    assert response.status_code == 401
    assert response.json()["code"] == "token_not_valid"


def test_owner_can_patch_organization(org, make_user):
    client = jwt_client(make_user(org))
    response = client.patch("/api/v1/organization/", {"name": "New Name", "environment": "simulation"}, format="json")
    assert response.status_code == 200
    org.refresh_from_db()
    assert org.name == "New Name" and org.environment == "simulation"


def test_patch_organization_validates_vat(org, make_user):
    client = jwt_client(make_user(org))
    response = client.patch("/api/v1/organization/", {"vat_number": "300000000000004"}, format="json")
    assert response.status_code == 400
    assert response.json()["errors"]["vat_number"][0]["code"] == "invalid_vat_number"


def test_viewer_cannot_patch_organization(org, make_user):
    client = jwt_client(make_user(org, role=Membership.Role.VIEWER))
    assert client.get("/api/v1/organization/").status_code == 200
    assert client.patch("/api/v1/organization/", {"name": "x"}, format="json").status_code == 403


def test_user_without_membership_is_forbidden(make_user):
    client = jwt_client(make_user())
    response = client.get("/api/v1/organization/")
    assert response.status_code == 403
    assert response.json()["code"] == "no_organization"


def test_openapi_docs_available(api_client):
    assert api_client.get("/api/schema/").status_code == 200
    assert api_client.get("/api/docs/").status_code == 200
