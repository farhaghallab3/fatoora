"""Compliance checks + Production CSID (respx mocks) and their API / command."""
import base64
import json

import httpx
import pytest
import respx
from django.core.management import call_command

from einvoicing.constants import INITIAL_PIH
from einvoicing.models import EGSUnit, Invoice, OnboardingLog
from einvoicing.services import onboarding
from einvoicing.zatca import signing as zs
from einvoicing.zatca.client import ZatcaClient
from einvoicing.zatca.exceptions import ZatcaAPIError, ZatcaInvalidResponseError

from .conftest import api_key_client, jwt_client
from .zatca_helpers import FAKE_SECRET, SANDBOX_URL, compliance_success_body, issue_token

pytestmark = pytest.mark.django_db

CHECK_URL = f"{SANDBOX_URL}/compliance/invoices"
PRODUCTION_URL = f"{SANDBOX_URL}/production/csids"
COMPLIANCE_URL = f"{SANDBOX_URL}/compliance"
NS = zs.NS


def result_body(status="PASS", *, warnings=(), errors=(), clearance=None, reporting=None):
    return {
        "validationResults": {
            "status": status,
            "infoMessages": [{"type": "INFO", "code": "XSD_ZATCA_VALID", "category": "XSD validation", "message": "ok", "status": "PASS"}],
            "warningMessages": list(warnings),
            "errorMessages": list(errors),
        },
        "reportingStatus": reporting,
        "clearanceStatus": clearance,
    }


def warning(code="BR-KSA-98", message="Something to look at"):
    return {"type": "WARNING", "code": code, "category": "KSA", "message": message, "status": "WARNING"}


def error(code="BR-KSA-17", message="Bad thing"):
    return {"type": "ERROR", "code": code, "category": "KSA", "message": message, "status": "ERROR"}


@pytest.fixture
def csid_unit(egs_unit):
    """Unit with a CSR and a compliance CSID (status compliance_csid)."""
    unit = onboarding.generate_csr(egs_unit)
    unit.compliance_csid_token = issue_token(unit.csr)
    unit.compliance_csid_secret = FAKE_SECRET
    unit.compliance_request_id = "1234567890123"
    unit.onboarding_status = EGSUnit.OnboardingStatus.COMPLIANCE_CSID
    unit.save()
    return unit


@pytest.fixture
def checked_unit(csid_unit):
    csid_unit.onboarding_status = EGSUnit.OnboardingStatus.COMPLIANCE_CHECKED
    csid_unit.save()
    return csid_unit


@pytest.fixture
def owner_client(org, make_user):
    return jwt_client(make_user(org))


class Recorder:
    """respx side effect for /compliance/invoices: remembers what was posted, answers per document."""

    def __init__(self, answers=None):
        self.posted = []
        self.answers = answers or {}

    def __call__(self, request):
        body = json.loads(request.content)
        xml = base64.b64decode(body["invoice"]).decode()
        root = zs.parse_xml(xml)
        label = self._label(root)
        self.posted.append({"body": body, "xml": xml, "root": root, "label": label, "auth": request.headers["Authorization"]})
        status_code, payload = self.answers.get(label, (200, result_body("PASS")))
        return httpx.Response(status_code, json=payload)

    @staticmethod
    def _label(root):
        code = root.find("cbc:InvoiceTypeCode", NS)
        kind = {"0100000": "standard", "0200000": "simplified"}[code.get("name")]
        doc = {"388": "invoice", "381": "credit_note", "383": "debit_note"}[code.text]
        return f"{kind}_{doc}"


# --- Client --------------------------------------------------------------------------------------


@respx.mock
def test_client_check_pass(onboarded_unit):
    route = respx.post(CHECK_URL).mock(return_value=httpx.Response(200, json=result_body("PASS", reporting="REPORTED")))
    result = ZatcaClient(onboarded_unit.organization).compliance_check_invoice("tok", "sec", invoice_hash="h", uuid="u", invoice_b64="eA==")
    assert result.passed and result.status == "PASS" and result.reporting_status == "REPORTED"
    request = route.calls[0].request
    assert request.headers["Authorization"] == ZatcaClient.basic_auth("tok", "sec")
    assert request.headers["Accept-Version"] == "V2"
    assert json.loads(request.content) == {"invoiceHash": "h", "uuid": "u", "invoice": "eA=="}


