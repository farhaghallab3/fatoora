import json

import httpx
import pytest
import respx
from django.core.management import call_command
from django.db import connection

from einvoicing.models import EGSUnit, OnboardingLog
from einvoicing.services import onboarding
from tenants.models import Membership

from .conftest import api_key_client, jwt_client
from .zatca_helpers import FAKE_SECRET, NOT_AFTER, SANDBOX_URL, compliance_success_body

pytestmark = pytest.mark.django_db

COMPLIANCE_URL = f"{SANDBOX_URL}/compliance"


@pytest.fixture
def owner_client(org, make_user):
    return jwt_client(make_user(org))


def _mock_success():
    def handler(request):
        csr_pem = __import__("base64").b64decode(json.loads(request.content)["csr"]).decode()
        return httpx.Response(200, json=compliance_success_body(csr_pem))

    return respx.post(COMPLIANCE_URL).mock(side_effect=handler)


def _all_text(*objs) -> str:
    return json.dumps(objs, default=str, ensure_ascii=False)


# --- Services --------------------------------------------------------------------------------


def test_generate_csr_creates_key_and_sets_status(egs_unit):
    unit = onboarding.generate_csr(egs_unit)
    assert unit.onboarding_status == "csr_generated"
    assert unit.private_key.startswith("-----BEGIN EC PRIVATE KEY-----")
    assert unit.csr.startswith("-----BEGIN CERTIFICATE REQUEST-----")
    assert unit.common_name == f"FatooraConnect-{unit.pk}-300000000000003"
    log = OnboardingLog.objects.get(egs_unit=unit)
    assert log.step == "generate_csr" and log.success


def test_generate_csr_reuses_existing_key(egs_unit):
    first = onboarding.generate_csr(egs_unit)
    second = onboarding.generate_csr(first)
    assert second.private_key == first.private_key


def test_generate_csr_refuses_when_production_csid_exists(egs_unit):
    egs_unit.production_csid_token = "prod-token"
    egs_unit.save()
    with pytest.raises(onboarding.OnboardingError) as info:
        onboarding.generate_csr(egs_unit)
    assert info.value.code == "production_csid_exists"
    assert info.value.http_status == 409
    assert onboarding.generate_csr(egs_unit, force=True).onboarding_status == "csr_generated"


def test_generate_csr_data_error_is_logged(make_org):
    org = make_org(vat_number="399999999910003")  # VAT group without member TIN
    unit = EGSUnit.objects.create(organization=org, name="POS")
    with pytest.raises(onboarding.OnboardingError) as info:
        onboarding.generate_csr(unit)
    assert info.value.code == "vat_group_tin_required"
    unit.refresh_from_db()
    assert unit.onboarding_status == "not_started"
    assert unit.onboarding_error["code"] == "vat_group_tin_required"
    assert OnboardingLog.objects.get(egs_unit=unit).success is False


@respx.mock
def test_obtain_compliance_csid_success_stores_fields(egs_unit):
    route = _mock_success()
    unit = onboarding.obtain_compliance_csid(onboarding.generate_csr(egs_unit), "123345")
    assert route.call_count == 1
    unit.refresh_from_db()
    assert unit.onboarding_status == "compliance_csid"
    assert unit.compliance_request_id == "1234567890123"
    assert unit.compliance_csid_secret == FAKE_SECRET
    assert unit.compliance_csid_token
    assert unit.certificate.startswith("-----BEGIN CERTIFICATE-----")
    assert unit.certificate_expires_at == NOT_AFTER
    assert unit.onboarding_error is None
    assert unit.onboarded_at is None  # set when the production CSID is issued (Phase 3)

    # token and secret are encrypted at rest
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT compliance_csid_token, compliance_csid_secret FROM einvoicing_egsunit WHERE id = %s", [unit.pk]
        )
        raw_token, raw_secret = cursor.fetchone()
    assert raw_token.startswith("gAAAA") and raw_secret.startswith("gAAAA")
    assert FAKE_SECRET not in raw_secret

    log = OnboardingLog.objects.get(egs_unit=unit, step="compliance_csid")
    assert log.success and log.response_status_code == 200
    assert log.response_body["requestID"] == 1234567890123


