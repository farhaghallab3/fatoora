import pytest
from django.core.exceptions import ValidationError

from core.validators import vat_number_validator
from tenants.models import Organization

from .conftest import ORG_DEFAULTS


@pytest.mark.parametrize("vat", ["300000000000003", "312345678901233", "399999999999993"])
def test_valid_vat_numbers(vat):
    vat_number_validator(vat)


@pytest.mark.parametrize(
    "vat",
    [
        "200000000000003",  # does not start with 3
        "300000000000002",  # does not end with 3
        "30000000000003",  # 14 digits
        "3000000000000003",  # 16 digits
        "3000000000A0003",  # non-digit
        "",
    ],
)
def test_invalid_vat_numbers(vat):
    with pytest.raises(ValidationError) as exc:
        vat_number_validator(vat)
    assert exc.value.code == "invalid_vat_number"


@pytest.mark.django_db
@pytest.mark.parametrize(
    "field,value",
    [("vat_number", "123"), ("building_number", "12"), ("postal_code", "1234"), ("commercial_registration_number", "12AB")],
)
def test_organization_field_validation(field, value):
    org = Organization(**{**ORG_DEFAULTS, field: value})
    with pytest.raises(ValidationError) as exc:
        org.full_clean()
    assert field in exc.value.message_dict


@pytest.mark.django_db
def test_register_rejects_bad_vat_with_bilingual_error(api_client):
    response = api_client.post(
        "/api/v1/auth/register/",
        {
            "email": "owner@example.com",
            "password": "S3cure-pass-123",
            "organization": {**ORG_DEFAULTS, "vat_number": "100000000000001"},
        },
        format="json",
    )
    assert response.status_code == 400
    error = response.json()["errors"]["organization"]["vat_number"][0]
    assert error["code"] == "invalid_vat_number"
    assert error["message_en"] and error["message_ar"]