@respx.mock
def test_client_check_warning_is_passed(onboarded_unit):
    respx.post(CHECK_URL).mock(return_value=httpx.Response(202, json=result_body("WARNING", warnings=[warning()])))
    result = ZatcaClient(onboarded_unit.organization).compliance_check_invoice("t", "s", invoice_hash="h", uuid="u", invoice_b64="x")
    assert result.passed and result.status == "WARNING" and result.warnings[0]["code"] == "BR-KSA-98"


@respx.mock
def test_client_check_error_400_is_returned_not_raised(onboarded_unit):
    respx.post(CHECK_URL).mock(return_value=httpx.Response(400, json=result_body("ERROR", errors=[error()])))
    result = ZatcaClient(onboarded_unit.organization).compliance_check_invoice("t", "s", invoice_hash="h", uuid="u", invoice_b64="x")
    assert not result.passed and result.errors[0]["code"] == "BR-KSA-17" and result.http_status == 400


@respx.mock
def test_client_check_401_raises(onboarded_unit):
    respx.post(CHECK_URL).mock(return_value=httpx.Response(401, json={"code": "Unauthorized", "message": "bad credentials"}))
    with pytest.raises(ZatcaAPIError) as info:
        ZatcaClient(onboarded_unit.organization).compliance_check_invoice("t", "s", invoice_hash="h", uuid="u", invoice_b64="x")
    assert info.value.code == "zatca_unauthorized"


@respx.mock
def test_client_check_without_validation_results_is_invalid(onboarded_unit):
    respx.post(CHECK_URL).mock(return_value=httpx.Response(200, json={"hello": "world"}))
    with pytest.raises(ZatcaInvalidResponseError):
        ZatcaClient(onboarded_unit.organization).compliance_check_invoice("t", "s", invoice_hash="h", uuid="u", invoice_b64="x")


@respx.mock
def test_client_production_csid(csid_unit):
    route = respx.post(PRODUCTION_URL).mock(
        return_value=httpx.Response(200, json={**compliance_success_body(csid_unit.csr), "requestID": 99})
    )
    result = ZatcaClient(csid_unit.organization).request_production_csid("tok", "sec", compliance_request_id="1234567890123")
    assert result.request_id == "99" and result.secret == FAKE_SECRET
    request = route.calls[0].request
    assert json.loads(request.content) == {"compliance_request_id": "1234567890123"}
    assert request.headers["Authorization"] == ZatcaClient.basic_auth("tok", "sec")
    assert "secret" not in repr(result).lower() or FAKE_SECRET not in repr(result)


@respx.mock
def test_client_production_csid_incomplete_response(csid_unit):
    respx.post(PRODUCTION_URL).mock(return_value=httpx.Response(200, json={"requestID": 1}))
    with pytest.raises(ZatcaInvalidResponseError):
        ZatcaClient(csid_unit.organization).request_production_csid("t", "s", compliance_request_id="1")


# --- run_compliance_checks -----------------------------------------------------------------------


@respx.mock
def test_checks_send_all_six_documents_and_complete_the_step(csid_unit):
    recorder = Recorder()
    respx.post(CHECK_URL).mock(side_effect=recorder)
    outcome = onboarding.run_compliance_checks(csid_unit)

    assert [p["label"] for p in recorder.posted] == [
        "standard_invoice", "standard_credit_note", "standard_debit_note",
        "simplified_invoice", "simplified_credit_note", "simplified_debit_note",
    ]
    assert outcome["passed"] and len(outcome["results"]) == 6
    csid_unit.refresh_from_db()
    assert csid_unit.onboarding_status == "compliance_checked" and csid_unit.onboarding_error is None
    logs = OnboardingLog.objects.filter(egs_unit=csid_unit, step="compliance_check")
    assert logs.count() == 6 and all(log.success for log in logs)
    assert {log.request_summary["document"] for log in logs} == {r["document"] for r in outcome["results"]}


@respx.mock
def test_checks_follow_the_units_invoice_types(egs_unit):
    egs_unit.invoice_types = "simplified_only"
    egs_unit.save()
    unit = onboarding.generate_csr(egs_unit)
    unit.compliance_csid_token, unit.compliance_csid_secret = issue_token(unit.csr), FAKE_SECRET
    unit.onboarding_status = "compliance_csid"
    unit.save()
    recorder = Recorder()
    respx.post(CHECK_URL).mock(side_effect=recorder)
    onboarding.run_compliance_checks(unit)
    assert [p["label"] for p in recorder.posted] == ["simplified_invoice", "simplified_credit_note", "simplified_debit_note"]