@respx.mock
def test_obtain_compliance_csid_400_marks_failed(egs_unit):
    respx.post(COMPLIANCE_URL).mock(
        return_value=httpx.Response(
            400, json={"errorCode": "400", "errorCategory": "Invalid-OTP", "errorMessage": "The provided OTP is invalid"}
        )
    )
    unit = onboarding.generate_csr(egs_unit)
    with pytest.raises(onboarding.OnboardingError) as info:
        onboarding.obtain_compliance_csid(unit, "111111")
    payload = info.value.payload
    assert info.value.http_status == 400
    assert payload["code"] == "zatca_invalid_otp"
    assert "The provided OTP is invalid" in payload["message_en"]
    assert payload["message_ar"].startswith("رفضت هيئة الزكاة")
    assert payload["zatca"] == {"status_code": 400, "code": "Invalid-OTP", "message": "The provided OTP is invalid"}

    unit.refresh_from_db()
    assert unit.onboarding_status == "failed"
    assert unit.onboarding_error["code"] == "zatca_invalid_otp"
    assert unit.compliance_csid_token == ""
    log = OnboardingLog.objects.get(egs_unit=unit, step="compliance_csid")
    assert log.success is False and log.response_status_code == 400
    assert log.request_summary["headers"]["OTP"] == "[REDACTED]"
    assert "111111" not in _all_text(log.request_summary, log.response_body)


@respx.mock
def test_failed_with_csr_can_retry(egs_unit):
    respx.post(COMPLIANCE_URL).mock(return_value=httpx.Response(503))
    unit = onboarding.generate_csr(egs_unit)
    with pytest.raises(onboarding.OnboardingError) as info:
        onboarding.obtain_compliance_csid(unit, "123345")
    assert info.value.code == "zatca_unavailable" and info.value.http_status == 502
    unit.refresh_from_db()
    assert unit.onboarding_status == "failed"

    respx.reset()
    _mock_success()
    assert onboarding.obtain_compliance_csid(unit, "123345").onboarding_status == "compliance_csid"


def test_obtain_requires_csr(egs_unit):
    with pytest.raises(onboarding.OnboardingError) as info:
        onboarding.obtain_compliance_csid(egs_unit, "123345")
    assert info.value.code == "onboarding_invalid_state"
    assert info.value.http_status == 409


def test_obtain_validates_otp(egs_unit):
    with pytest.raises(onboarding.OnboardingError) as info:
        onboarding.obtain_compliance_csid(egs_unit, "12ab")
    assert info.value.code == "invalid_otp"


@respx.mock
def test_obtain_twice_is_refused(egs_unit):
    _mock_success()
    unit = onboarding.obtain_compliance_csid(onboarding.generate_csr(egs_unit), "123345")
    with pytest.raises(onboarding.OnboardingError) as info:
        onboarding.obtain_compliance_csid(unit, "123345")
    assert info.value.code == "onboarding_invalid_state"


@respx.mock
def test_regenerating_csr_clears_compliance_csid(egs_unit):
    _mock_success()
    unit = onboarding.obtain_compliance_csid(onboarding.generate_csr(egs_unit), "123345")
    unit = onboarding.generate_csr(unit)
    assert unit.onboarding_status == "csr_generated"
    assert unit.compliance_csid_token == "" and unit.compliance_csid_secret == ""
    assert unit.compliance_request_id == "" and unit.certificate == ""


