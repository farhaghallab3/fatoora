import copy

import pytest
from rest_framework.test import APIClient

from accounts.models import User
from api_keys.services import create_api_key
from einvoicing.models import EGSUnit
from tenants.models import Membership, Organization

ORG_DEFAULTS = {
    "name": "Acme Trading",
    "name_ar": "شركة أكمي للتجارة",
    "vat_number": "300000000000003",
    "commercial_registration_number": "1010010000",
    "street": "King Fahd Road",
    "building_number": "1234",
    "city": "Riyadh",
    "district": "Al Olaya",
    "additional_number": "5678",
    "province": "Riyadh Region",
    "postal_code": "12345",
}


@pytest.fixture
def make_org(db):
    def _make(**overrides):
        return Organization.objects.create(**{**ORG_DEFAULTS, **overrides})

    return _make


@pytest.fixture
def make_user(db):
    counter = {"n": 0}

    def _make(organization=None, role=Membership.Role.OWNER, **kwargs):
        counter["n"] += 1
        email = kwargs.pop("email", f"user{counter['n']}@example.com")
        user = User.objects.create_user(email=email, password="S3cure-pass-123", **kwargs)
        if organization is not None:
            Membership.objects.create(user=user, organization=organization, role=role)
        return user

    return _make


@pytest.fixture
def org(make_org):
    return make_org()


@pytest.fixture
def other_org(make_org):
    return make_org(name="Other Co", vat_number="311111111111113")


@pytest.fixture
def egs_unit(org):
    return EGSUnit.objects.create(organization=org, name="Main POS")


@pytest.fixture
def other_egs_unit(other_org):
    return EGSUnit.objects.create(organization=other_org, name="Other POS")


@pytest.fixture
def api_client():
    return APIClient()


def api_key_client(organization) -> APIClient:
    _, raw_key = create_api_key(organization=organization, name="Test key")
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Api-Key {raw_key}")
    return client


def jwt_client(user) -> APIClient:
    client = APIClient()
    client.force_authenticate(user=user)
    return client


@pytest.fixture
def org_client(org, egs_unit):
    return api_key_client(org)


@pytest.fixture
def other_org_client(other_org, other_egs_unit):
    return api_key_client(other_org)


SIMPLIFIED_PAYLOAD = {
    "external_id": "POS-0001",
    "invoice_number": "INV-0001",
    "invoice_type": "simplified",
    "document_type": "invoice",
    "issue_date": "2026-11-02",
    "issue_time": "14:30:00",
    "currency": "SAR",
    "lines": [
        {"name": "Coffee", "quantity": "2", "unit_price": "10.00", "tax_category": "S"},
        {"name": "Cake", "quantity": "1", "unit_price": "25.50", "discount": "5.50", "tax_category": "S"},
    ],
    # lines: 20.00 + 20.00 = 40.00 ; VAT 15% = 6.00
    "line_extension_amount": "40.00",
    "tax_exclusive_amount": "40.00",
    "tax_amount": "6.00",
    "tax_inclusive_amount": "46.00",
    "payable_amount": "46.00",
}

BUYER = {
    "name": "Buyer Co",
    "vat_number": "399999999900003",
    "crn": "1010020000",
    "street": "Prince Sultan St",
    "building_number": "4321",
    "city": "Jeddah",
    "district": "Al Rawdah",
    "additional_number": "8765",
    "province": "Makkah Region",
    "postal_code": "23435",
    "country_code": "SA",
}


@pytest.fixture
def simplified_payload():
    return copy.deepcopy(SIMPLIFIED_PAYLOAD)


@pytest.fixture
def standard_payload():
    payload = copy.deepcopy(SIMPLIFIED_PAYLOAD)
    payload.update({"external_id": "ERP-0001", "invoice_type": "standard", "buyer": copy.deepcopy(BUYER)})
    return payload


@pytest.fixture
def onboarded_unit(egs_unit):
    """An EGS unit that finished onboarding (certificates are real X.509 signed by a fake CA, no network)."""
    from django.utils import timezone

    from einvoicing.services import onboarding

    from .zatca_helpers import FAKE_SECRET, issue_token

    unit = onboarding.generate_csr(egs_unit)
    unit.compliance_csid_token = issue_token(unit.csr)
    unit.compliance_csid_secret = FAKE_SECRET
    unit.compliance_request_id = "1234567890123"
    unit.production_csid_token = issue_token(unit.csr)
    unit.production_csid_secret = FAKE_SECRET
    unit.onboarding_status = EGSUnit.OnboardingStatus.PRODUCTION_CSID
    unit.onboarded_at = timezone.now()
    unit.save()
    return unit


@pytest.fixture
def make_invoice(org, egs_unit):
    """Create a validated invoice through the real serializer + service (all totals recalculated)."""
    from einvoicing.serializers import InvoiceCreateSerializer
    from einvoicing.services import create_invoice

    counter = {"n": 0}

    def _make(payload, **overrides):
        counter["n"] += 1
        data = copy.deepcopy(payload)
        data["external_id"] = f"EXT-{counter['n']}"
        data["invoice_number"] = f"INV-{counter['n']:04d}"
        data.update(overrides)
        serializer = InvoiceCreateSerializer(data=data, context={"organization": org})
        assert serializer.is_valid(), serializer.errors
        invoice, _ = create_invoice(org, serializer.validated_data, raw_payload=data)
        return invoice

    return _make