@respx.mock
def test_samples_are_signed_with_the_compliance_certificate_and_verify(csid_unit):
    recorder = Recorder()
    respx.post(CHECK_URL).mock(side_effect=recorder)
    onboarding.run_compliance_checks(csid_unit)
    compliance_cert = zs.material_for(csid_unit, use="compliance").certificate_b64
    for posted in recorder.posted:
        assert compliance_cert in posted["xml"]
        checks = zs.verify_signed_xml(posted["xml"])
        assert all(v for k, v in checks.items() if k.endswith("_ok")), posted["label"]
        assert posted["body"]["invoiceHash"] == checks["invoice_hash"]
        assert posted["body"]["uuid"] == posted["root"].find("cbc:UUID", NS).text
        assert posted["auth"] == ZatcaClient.basic_auth(csid_unit.compliance_csid_token, csid_unit.compliance_csid_secret)
        qr = posted["root"].xpath("//cac:AdditionalDocumentReference[cbc:ID='QR']//cbc:EmbeddedDocumentBinaryObject", namespaces=NS)[0].text
        assert qr


@respx.mock
def test_samples_use_a_throwaway_chain_and_leave_the_real_one_alone(csid_unit):
    csid_unit.icv_counter = 41
    csid_unit.last_invoice_hash = "REALHASH="
    csid_unit.save()
    recorder = Recorder()
    respx.post(CHECK_URL).mock(side_effect=recorder)
    onboarding.run_compliance_checks(csid_unit)

    icvs, pihs, hashes_ = [], [], []
    for posted in recorder.posted:
        root = posted["root"]
        icvs.append(root.xpath("//cac:AdditionalDocumentReference[cbc:ID='ICV']/cbc:UUID", namespaces=NS)[0].text)
        pihs.append(root.xpath("//cac:AdditionalDocumentReference[cbc:ID='PIH']//cbc:EmbeddedDocumentBinaryObject", namespaces=NS)[0].text)
        hashes_.append(posted["body"]["invoiceHash"])
    assert icvs == ["1", "2", "3", "4", "5", "6"]
    assert pihs[0] == INITIAL_PIH and pihs[1:] == hashes_[:-1]
    assert "REALHASH=" not in pihs

    csid_unit.refresh_from_db()
    assert csid_unit.icv_counter == 41 and csid_unit.last_invoice_hash == "REALHASH="
    assert Invoice.objects.count() == 0


@respx.mock
def test_credit_and_debit_samples_reference_the_sample_invoice(csid_unit):
    recorder = Recorder()
    respx.post(CHECK_URL).mock(side_effect=recorder)
    onboarding.run_compliance_checks(csid_unit)
    by_label = {p["label"]: p["root"] for p in recorder.posted}
    invoice_id = by_label["standard_invoice"].find("cbc:ID", NS).text
    for label in ("standard_credit_note", "standard_debit_note"):
        assert by_label[label].xpath("cac:BillingReference//cbc:ID", namespaces=NS)[0].text == invoice_id
        assert by_label[label].xpath("cac:PaymentMeans/cbc:InstructionNote", namespaces=NS)[0].text
    assert by_label["standard_invoice"].xpath("cac:AccountingCustomerParty//cbc:RegistrationName", namespaces=NS)


@respx.mock
def test_warnings_are_accepted_and_stored(csid_unit):
    recorder = Recorder({"simplified_invoice": (202, result_body("WARNING", warnings=[warning()]))})
    respx.post(CHECK_URL).mock(side_effect=recorder)
    outcome = onboarding.run_compliance_checks(csid_unit)
    assert outcome["passed"]
    flagged = next(r for r in outcome["results"] if r["document"] == "simplified_invoice")
    assert flagged["status"] == "WARNING" and flagged["warnings"][0]["code"] == "BR-KSA-98"
    csid_unit.refresh_from_db()
    assert csid_unit.onboarding_status == "compliance_checked"
    log = OnboardingLog.objects.get(egs_unit=csid_unit, request_summary__document="simplified_invoice")
    assert log.success and log.response_status_code == 202
    assert log.response_body["validationResults"]["warningMessages"][0]["code"] == "BR-KSA-98"