@pytest.mark.django_db(transaction=True)
def test_locked_unit_reports_in_progress(org):
    """A second onboarding while the row is locked fails fast instead of running twice."""
    import threading

    from django.db import connections, transaction

    unit = EGSUnit.objects.create(organization=org, name="POS")
    locked, release = threading.Event(), threading.Event()

    def hold_lock():
        try:
            with transaction.atomic():
                EGSUnit.objects.select_for_update().get(pk=unit.pk)
                locked.set()
                release.wait(5)
        finally:
            connections.close_all()

    thread = threading.Thread(target=hold_lock)
    thread.start()
    try:
        assert locked.wait(5)
        with pytest.raises(onboarding.OnboardingError) as info:
            onboarding.generate_csr(unit)
        assert info.value.code == "onboarding_in_progress"
    finally:
        release.set()
        thread.join()


# --- API -------------------------------------------------------------------------------------


@respx.mock
def test_api_full_flow_never_exposes_secrets(owner_client, egs_unit):
    _mock_success()
    response = owner_client.post(f"/api/v1/egs-units/{egs_unit.pk}/generate-csr/", {}, format="json")
    assert response.status_code == 200, response.json()
    body = response.json()
    assert body["status"] == "csr_generated"
    assert body["csr"].startswith("-----BEGIN CERTIFICATE REQUEST-----")
    assert "PRIVATE KEY" not in response.content.decode()

    response = owner_client.post(f"/api/v1/egs-units/{egs_unit.pk}/compliance-csid/", {"otp": "123345"}, format="json")
    assert response.status_code == 200, response.json()
    body = response.json()
    assert body["status"] == "compliance_csid"
    assert body["compliance_request_id"] == "1234567890123"
    assert body["certificate"]["serial_number"] == "1730000000001"

    status_response = owner_client.get(f"/api/v1/egs-units/{egs_unit.pk}/onboarding/")
    assert status_response.status_code == 200
    status_body = status_response.json()
    assert status_body["status"] == "compliance_csid"
    assert status_body["has_compliance_csid"] is True
    assert [log["step"] for log in status_body["logs"]] == ["compliance_csid", "generate_csr"]

    detail = owner_client.get(f"/api/v1/egs-units/{egs_unit.pk}/")
    unit = EGSUnit.objects.get(pk=egs_unit.pk)
    for resp in (response, status_response, detail):
        text = resp.content.decode()
        assert FAKE_SECRET not in text
        assert unit.compliance_csid_token not in text
        assert "PRIVATE KEY" not in text
        assert "123345" not in text

    logs_text = _all_text(*OnboardingLog.objects.values("request_summary", "response_body"))
    assert FAKE_SECRET not in logs_text
    assert unit.compliance_csid_token not in logs_text
    assert "123345" not in logs_text
    assert "PRIVATE KEY" not in logs_text


@respx.mock
def test_api_zatca_400_returns_bilingual_error(owner_client, egs_unit):
    respx.post(COMPLIANCE_URL).mock(
        return_value=httpx.Response(
            400, json={"errorCode": "400", "errorCategory": "Invalid-CSR", "errorMessage": "The provided CSR is invalid."}
        )
    )
    owner_client.post(f"/api/v1/egs-units/{egs_unit.pk}/generate-csr/", {}, format="json")
    response = owner_client.post(f"/api/v1/egs-units/{egs_unit.pk}/compliance-csid/", {"otp": "123345"}, format="json")
    assert response.status_code == 400
    body = response.json()
    assert body["code"] == "zatca_invalid_csr"
    assert body["message_en"] and body["message_ar"]
    assert body["zatca"]["code"] == "Invalid-CSR"
    status_body = owner_client.get(f"/api/v1/egs-units/{egs_unit.pk}/onboarding/").json()
    assert status_body["status"] == "failed"
    assert status_body["last_error"]["code"] == "zatca_invalid_csr"


@pytest.mark.parametrize("otp", ["12345", "1234567", "abcdef", "", None])
def test_api_otp_must_be_six_digits(owner_client, egs_unit, otp):
    payload = {} if otp is None else {"otp": otp}
    response = owner_client.post(f"/api/v1/egs-units/{egs_unit.pk}/compliance-csid/", payload, format="json")
    assert response.status_code == 400
    assert response.json()["code"] == "validation_error"
    assert "otp" in response.json()["errors"]