@respx.mock
def test_a_rejection_fails_the_step_but_every_document_is_still_sent(csid_unit):
    recorder = Recorder({"standard_credit_note": (400, result_body("ERROR", errors=[error("BR-KSA-56", "Billing reference missing")]))})
    respx.post(CHECK_URL).mock(side_effect=recorder)
    with pytest.raises(onboarding.OnboardingError) as info:
        onboarding.run_compliance_checks(csid_unit)
    exc = info.value
    assert exc.code == "compliance_checks_failed" and exc.http_status == 400
    assert len(recorder.posted) == 6
    results = exc.payload["results"]
    failed = [r for r in results if not r["passed"]]
    assert [r["document"] for r in failed] == ["standard_credit_note"]
    assert failed[0]["errors"][0]["code"] == "BR-KSA-56"
    assert exc.payload["message_ar"]

    csid_unit.refresh_from_db()
    assert csid_unit.onboarding_status == "compliance_csid"  # not advanced
    assert csid_unit.onboarding_error["code"] == "compliance_checks_failed"
    logs = OnboardingLog.objects.filter(egs_unit=csid_unit, step="compliance_check")
    assert logs.count() == 6 and logs.filter(success=False).count() == 1


@respx.mock
def test_failed_checks_can_be_run_again(csid_unit):
    answers = {"standard_invoice": (400, result_body("ERROR", errors=[error()]))}
    respx.post(CHECK_URL).mock(side_effect=Recorder(answers))
    with pytest.raises(onboarding.OnboardingError):
        onboarding.run_compliance_checks(csid_unit)
    respx.reset()
    respx.post(CHECK_URL).mock(side_effect=Recorder())
    onboarding.run_compliance_checks(csid_unit)
    csid_unit.refresh_from_db()
    assert csid_unit.onboarding_status == "compliance_checked" and csid_unit.onboarding_error is None


@respx.mock
def test_zatca_outage_during_checks(csid_unit):
    respx.post(CHECK_URL).mock(return_value=httpx.Response(503, text="down"))
    with pytest.raises(onboarding.OnboardingError) as info:
        onboarding.run_compliance_checks(csid_unit)
    assert info.value.code == "zatca_unavailable" and info.value.http_status == 502
    csid_unit.refresh_from_db()
    assert csid_unit.onboarding_status == "compliance_csid"


@respx.mock
def test_rejected_credentials_during_checks(csid_unit):
    respx.post(CHECK_URL).mock(return_value=httpx.Response(401, json={"code": "Unauthorized", "message": "nope"}))
    with pytest.raises(onboarding.OnboardingError) as info:
        onboarding.run_compliance_checks(csid_unit)
    assert info.value.code == "zatca_unauthorized"


def test_checks_need_a_compliance_csid(egs_unit):
    with pytest.raises(onboarding.OnboardingError) as info:
        onboarding.run_compliance_checks(egs_unit)
    assert info.value.code == "compliance_csid_required" and info.value.http_status == 409


@respx.mock
def test_checks_can_be_repeated_after_success(checked_unit):
    respx.post(CHECK_URL).mock(side_effect=Recorder())
    onboarding.run_compliance_checks(checked_unit)
    checked_unit.refresh_from_db()
    assert checked_unit.onboarding_status == "compliance_checked"


# --- obtain_production_csid -----------------------------------------------------------------------


def _production_handler(unit):
    def handler(request):
        return httpx.Response(200, json={**compliance_success_body(unit.csr), "requestID": 777})

    return handler


@respx.mock
def test_production_csid_completes_onboarding(checked_unit):
    route = respx.post(PRODUCTION_URL).mock(side_effect=_production_handler(checked_unit))
    unit = onboarding.obtain_production_csid(checked_unit)
    assert unit.onboarding_status == "production_csid"
    assert unit.production_csid_token and unit.production_csid_secret == FAKE_SECRET
    assert unit.onboarded_at is not None
    assert unit.certificate == zs.material_for(unit, use="production").certificate.public_bytes(
        __import__("cryptography.hazmat.primitives.serialization", fromlist=["Encoding"]).Encoding.PEM
    ).decode()
    request = route.calls[0].request
    assert json.loads(request.content) == {"compliance_request_id": "1234567890123"}
    assert request.headers["Authorization"] == ZatcaClient.basic_auth(unit.compliance_csid_token, unit.compliance_csid_secret)
    log = OnboardingLog.objects.get(egs_unit=unit, step="production_csid")
    assert log.success and log.response_status_code == 200
    dumped = json.dumps([log.response_body, log.request_summary])
    assert FAKE_SECRET not in dumped and unit.production_csid_token not in dumped and unit.compliance_csid_secret not in dumped
    assert log.response_body["secret"] == "[REDACTED]" and log.response_body["binarySecurityToken"] == "[REDACTED]"