def test_api_compliance_without_csr_is_409(owner_client, egs_unit):
    response = owner_client.post(f"/api/v1/egs-units/{egs_unit.pk}/compliance-csid/", {"otp": "123345"}, format="json")
    assert response.status_code == 409
    assert response.json()["code"] == "onboarding_invalid_state"


def test_api_tenant_isolation(owner_client, other_egs_unit):
    for method, path, data in (
        ("post", "generate-csr", {}),
        ("post", "compliance-csid", {"otp": "123345"}),
        ("get", "onboarding", None),
    ):
        response = getattr(owner_client, method)(f"/api/v1/egs-units/{other_egs_unit.pk}/{path}/", data, format="json")
        assert response.status_code == 404, path
    other_egs_unit.refresh_from_db()
    assert other_egs_unit.onboarding_status == "not_started"
    assert other_egs_unit.private_key == ""


@pytest.mark.parametrize("path, method", [("generate-csr", "post"), ("compliance-csid", "post"), ("onboarding", "get")])
def test_api_viewer_gets_403(org, egs_unit, make_user, path, method):
    client = jwt_client(make_user(org, role=Membership.Role.VIEWER))
    response = getattr(client, method)(f"/api/v1/egs-units/{egs_unit.pk}/{path}/", {"otp": "123345"}, format="json")
    assert response.status_code == 403
    assert response.json()["code"] == "insufficient_role"


def test_api_admin_allowed(org, egs_unit, make_user):
    client = jwt_client(make_user(org, role=Membership.Role.ADMIN))
    assert client.post(f"/api/v1/egs-units/{egs_unit.pk}/generate-csr/", {}, format="json").status_code == 200


def test_api_key_cannot_onboard(org, egs_unit):
    client = api_key_client(org)
    response = client.post(f"/api/v1/egs-units/{egs_unit.pk}/generate-csr/", {}, format="json")
    assert response.status_code == 403
    assert response.json()["code"] == "dashboard_only"


def test_onboarding_logs_limited_to_20(owner_client, egs_unit):
    for _ in range(25):
        OnboardingLog.objects.create(egs_unit=egs_unit, step="generate_csr", success=True)
    body = owner_client.get(f"/api/v1/egs-units/{egs_unit.pk}/onboarding/").json()
    assert len(body["logs"]) == 20


def test_egs_unit_api_accepts_common_name_and_tin(owner_client, egs_unit):
    response = owner_client.patch(
        f"/api/v1/egs-units/{egs_unit.pk}/", {"common_name": "POS-1", "vat_group_member_tin": "3123456789"}, format="json"
    )
    assert response.status_code == 200
    assert response.json()["common_name"] == "POS-1"
    bad = owner_client.patch(f"/api/v1/egs-units/{egs_unit.pk}/", {"vat_group_member_tin": "12"}, format="json")
    assert bad.status_code == 400


# --- Management command ----------------------------------------------------------------------


@respx.mock
def test_management_command_uses_sandbox_otp(egs_unit, capsys, settings):
    settings.ZATCA_SANDBOX_OTP = "654321"
    route = _mock_success()
    call_command("zatca_onboard", str(egs_unit.pk))
    assert route.calls.last.request.headers["OTP"] == "654321"
    out = capsys.readouterr().out
    assert "Compliance CSID issued" in out
    assert FAKE_SECRET not in out
    assert "PRIVATE KEY" not in out
    egs_unit.refresh_from_db()
    assert egs_unit.onboarding_status == "compliance_csid"


def test_management_command_requires_otp_outside_sandbox(egs_unit):
    from django.core.management.base import CommandError

    egs_unit.organization.environment = "simulation"
    egs_unit.organization.save()
    with pytest.raises(CommandError):
        call_command("zatca_onboard", str(egs_unit.pk))