@respx.mock
def test_production_csid_is_stored_encrypted(checked_unit):
    from django.db import connection

    respx.post(PRODUCTION_URL).mock(side_effect=_production_handler(checked_unit))
    unit = onboarding.obtain_production_csid(checked_unit)
    with connection.cursor() as cursor:
        cursor.execute("SELECT production_csid_token, production_csid_secret FROM einvoicing_egsunit WHERE id = %s", [unit.pk])
        raw_token, raw_secret = cursor.fetchone()
    assert unit.production_csid_token not in raw_token and FAKE_SECRET not in raw_secret


@respx.mock
def test_real_invoices_use_the_production_certificate_after_onboarding(checked_unit, make_invoice, simplified_payload):
    from einvoicing.services import signing as signing_service

    respx.post(PRODUCTION_URL).mock(side_effect=_production_handler(checked_unit))
    unit = onboarding.obtain_production_csid(checked_unit)
    invoice = signing_service.sign_and_store(make_invoice(simplified_payload))
    assert zs.material_for(unit, use="production").certificate_b64 in invoice.xml_signed


@respx.mock
def test_production_csid_rejection_is_recorded(checked_unit):
    respx.post(PRODUCTION_URL).mock(
        return_value=httpx.Response(400, json={"errorCategory": "Invalid-Request", "errorMessage": "compliance checks not finished"})
    )
    with pytest.raises(onboarding.OnboardingError) as info:
        onboarding.obtain_production_csid(checked_unit)
    assert info.value.code == "zatca_rejected" and info.value.zatca["message"] == "compliance checks not finished"
    checked_unit.refresh_from_db()
    assert checked_unit.onboarding_status == "compliance_checked" and not checked_unit.production_csid_token
    assert checked_unit.onboarded_at is None and checked_unit.onboarding_error
    assert OnboardingLog.objects.filter(egs_unit=checked_unit, step="production_csid", success=False).count() == 1


@respx.mock
def test_production_csid_garbage_certificate(checked_unit):
    respx.post(PRODUCTION_URL).mock(
        return_value=httpx.Response(200, json={"requestID": 1, "binarySecurityToken": "not-base64!!", "secret": "s"})
    )
    with pytest.raises(onboarding.OnboardingError) as info:
        onboarding.obtain_production_csid(checked_unit)
    assert info.value.code == "zatca_invalid_response"


@pytest.mark.parametrize("fixture", ["csid_unit", "egs_unit"])
def test_production_csid_requires_passed_checks(request, fixture):
    unit = request.getfixturevalue(fixture)
    with pytest.raises(onboarding.OnboardingError) as info:
        onboarding.obtain_production_csid(unit)
    assert info.value.code == "compliance_checks_required" and info.value.http_status == 409


# --- API -------------------------------------------------------------------------------------------


@respx.mock
def test_api_full_flow(owner_client, csid_unit):
    respx.post(CHECK_URL).mock(side_effect=Recorder({"simplified_invoice": (202, result_body("WARNING", warnings=[warning()]))}))
    respx.post(PRODUCTION_URL).mock(side_effect=_production_handler(csid_unit))

    checks = owner_client.post(f"/api/v1/egs-units/{csid_unit.pk}/compliance-checks/")
    assert checks.status_code == 200
    body = checks.json()
    assert body["status"] == "compliance_checked" and body["passed"] is True and len(body["results"]) == 6
    assert any(r["warnings"] for r in body["results"])

    production = owner_client.post(f"/api/v1/egs-units/{csid_unit.pk}/production-csid/")
    assert production.status_code == 200
    data = production.json()
    assert data["status"] == "production_csid" and data["onboarded_at"] and data["certificate"]["type"] == "production"
    dumped = json.dumps([body, data])
    assert FAKE_SECRET not in dumped

    status_ = owner_client.get(f"/api/v1/egs-units/{csid_unit.pk}/onboarding/").json()
    assert status_["status"] == "production_csid" and status_["has_production_csid"]
    assert {log["step"] for log in status_["logs"]} >= {"compliance_check", "production_csid"}


@respx.mock
def test_api_failed_checks_return_400_with_results(owner_client, csid_unit):
    respx.post(CHECK_URL).mock(side_effect=Recorder({"simplified_debit_note": (400, result_body("ERROR", errors=[error("BR-KSA-18", "msg")]))}))
    response = owner_client.post(f"/api/v1/egs-units/{csid_unit.pk}/compliance-checks/")
    assert response.status_code == 400
    body = response.json()
    assert body["code"] == "compliance_checks_failed" and body["message_ar"]
    assert [r["document"] for r in body["results"] if not r["passed"]] == ["simplified_debit_note"]


def test_api_order_is_enforced(owner_client, egs_unit, csid_unit):
    assert owner_client.post(f"/api/v1/egs-units/{csid_unit.pk}/production-csid/").status_code == 409
    egs_unit.refresh_from_db()


def test_api_checks_without_csid_is_409(owner_client, egs_unit):
    response = owner_client.post(f"/api/v1/egs-units/{egs_unit.pk}/compliance-checks/")
    assert response.status_code == 409 and response.json()["code"] == "compliance_csid_required"


@pytest.mark.parametrize("path", ["compliance-checks", "production-csid"])
def test_api_permissions(org, egs_unit, make_user, other_egs_unit, path):
    from tenants.models import Membership

    url = f"/api/v1/egs-units/{egs_unit.pk}/{path}/"
    assert jwt_client(make_user(org, role=Membership.Role.VIEWER)).post(url).status_code == 403
    assert api_key_client(org).post(url).status_code == 403
    assert jwt_client(make_user(org, role=Membership.Role.ADMIN)).post(url).status_code == 409  # allowed, wrong state
    foreign = f"/api/v1/egs-units/{other_egs_unit.pk}/{path}/"
    assert jwt_client(make_user(org)).post(foreign).status_code == 404
    assert APIClientAnonymous().post(url).status_code == 401


def APIClientAnonymous():
    from rest_framework.test import APIClient

    return APIClient()


# --- Management command ------------------------------------------------------------------------------


@respx.mock
def test_command_full_runs_every_step(egs_unit, capsys):
    def compliance(request):
        csr_pem = base64.b64decode(json.loads(request.content)["csr"]).decode()
        return httpx.Response(200, json=compliance_success_body(csr_pem))

    respx.post(COMPLIANCE_URL).mock(side_effect=compliance)
    respx.post(CHECK_URL).mock(side_effect=Recorder())
    respx.post(PRODUCTION_URL).mock(side_effect=lambda request: httpx.Response(200, json=compliance_success_body(EGSUnit.objects.get(pk=egs_unit.pk).csr)))

    call_command("zatca_onboard", str(egs_unit.pk), "--full")
    out = capsys.readouterr().out
    assert "Compliance checks passed (6 documents)" in out and "Onboarding complete" in out
    unit = EGSUnit.objects.get(pk=egs_unit.pk)
    assert unit.onboarding_status == "production_csid" and unit.onboarded_at
    assert FAKE_SECRET not in out


@respx.mock
def test_command_without_full_stops_after_compliance_csid(egs_unit, capsys):
    respx.post(COMPLIANCE_URL).mock(
        side_effect=lambda request: httpx.Response(200, json=compliance_success_body(base64.b64decode(json.loads(request.content)["csr"]).decode()))
    )
    call_command("zatca_onboard", str(egs_unit.pk))
    assert EGSUnit.objects.get(pk=egs_unit.pk).onboarding_status == "compliance_csid"
    assert "Compliance checks" not in capsys.readouterr().out


def test_validate_command_reports_missing_sdk(onboarded_unit, make_invoice, simplified_payload, settings, tmp_path, capsys):
    from django.core.management.base import CommandError

    from einvoicing.services import signing as signing_service

    settings.ZATCA_SDK_PATH = str(tmp_path / "nope")
    invoice = signing_service.sign_and_store(make_invoice(simplified_payload))
    with pytest.raises(CommandError, match="SDK was not found|not on the PATH"):
        call_command("zatca_validate", str(invoice.uuid))
    assert "signature_ok: True" in capsys.readouterr().out


def test_validate_command_unknown_invoice():
    from django.core.management.base import CommandError

    with pytest.raises(CommandError, match="not found"):
        call_command("zatca_validate", "00000000-0000-0000-0000-000000000000")
