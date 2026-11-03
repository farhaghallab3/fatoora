"""Phase 4: clearance / reporting, safe retries, the queue and the beat jobs (all ZATCA calls mocked with respx)."""
import base64
import json
import logging
import threading
import time
from datetime import timedelta

import httpx
import pytest
import respx
from django.core.cache import cache
from django.db import connection
from django.utils import timezone

from einvoicing import tasks
from einvoicing.models import EGSUnit, Invoice, Submission, WebhookDelivery, WebhookEndpoint
from einvoicing.services import maintenance, onboarding
from einvoicing.services import signing as signing_service
from einvoicing.services import submission
from einvoicing.zatca import signing as zs
from einvoicing.zatca.client import ZatcaClient
from einvoicing.zatca.exceptions import ZatcaUnavailableError

from .zatca_helpers import FAKE_SECRET, SANDBOX_URL

pytestmark = pytest.mark.django_db

REPORT_URL = f"{SANDBOX_URL}/invoices/reporting/single"
CLEAR_URL = f"{SANDBOX_URL}/invoices/clearance/single"


def vr(status="PASS", *, warnings=(), errors=(), **extra):
    return {
        "validationResults": {
            "status": status,
            "infoMessages": [{"type": "INFO", "code": "XSD_ZATCA_VALID", "category": "XSD validation", "message": "ok", "status": "PASS"}],
            "warningMessages": list(warnings),
            "errorMessages": list(errors),
        },
        **extra,
    }


def warning(code="BR-KSA-98", message="Look at this"):
    return {"type": "WARNING", "code": code, "category": "KSA", "message": message, "status": "WARNING"}


def error(code="BR-KSA-17", message="Bad thing"):
    return {"type": "ERROR", "code": code, "category": "KSA", "message": message, "status": "ERROR"}


REPORTED = vr("PASS", reportingStatus="REPORTED", clearanceStatus=None)


def cleared_body(invoice, qr="ZATCA-OWN-QR==", **kwargs):
    stamped = zs.embed_qr(invoice.xml_signed, qr)
    return vr("PASS", clearanceStatus="CLEARED", reportingStatus=None, clearedInvoice=base64.b64encode(stamped.encode()).decode(), **kwargs)


@pytest.fixture
def clock(monkeypatch):
    class Clock:
        now = timezone.now()

        def advance(self, seconds):
            self.now += timedelta(seconds=seconds)

    clock = Clock()
    monkeypatch.setattr(submission, "_now", lambda: clock.now)
    return clock


@pytest.fixture
def queued(monkeypatch):
    """Capture (invoice_id, countdown) of every queued submit task instead of touching the broker."""
    calls = []
    monkeypatch.setattr(submission, "schedule_submission", lambda invoice_id, countdown=0: calls.append((invoice_id, countdown)))
    monkeypatch.setattr(submission, "enqueue_submission", lambda invoice_id, countdown=0: calls.append((invoice_id, countdown)))
    return calls


@pytest.fixture(autouse=True)
def _fresh_cache():
    cache.clear()


@pytest.fixture
def frozen_minute(monkeypatch):
    """Rate-limit windows are wall-clock minutes: pin 30 s into one so tests cannot straddle a boundary."""
    import types

    monkeypatch.setattr(submission, "time", types.SimpleNamespace(time=lambda: 1_700_000_070.0, monotonic=time.monotonic))


@pytest.fixture
def make_requested(onboarded_unit, make_invoice, simplified_payload, standard_payload, queued):
    def _make(kind="simplified", **overrides):
        payload = simplified_payload if kind == "simplified" else standard_payload
        invoice = signing_service.sign_and_store(make_invoice(payload, **overrides), submit=True)
        queued.clear()
        return invoice

    return _make


def sent(route, index=0):
    request = route.calls[index].request
    return request, json.loads(request.content)


def fresh(invoice):
    return Invoice.objects.get(pk=invoice.pk)


# --- Client: every status ZATCA can answer --------------------------------------------------------


@respx.mock
def test_client_report_request_shape(onboarded_unit):
    route = respx.post(REPORT_URL).mock(return_value=httpx.Response(200, json=REPORTED))
    result = ZatcaClient(onboarded_unit.organization).report_invoice("tok", "sec", invoice_hash="H=", uuid="U", invoice_b64="eA==")
    request, body = sent(route)
    assert result.outcome == "accepted" and result.success and result.reporting_status == "REPORTED"
    assert request.headers["Clearance-Status"] == "0"
    assert request.headers["Authorization"] == ZatcaClient.basic_auth("tok", "sec")
    assert request.headers["Accept-Version"] == "V2"
    assert body == {"invoiceHash": "H=", "uuid": "U", "invoice": "eA=="}


@respx.mock
def test_client_clear_request_shape(onboarded_unit):
    route = respx.post(CLEAR_URL).mock(return_value=httpx.Response(200, json=vr("PASS", clearanceStatus="CLEARED", clearedInvoice="Y2xlYXJlZA==")))
    result = ZatcaClient(onboarded_unit.organization).clear_invoice("tok", "sec", invoice_hash="H=", uuid="U", invoice_b64="eA==")
    assert route.calls[0].request.headers["Clearance-Status"] == "1"
    assert result.outcome == "accepted" and result.cleared_invoice_b64 == "Y2xlYXJlZA==" and result.clearance_status == "CLEARED"


@pytest.mark.parametrize(
    "http_status, body, outcome",
    [
        (200, REPORTED, "accepted"),
        (202, vr("WARNING", warnings=[warning()], reportingStatus="REPORTED"), "accepted"),
        (400, vr("ERROR", errors=[error()]), "rejected"),
        (401, {"code": "Unauthorized", "message": "bad credentials"}, "unauthorized"),
        (403, {"message": "Forbidden"}, "unauthorized"),
        (409, {"type": "error", "code": "Duplicate-Invoice", "message": "already reported"}, "duplicate"),
        (400, {"errors": [{"code": "x", "message": "Invoice already reported"}]}, "duplicate"),
        (303, None, "clearance_disabled"),
        (429, {"message": "slow down"}, "rate_limited"),
        (500, {"message": "boom"}, "server_error"),
        (503, "<html>unavailable</html>", "server_error"),
        (404, {"message": "no such thing"}, "unexpected"),
        (200, vr("ERROR", errors=[error()]), "rejected"),
    ],
)
@respx.mock
def test_client_classifies_every_status_and_never_retries(onboarded_unit, http_status, body, outcome):
    content = body if isinstance(body, str) else None
    route = respx.post(REPORT_URL).mock(
        return_value=httpx.Response(http_status, json=body if content is None and body is not None else None, text=content, headers={"Retry-After": "90"} if http_status == 429 else {})
    )
    result = ZatcaClient(onboarded_unit.organization).report_invoice("t", "s", invoice_hash="h", uuid="u", invoice_b64="x")
    assert result.outcome == outcome
    assert route.call_count == 1  # a single attempt: retry timing belongs to the queue
    if http_status == 429:
        assert result.retry_after == 90


@respx.mock
def test_client_collects_warnings_and_errors(onboarded_unit):
    respx.post(REPORT_URL).mock(return_value=httpx.Response(202, json=vr("WARNING", warnings=[warning("W1")], reportingStatus="REPORTED")))
    result = ZatcaClient(onboarded_unit.organization).report_invoice("t", "s", invoice_hash="h", uuid="u", invoice_b64="x")
    assert result.status == "WARNING" and result.warnings[0]["code"] == "W1" and result.errors == []


@respx.mock
def test_client_timeout_raises_unavailable_without_retrying(onboarded_unit):
    route = respx.post(REPORT_URL).mock(side_effect=httpx.ReadTimeout("slow"))
    with pytest.raises(ZatcaUnavailableError) as info:
        ZatcaClient(onboarded_unit.organization).report_invoice("t", "s", invoice_hash="h", uuid="u", invoice_b64="x")
    assert route.call_count == 1 and info.value.call is not None


@respx.mock
def test_client_redacts_credentials_in_the_call_log(onboarded_unit):
    respx.post(REPORT_URL).mock(return_value=httpx.Response(200, json=REPORTED))
    result = ZatcaClient(onboarded_unit.organization).report_invoice("tok-secret", FAKE_SECRET, invoice_hash="h", uuid="u", invoice_b64="x" * 500)
    dumped = json.dumps(result.call.request_summary)
    assert "tok-secret" not in dumped and FAKE_SECRET not in dumped and "Basic" not in dumped
    assert result.call.request_summary["body"]["invoice"] == "<500 chars>"


# --- Service: happy paths -------------------------------------------------------------------------


@respx.mock
def test_simplified_invoice_is_reported(make_requested):
    invoice = make_requested("simplified")
    route = respx.post(REPORT_URL).mock(return_value=httpx.Response(200, json=REPORTED))
    result = submission.submit_invoice(invoice.pk)
    assert result == {"result": "reported", "duplicate": False}
    invoice = fresh(invoice)
    assert invoice.status == "reported" and invoice.zatca_status == "PASS" and invoice.submitted_at
    assert invoice.attempt_count == 1 and invoice.lease_until is None and invoice.last_error is None
    assert invoice.submission_endpoint == "reporting"
    row = invoice.submissions.get()
    assert (row.attempt_number, row.endpoint, row.outcome, row.response_status_code) == (1, "reporting", "accepted", 200)
    request, body = sent(route)
    assert body == {"invoiceHash": invoice.invoice_hash, "uuid": str(invoice.uuid), "invoice": base64.b64encode(invoice.xml_signed.encode()).decode()}
    assert request.headers["Authorization"] == ZatcaClient.basic_auth(invoice.egs_unit.production_csid_token, invoice.egs_unit.production_csid_secret)


@respx.mock
def test_standard_invoice_is_cleared_and_cleared_xml_and_qr_are_stored(make_requested):
    invoice = make_requested("standard")
    signed_before = (invoice.xml_signed, invoice.invoice_hash, invoice.qr_code)
    respx.post(CLEAR_URL).mock(side_effect=lambda request: httpx.Response(200, json=cleared_body(invoice)))
    assert submission.submit_invoice(invoice.pk)["result"] == "cleared"
    invoice = fresh(invoice)
    assert invoice.status == "cleared" and invoice.submission_endpoint == "clearance"
    assert "ZATCA-OWN-QR==" in invoice.cleared_xml and invoice.cleared_qr_code == "ZATCA-OWN-QR=="
    assert invoice.cleared_qr_code != invoice.qr_code
    assert (invoice.xml_signed, invoice.invoice_hash, invoice.qr_code) == signed_before  # our own artifacts untouched
    row = invoice.submissions.get()
    assert row.endpoint == "clearance" and "clearedInvoice" in row.response_body
    assert row.response_body["clearedInvoice"].startswith("<")  # the XML is stored on the invoice, not duplicated in the log


@respx.mock
def test_warnings_are_accepted_and_stored(make_requested):
    invoice = make_requested("simplified")
    respx.post(REPORT_URL).mock(return_value=httpx.Response(202, json=vr("WARNING", warnings=[warning("BR-KSA-98")], reportingStatus="REPORTED")))
    assert submission.submit_invoice(invoice.pk)["result"] == "reported"
    invoice = fresh(invoice)
    assert invoice.zatca_status == "WARNING" and invoice.zatca_warnings[0]["code"] == "BR-KSA-98" and invoice.zatca_errors == []
    assert invoice.submissions.get().response_status_code == 202


def test_nothing_happens_for_invoices_nobody_asked_to_submit(onboarded_unit, make_invoice, simplified_payload):
    invoice = signing_service.sign_and_store(make_invoice(simplified_payload), submit=False)  # the client opted out
    assert fresh(invoice).submit_disabled is True
    with respx.mock:
        route = respx.post(REPORT_URL).mock(return_value=httpx.Response(200, json=REPORTED))
        assert submission.submit_invoice(invoice.pk) == {"result": "submit_disabled"}
        assert route.call_count == 0


def test_submit_unknown_or_unsigned_invoice(onboarded_unit, make_invoice, simplified_payload):
    assert submission.submit_invoice(999999) == {"result": "not_found"}
    assert submission.submit_invoice(make_invoice(simplified_payload).pk)["result"] == "not_submittable"


# --- Rejections are final -------------------------------------------------------------------------


@respx.mock
def test_400_is_rejected_never_retried(make_requested, queued):
    invoice = make_requested("simplified")
    route = respx.post(REPORT_URL).mock(return_value=httpx.Response(400, json=vr("ERROR", errors=[error("BR-KSA-17", "Bad")])))
    assert submission.submit_invoice(invoice.pk) == {"result": "rejected"}
    invoice = fresh(invoice)
    assert invoice.status == "rejected" and invoice.zatca_status == "ERROR"
    assert invoice.zatca_errors[0]["code"] == "BR-KSA-17" and invoice.next_retry_at is None
    assert invoice.submissions.get().outcome == "rejected"
    assert queued == []  # nothing scheduled
    assert submission.submit_invoice(invoice.pk)["result"] == "not_submittable"  # and a later pass does nothing
    assert route.call_count == 1


@respx.mock
def test_rejected_invoice_cannot_be_retried_or_resubmitted(make_requested):
    invoice = make_requested("simplified")
    respx.post(REPORT_URL).mock(return_value=httpx.Response(400, json=vr("ERROR", errors=[error()])))
    submission.submit_invoice(invoice.pk)
    with pytest.raises(submission.SubmissionError) as info:
        submission.retry_invoice(fresh(invoice))
    assert info.value.code == "invoice_not_retryable"


# --- Unknown outcomes and retries ------------------------------------------------------------------


@respx.mock
def test_5xx_is_retried_with_the_backoff_schedule_then_gives_up(make_requested, queued, clock, settings):
    settings.ZATCA_SUBMIT_MAX_ATTEMPTS = 7
    invoice = make_requested("simplified")
    route = respx.post(REPORT_URL).mock(return_value=httpx.Response(503, text="down"))
    delays = []
    for attempt in range(1, 7):
        result = submission.submit_invoice(invoice.pk)
        assert result["result"] == "retry" and result["attempts"] == attempt
        row = fresh(invoice)
        assert row.status == "submitting" and row.last_error["code"] == "zatca_unavailable"
        delays.append(queued[-1][1])
        assert row.next_retry_at == clock.now + timedelta(seconds=delays[-1])
        # not due yet: nothing is sent
        assert submission.submit_invoice(invoice.pk)["result"] == "not_due"
        clock.advance(delays[-1] + 1)
    assert delays == [60, 300, 900, 3600, 10800, 21600]  # 1m, 5m, 15m, 1h, 3h, 6h
    final = submission.submit_invoice(invoice.pk)  # 7th and last attempt
    assert final == {"result": "error", "reason": "retries_exhausted", "attempts": 7}
    invoice = fresh(invoice)
    assert invoice.status == "error" and invoice.next_retry_at is None
    assert invoice.last_error["code"] == "submission_retries_exhausted" and invoice.last_error["message_ar"]
    assert route.call_count == 7
    assert invoice.submissions.count() == 7 and set(invoice.submissions.values_list("outcome", flat=True)) == {"retry"}
    assert len(queued) == 6  # no task after the last attempt
    assert submission.submit_invoice(invoice.pk)["result"] == "not_submittable"  # errors wait for /retry/


def test_backoff_schedule_repeats_the_last_value_and_applies_jitter(settings):
    settings.ZATCA_SUBMIT_JITTER = 0.0
    assert [submission.retry_delay(n) for n in (1, 2, 3, 4, 5, 6, 7, 20)] == [60, 300, 900, 3600, 10800, 21600, 21600, 21600]
    settings.ZATCA_SUBMIT_JITTER = 0.2
    samples = [submission.retry_delay(3) for _ in range(200)]
    assert all(720 <= value <= 1080 for value in samples) and len(set(samples)) > 50


@respx.mock
def test_max_attempts_is_configurable(make_requested, clock, settings):
    settings.ZATCA_SUBMIT_MAX_ATTEMPTS = 2
    invoice = make_requested("simplified")
    respx.post(REPORT_URL).mock(return_value=httpx.Response(500))
    assert submission.submit_invoice(invoice.pk)["result"] == "retry"
    clock.advance(61)
    assert submission.submit_invoice(invoice.pk)["result"] == "error"
    assert fresh(invoice).status == "error"


@respx.mock
def test_timeout_then_duplicate_is_success_and_nothing_is_re_signed(make_requested, clock, monkeypatch):
    invoice = make_requested("simplified")
    original = (invoice.xml_signed, invoice.xml_unsigned, invoice.invoice_hash, invoice.qr_code, invoice.icv, invoice.pih)
    unit_chain = EGSUnit.objects.values_list("icv_counter", "last_invoice_hash").get(pk=invoice.egs_unit_id)

    def forbidden(*args, **kwargs):
        raise AssertionError("an invoice must never be built or signed again on retry")

    monkeypatch.setattr(zs, "sign_invoice", forbidden)
    monkeypatch.setattr("einvoicing.services.signing.build_invoice_xml", forbidden)

    route = respx.post(REPORT_URL).mock(
        side_effect=[httpx.ReadTimeout("the response never came"), httpx.Response(409, json={"type": "error", "code": "Duplicate-Invoice", "message": "Invoice already reported"})]
    )
    first = submission.submit_invoice(invoice.pk)
    assert first["result"] == "retry"
    assert fresh(invoice).status == "submitting"  # outcome unknown: kept in `submitting`
    clock.advance(61)
    second = submission.submit_invoice(invoice.pk)
    assert second == {"result": "reported", "duplicate": True}

    invoice = fresh(invoice)
    assert invoice.status == "reported" and invoice.accepted_as_duplicate is True and invoice.submitted_at
    assert (invoice.xml_signed, invoice.xml_unsigned, invoice.invoice_hash, invoice.qr_code, invoice.icv, invoice.pih) == original
    assert EGSUnit.objects.values_list("icv_counter", "last_invoice_hash").get(pk=invoice.egs_unit_id) == unit_chain
    # Both requests carried exactly the same bytes.
    assert route.calls[0].request.content == route.calls[1].request.content
    outcomes = list(invoice.submissions.values_list("attempt_number", "outcome", "response_status_code"))
    assert outcomes == [(1, "retry", None), (2, "duplicate", 409)]
    assert invoice.submissions.first().error_message.startswith("ZatcaUnavailableError")


@respx.mock
def test_timeout_then_success_is_not_a_duplicate(make_requested, clock):
    invoice = make_requested("simplified")
    respx.post(REPORT_URL).mock(side_effect=[httpx.ConnectError("reset"), httpx.Response(200, json=REPORTED)])
    submission.submit_invoice(invoice.pk)
    clock.advance(61)
    assert submission.submit_invoice(invoice.pk)["result"] == "reported"
    assert fresh(invoice).accepted_as_duplicate is False


@respx.mock
def test_clearance_duplicate_keeps_cleared_xml_stored_by_the_first_answer(make_requested, clock):
    invoice = make_requested("standard")
    respx.post(CLEAR_URL).mock(side_effect=lambda request: httpx.Response(200, json=cleared_body(invoice)))
    submission.submit_invoice(invoice.pk)
    # Force a second pass (e.g. a stale worker): ZATCA says duplicate without sending the XML again.
    Invoice.objects.filter(pk=invoice.pk).update(status="submitting")
    respx.post(CLEAR_URL).mock(return_value=httpx.Response(409, json={"code": "Duplicate-Invoice", "message": "already cleared"}))
    assert submission.submit_invoice(invoice.pk)["result"] == "cleared"
    invoice = fresh(invoice)
    assert invoice.cleared_qr_code == "ZATCA-OWN-QR==" and "ZATCA-OWN-QR==" in invoice.cleared_xml
    assert invoice.accepted_as_duplicate is True


@respx.mock
def test_clearance_duplicate_without_cleared_xml_is_cleared_with_a_warning(make_requested, caplog):
    invoice = make_requested("standard")
    respx.post(CLEAR_URL).mock(return_value=httpx.Response(409, json={"code": "Duplicate-Invoice", "message": "already cleared"}))
    with caplog.at_level(logging.WARNING):
        assert submission.submit_invoice(invoice.pk)["result"] == "cleared"
    invoice = fresh(invoice)
    assert invoice.cleared_xml == "" and invoice.accepted_as_duplicate is True
    assert "did not return the cleared XML" in caplog.text


@respx.mock
def test_a_repeated_clearance_never_replaces_the_stored_cleared_xml(make_requested):
    """ZATCA re-stamps on every call; the first copy may already be with the buyer, so it stays."""
    invoice = make_requested("standard")
    respx.post(CLEAR_URL).mock(side_effect=lambda request: httpx.Response(200, json=cleared_body(invoice, qr="FIRST-QR==")))
    submission.submit_invoice(invoice.pk)
    first = fresh(invoice)
    Invoice.objects.filter(pk=invoice.pk).update(status="submitting")
    respx.post(CLEAR_URL).mock(side_effect=lambda request: httpx.Response(200, json=cleared_body(invoice, qr="SECOND-QR==")))
    assert submission.submit_invoice(invoice.pk)["result"] == "cleared"
    again = fresh(invoice)
    assert again.cleared_xml == first.cleared_xml and again.cleared_qr_code == "FIRST-QR=="


@respx.mock
def test_a_repeated_clearance_recovers_a_cleared_xml_whose_first_answer_was_lost(make_requested, clock):
    invoice = make_requested("standard")
    respx.post(CLEAR_URL).mock(side_effect=[httpx.ReadTimeout("response lost"), httpx.Response(200, json=cleared_body(invoice, qr="RECOVERED-QR=="))])
    submission.submit_invoice(invoice.pk)
    clock.advance(61)
    assert submission.submit_invoice(invoice.pk)["result"] == "cleared"
    assert fresh(invoice).cleared_qr_code == "RECOVERED-QR=="


# --- 303: clearance switched off ------------------------------------------------------------------


@respx.mock
def test_303_reports_the_same_payload_instead(make_requested):
    invoice = make_requested("standard")
    clear = respx.post(CLEAR_URL).mock(return_value=httpx.Response(303, json={"message": "clearance is disabled, use reporting"}))
    report = respx.post(REPORT_URL).mock(return_value=httpx.Response(200, json=REPORTED))
    assert submission.submit_invoice(invoice.pk)["result"] == "reported"
    invoice = fresh(invoice)
    assert invoice.status == "reported" and invoice.submission_endpoint == "reporting"
    assert clear.call_count == 1 and report.call_count == 1
    assert report.calls[0].request.headers["Clearance-Status"] == "0"
    assert report.calls[0].request.content == clear.calls[0].request.content  # same signed payload
    assert list(invoice.submissions.values_list("attempt_number", "endpoint", "outcome")) == [(1, "clearance", "clearance_disabled"), (2, "reporting", "accepted")]
    assert invoice.cleared_xml == ""
    assert invoice.attempt_count == 1  # the switch is part of one attempt


@respx.mock
def test_after_303_later_retries_go_straight_to_reporting(make_requested, clock):
    invoice = make_requested("standard")
    clear = respx.post(CLEAR_URL).mock(return_value=httpx.Response(303))
    report = respx.post(REPORT_URL).mock(side_effect=[httpx.ReadTimeout("x"), httpx.Response(200, json=REPORTED)])
    assert submission.submit_invoice(invoice.pk)["result"] == "retry"
    clock.advance(61)
    assert submission.submit_invoice(invoice.pk)["result"] == "reported"
    assert clear.call_count == 1 and report.call_count == 2


# --- 401: credentials ----------------------------------------------------------------------------


@respx.mock
def test_401_pauses_the_unit_and_burns_no_retry(make_requested, queued):
    invoice = make_requested("simplified")
    route = respx.post(REPORT_URL).mock(return_value=httpx.Response(401, json={"code": "Unauthorized", "message": "bad credentials"}))
    assert submission.submit_invoice(invoice.pk) == {"result": "unit_paused"}
    unit = EGSUnit.objects.get(pk=invoice.egs_unit_id)
    assert unit.credentials_need_attention and unit.queue_paused and "401" in unit.queue_pause_reason
    invoice = fresh(invoice)
    assert invoice.status == "signed" and invoice.attempt_count == 0 and invoice.lease_until is None
    assert invoice.last_error["code"] == "zatca_unauthorized"
    assert invoice.submissions.get().outcome == "unauthorized"
    assert queued == []
    # The whole unit waits: no further calls, for this or any other invoice, until it is resumed.
    assert submission.submit_invoice(invoice.pk) == {"result": "unit_paused"}
    assert route.call_count == 1


@respx.mock
def test_401_after_an_unknown_outcome_keeps_submitting(make_requested, clock):
    invoice = make_requested("simplified")
    respx.post(REPORT_URL).mock(side_effect=[httpx.ReadTimeout("x"), httpx.Response(401, json={"message": "no"})])
    submission.submit_invoice(invoice.pk)
    clock.advance(61)
    submission.submit_invoice(invoice.pk)
    invoice = fresh(invoice)
    assert invoice.status == "submitting" and invoice.attempt_count == 1  # the timed-out attempt still counts; the 401 does not


@respx.mock
def test_resuming_the_queue_requeues_waiting_invoices(make_requested, queued):
    invoice = make_requested("simplified")
    respx.post(REPORT_URL).mock(return_value=httpx.Response(401, json={"message": "no"}))
    submission.submit_invoice(invoice.pk)
    unit = submission.resume_unit_queue(EGSUnit.objects.get(pk=invoice.egs_unit_id))
    assert not unit.queue_paused and not unit.credentials_need_attention and unit.queue_pause_reason == ""
    assert queued == [(invoice.pk, 0)]
    respx.reset()
    respx.post(REPORT_URL).mock(return_value=httpx.Response(200, json=REPORTED))
    assert submission.submit_invoice(invoice.pk)["result"] == "reported"


@respx.mock
def test_new_production_csid_resumes_a_paused_queue(csid_unit_for_resume):
    unit = csid_unit_for_resume
    unit.credentials_need_attention, unit.queue_paused_at, unit.queue_pause_reason = True, timezone.now(), "401"
    unit.save()
    from .zatca_helpers import compliance_success_body

    respx.post(f"{SANDBOX_URL}/production/csids").mock(return_value=httpx.Response(200, json=compliance_success_body(unit.csr)))
    unit = onboarding.obtain_production_csid(unit)
    assert not unit.credentials_need_attention and unit.queue_paused_at is None


@pytest.fixture
def csid_unit_for_resume(egs_unit):
    from .zatca_helpers import issue_token

    unit = onboarding.generate_csr(egs_unit)
    unit.compliance_csid_token, unit.compliance_csid_secret = issue_token(unit.csr), FAKE_SECRET
    unit.compliance_request_id = "1234567890123"
    unit.onboarding_status = "compliance_checked"
    unit.save()
    return unit


@respx.mock
def test_unit_without_production_credentials_is_paused(make_requested):
    invoice = make_requested("simplified")
    EGSUnit.objects.filter(pk=invoice.egs_unit_id).update(production_csid_token="")
    route = respx.post(REPORT_URL).mock(return_value=httpx.Response(200, json=REPORTED))
    assert submission.submit_invoice(invoice.pk) == {"result": "unit_paused"}
    assert route.call_count == 0 and EGSUnit.objects.get(pk=invoice.egs_unit_id).credentials_need_attention


# --- 429 / unexpected -----------------------------------------------------------------------------


@respx.mock
def test_429_waits_without_counting_an_attempt(make_requested, queued, clock):
    invoice = make_requested("simplified")
    respx.post(REPORT_URL).mock(return_value=httpx.Response(429, headers={"Retry-After": "120"}))
    result = submission.submit_invoice(invoice.pk)
    assert result == {"result": "rate_limited", "wait": 120}
    invoice = fresh(invoice)
    assert invoice.status == "signed" and invoice.attempt_count == 0
    assert invoice.next_retry_at == clock.now + timedelta(seconds=120) and queued == [(invoice.pk, 120)]


@respx.mock
def test_unexpected_status_goes_to_error_without_retry(make_requested, queued):
    invoice = make_requested("simplified")
    respx.post(REPORT_URL).mock(return_value=httpx.Response(404, json={"message": "no such endpoint"}))
    assert submission.submit_invoice(invoice.pk)["result"] == "error"
    invoice = fresh(invoice)
    assert invoice.status == "error" and invoice.last_error["code"] == "submission_unexpected_response" and queued == []


@respx.mock
def test_internal_bug_does_not_strand_the_invoice(make_requested, clock, monkeypatch):
    invoice = make_requested("simplified")
    monkeypatch.setattr(ZatcaClient, "report_invoice", lambda self, *a, **k: (_ for _ in ()).throw(RuntimeError("bug")))
    assert submission.submit_invoice(invoice.pk)["result"] == "retry"
    invoice = fresh(invoice)
    assert invoice.status == "submitting" and invoice.lease_until is None
    assert invoice.submissions.get().error_message.startswith("RuntimeError")


# --- Lease / concurrency / rate limit ---------------------------------------------------------------


@pytest.mark.django_db(transaction=True)
@respx.mock
def test_two_concurrent_workers_submit_exactly_once(make_requested):
    invoice = make_requested("simplified")

    def slow(request):
        time.sleep(0.6)  # long enough for the second worker to arrive while the first is in flight
        return httpx.Response(200, json=REPORTED)

    route = respx.post(REPORT_URL).mock(side_effect=slow)
    results, barrier = [], threading.Barrier(2)

    def worker():
        try:
            barrier.wait(timeout=10)
            results.append(submission.submit_invoice(invoice.pk)["result"])
        finally:
            connection.close()

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert route.call_count == 1
    assert sorted(results)[1] == "reported" and sorted(results)[0] in ("leased", "locked", "not_submittable")
    invoice = fresh(invoice)
    assert invoice.status == "reported" and invoice.submissions.count() == 1


def test_a_held_lease_blocks_other_workers_until_it_expires(make_requested, clock, settings):
    invoice = make_requested("simplified")
    Invoice.objects.filter(pk=invoice.pk).update(lease_until=clock.now + timedelta(seconds=120), status="submitting")
    with respx.mock:
        route = respx.post(REPORT_URL).mock(return_value=httpx.Response(200, json=REPORTED))
        assert submission.submit_invoice(invoice.pk) == {"result": "leased"}
        assert route.call_count == 0
        clock.advance(121)  # the worker that held it died: after expiry the SAME payload is sent again
        assert submission.submit_invoice(invoice.pk)["result"] == "reported"


@respx.mock
def test_per_organization_rate_limit_delays_instead_of_dropping(make_requested, settings, queued, frozen_minute):
    settings.ZATCA_ORG_RATE_LIMIT_PER_MINUTE = 2
    invoices = [make_requested("simplified") for _ in range(3)]
    route = respx.post(REPORT_URL).mock(return_value=httpx.Response(200, json=REPORTED))
    results = [submission.submit_invoice(i.pk) for i in invoices]
    assert [r["result"] for r in results] == ["reported", "reported", "rate_limited"]
    assert 31 <= results[2]["wait"] <= 35 and route.call_count == 2  # 30 s left in the window + 1-5 s jitter
    assert fresh(invoices[2]).status == "signed" and fresh(invoices[2]).attempt_count == 0  # untouched, still queued


def test_rate_limit_is_per_organization(settings, frozen_minute):
    settings.ZATCA_ORG_RATE_LIMIT_PER_MINUTE = 1
    assert submission.rate_limit_wait(1) == 0 and submission.rate_limit_wait(1) > 0
    assert submission.rate_limit_wait(2) == 0
    settings.ZATCA_ORG_RATE_LIMIT_PER_MINUTE = 0  # disabled
    assert submission.rate_limit_wait(1) == 0


@respx.mock
def test_task_requeues_itself_when_the_organization_is_throttled(make_requested, settings, queued, frozen_minute):
    settings.ZATCA_ORG_RATE_LIMIT_PER_MINUTE = 1
    first, second = make_requested("simplified"), make_requested("simplified")
    respx.post(REPORT_URL).mock(return_value=httpx.Response(200, json=REPORTED))
    assert tasks.submit_invoice(first.pk) == "reported"
    assert tasks.submit_invoice(second.pk) == "rate_limited"
    assert len(queued) == 1 and queued[0][0] == second.pk and queued[0][1] > 0


# --- Enqueueing -----------------------------------------------------------------------------------


def test_sign_and_store_enqueues_only_after_commit(onboarded_unit, make_invoice, simplified_payload, monkeypatch, django_capture_on_commit_callbacks):
    calls = []
    monkeypatch.setattr(tasks.submit_invoice, "apply_async", lambda args, countdown=0: calls.append((args, countdown)))
    invoice = make_invoice(simplified_payload)
    with django_capture_on_commit_callbacks(execute=False) as callbacks:
        signed = signing_service.sign_and_store(invoice, submit=True)
    assert calls == [] and len(callbacks) >= 1  # registered, not yet run
    for callback in callbacks:
        callback()
    assert calls == [([signed.pk], 0)]
    assert fresh(signed).enqueued_at is not None and fresh(signed).submit_requested_at is not None


def test_sign_without_submit_does_not_enqueue(onboarded_unit, make_invoice, simplified_payload, monkeypatch, django_capture_on_commit_callbacks):
    calls = []
    monkeypatch.setattr(tasks.submit_invoice, "apply_async", lambda args, countdown=0: calls.append(args))
    with django_capture_on_commit_callbacks(execute=True):
        invoice = signing_service.sign_and_store(make_invoice(simplified_payload), submit=False)
    assert calls == [] and fresh(invoice).submit_requested_at is None and fresh(invoice).submit_disabled is True


def test_sign_and_store_submits_by_default(onboarded_unit, make_invoice, simplified_payload, monkeypatch, django_capture_on_commit_callbacks):
    calls = []
    monkeypatch.setattr(tasks.submit_invoice, "apply_async", lambda args, countdown=0: calls.append(args))
    with django_capture_on_commit_callbacks(execute=True):
        invoice = signing_service.sign_and_store(make_invoice(simplified_payload))
    assert calls == [[invoice.pk]] and fresh(invoice).submit_disabled is False and fresh(invoice).submit_requested_at is not None


def test_an_explicit_submit_lifts_the_opt_out(onboarded_unit, make_invoice, simplified_payload, queued):
    invoice = signing_service.sign_and_store(make_invoice(simplified_payload), submit=False)
    assert queued == []
    submission.request_submission(invoice)
    assert fresh(invoice).submit_disabled is False and fresh(invoice).submit_requested_at is not None and queued == [(invoice.pk, 0)]


def test_nothing_is_queued_when_signing_rolls_back(onboarded_unit, make_invoice, simplified_payload, monkeypatch, django_capture_on_commit_callbacks):
    calls = []
    monkeypatch.setattr(tasks.submit_invoice, "apply_async", lambda args, countdown=0: calls.append(args))
    monkeypatch.setattr(zs, "build_qr", lambda *a, **k: (_ for _ in ()).throw(zs.SigningError("qr")))
    with django_capture_on_commit_callbacks(execute=True):
        with pytest.raises(signing_service.SigningServiceError):
            signing_service.sign_and_store(make_invoice(simplified_payload), submit=True)
    assert calls == []


def test_signing_an_already_signed_invoice_with_submit_only_requests_submission(onboarded_unit, make_invoice, simplified_payload, queued, monkeypatch):
    invoice = signing_service.sign_and_store(make_invoice(simplified_payload), submit=False)
    queued.clear()
    monkeypatch.setattr(zs, "sign_invoice", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no re-sign")))
    again = signing_service.sign_and_store(invoice, submit=True)
    assert again.xml_signed == invoice.xml_signed and again.icv == invoice.icv
    assert fresh(invoice).submit_requested_at is not None and queued == [(invoice.pk, 0)]


def test_broker_outage_does_not_break_the_caller(onboarded_unit, make_invoice, simplified_payload, monkeypatch, caplog):
    monkeypatch.setattr(tasks.submit_invoice, "apply_async", lambda *a, **k: (_ for _ in ()).throw(ConnectionError("redis down")))
    invoice = signing_service.sign_and_store(make_invoice(simplified_payload), submit=True)
    with caplog.at_level(logging.ERROR):
        submission.enqueue_submission(invoice.pk)
    assert "Could not queue submit_invoice" in caplog.text


def test_submit_task_is_routed_to_the_zatca_queue(settings):
    assert settings.CELERY_TASK_ROUTES["einvoicing.tasks.submit_invoice"] == {"queue": "zatca"}
    assert settings.CELERY_TASK_DEFAULT_QUEUE == "default"
    assert tasks.submit_invoice.name == "einvoicing.tasks.submit_invoice"
    from config.celery import app

    queue = app.amqp.router.route({}, tasks.submit_invoice.name)["queue"]
    assert getattr(queue, "name", queue) == "zatca"


def test_tests_never_talk_to_the_real_broker():
    """Regression: the CELERY_BROKER_URL env var (from .env) used to beat the test settings and leak tasks into Redis."""
    from config.celery import app

    assert app.conf.broker_url.startswith("memory://") and tasks.submit_invoice.app.conf.broker_url.startswith("memory://")


def test_beat_schedule_has_the_three_jobs(settings):
    jobs = {entry["task"]: entry["schedule"] for entry in settings.CELERY_BEAT_SCHEDULE.values()}
    assert jobs == {
        "einvoicing.tasks.recover_pending_submissions": 300,
        "einvoicing.tasks.check_reporting_deadlines": 1800,
        "einvoicing.tasks.check_certificate_expiry": 86400,
    }


# --- Beat jobs ------------------------------------------------------------------------------------


def test_recovery_requeues_only_what_is_due_and_unqueued(make_requested, queued, clock):
    now = timezone.now()
    old = now - timedelta(hours=1)
    a = make_requested("simplified")  # signed long ago, never enqueued (crash right after signing)
    b = make_requested("simplified")  # stuck in submitting, lease long expired
    c = make_requested("simplified")  # lease still held by a live worker
    d = make_requested("simplified")  # waiting for its retry time
    e = make_requested("simplified")  # queued two minutes ago: a task is probably alive
    f = make_requested("simplified")  # the client opted out (submit_disabled)
    g = make_requested("simplified")  # already reported
    h = make_requested("simplified")  # rejected
    i = make_requested("simplified")  # signed only 5 minutes ago: the normal task still has time
    j = make_requested("simplified")  # signed long ago and NEVER requested/queued (submission is the default)
    Invoice.objects.filter(pk__in=[x.pk for x in (a, b, c, d, e, f, g, h, j)]).update(signed_at=old)
    Invoice.objects.filter(pk=a.pk).update(enqueued_at=None)
    Invoice.objects.filter(pk=b.pk).update(status="submitting", enqueued_at=old, lease_until=now - timedelta(minutes=5))
    Invoice.objects.filter(pk=c.pk).update(status="submitting", enqueued_at=old, lease_until=now + timedelta(minutes=2))
    Invoice.objects.filter(pk=d.pk).update(status="submitting", enqueued_at=old, next_retry_at=now + timedelta(hours=2))
    Invoice.objects.filter(pk=e.pk).update(enqueued_at=now - timedelta(minutes=2))
    Invoice.objects.filter(pk=f.pk).update(enqueued_at=old, submit_disabled=True)
    Invoice.objects.filter(pk=g.pk).update(status="reported")
    Invoice.objects.filter(pk=h.pk).update(status="rejected")
    Invoice.objects.filter(pk=i.pk).update(signed_at=now - timedelta(minutes=5), enqueued_at=None)
    Invoice.objects.filter(pk=j.pk).update(enqueued_at=None, submit_requested_at=None)

    assert maintenance.recover_pending_submissions(now) == 3
    assert sorted(pk for pk, _ in queued) == sorted([a.pk, b.pk, j.pk])
    assert fresh(j).submit_requested_at is not None  # recovery requests it, so the claim accepts it


def test_recovery_skips_paused_units(make_requested, queued):
    invoice = make_requested("simplified")
    Invoice.objects.filter(pk=invoice.pk).update(enqueued_at=None, signed_at=timezone.now() - timedelta(hours=1))
    EGSUnit.objects.filter(pk=invoice.egs_unit_id).update(queue_paused_at=timezone.now())
    assert maintenance.recover_pending_submissions() == 0 and queued == []


def test_recovery_task_resends_the_stored_payload(make_requested, monkeypatch):
    invoice = make_requested("simplified")
    Invoice.objects.filter(pk=invoice.pk).update(enqueued_at=None, signed_at=timezone.now() - timedelta(hours=1))
    monkeypatch.setattr(submission, "enqueue_submission", lambda invoice_id, countdown=0: tasks.submit_invoice(invoice_id))
    with respx.mock:
        route = respx.post(REPORT_URL).mock(return_value=httpx.Response(200, json=REPORTED))
        assert tasks.recover_pending_submissions() == 1
    assert route.call_count == 1 and fresh(invoice).status == "reported"


@pytest.fixture
def endpoint(org):
    return WebhookEndpoint.objects.create(organization=org, url="https://client.example.com/hook", secret="whsec_test", events=[])


def test_deadline_alert_after_20_hours(make_requested, endpoint, caplog):
    now = timezone.now()
    late, early, standard, done = (make_requested("simplified"), make_requested("simplified"), make_requested("standard"), make_requested("simplified"))
    Invoice.objects.filter(pk=late.pk).update(signed_at=now - timedelta(hours=21))
    Invoice.objects.filter(pk=early.pk).update(signed_at=now - timedelta(hours=19))
    Invoice.objects.filter(pk=standard.pk).update(signed_at=now - timedelta(hours=30))
    Invoice.objects.filter(pk=done.pk).update(signed_at=now - timedelta(hours=25), status="reported")
    with caplog.at_level(logging.WARNING):
        alerted = maintenance.check_reporting_deadlines(now)
    assert alerted == [str(late.uuid)]
    assert "24 h reporting limit" in caplog.text
    assert fresh(late).deadline_alert_sent_at is not None
    delivery = WebhookDelivery.objects.get(event="invoice.reporting_deadline_approaching")
    assert delivery.payload["data"]["invoice"]["uuid"] == str(late.uuid)
    assert delivery.payload["data"]["invoice"]["hours_since_signed"] == 21.0
    assert maintenance.check_reporting_deadlines(now) == []  # once per invoice
    assert tasks.check_reporting_deadlines() == 0


def test_deadline_alert_covers_signed_but_never_submitted_simplified_invoices(onboarded_unit, make_invoice, simplified_payload, standard_payload, endpoint):
    now = timezone.now()
    never_requested = signing_service.sign_and_store(make_invoice(simplified_payload))
    opted_out = signing_service.sign_and_store(make_invoice(simplified_payload), submit=False)
    standard = signing_service.sign_and_store(make_invoice(standard_payload))
    Invoice.objects.filter(pk__in=[never_requested.pk, opted_out.pk, standard.pk]).update(signed_at=now - timedelta(hours=21))
    Invoice.objects.filter(pk=never_requested.pk).update(submit_requested_at=None, enqueued_at=None)
    alerted = maintenance.check_reporting_deadlines(now)
    assert sorted(alerted) == sorted([str(never_requested.uuid), str(opted_out.uuid)])  # the opt-out does not stop the 24 h clock
    assert WebhookDelivery.objects.filter(event="invoice.reporting_deadline_approaching").count() == 2


def test_deadline_alert_includes_invoices_stuck_in_error(make_requested):
    invoice = make_requested("simplified")
    Invoice.objects.filter(pk=invoice.pk).update(status="error", signed_at=timezone.now() - timedelta(hours=22))
    assert maintenance.check_reporting_deadlines() == [str(invoice.uuid)]


def test_certificate_expiry_warnings(onboarded_unit, org, caplog):
    now = timezone.now()
    soon = onboarded_unit
    EGSUnit.objects.filter(pk=soon.pk).update(certificate_expires_at=now + timedelta(days=10))
    far = EGSUnit.objects.create(organization=org, name="Far", certificate_expires_at=now + timedelta(days=90))
    gone = EGSUnit.objects.create(organization=org, name="Gone", certificate_expires_at=now - timedelta(days=3))
    inactive = EGSUnit.objects.create(organization=org, name="Off", is_active=False, certificate_expires_at=now + timedelta(days=1))
    with caplog.at_level(logging.WARNING):
        warned = maintenance.check_certificate_expiry(now)
    assert {w["egs_unit_id"] for w in warned} == {soon.pk, gone.pk}
    assert far.pk not in {w["egs_unit_id"] for w in warned} and inactive.pk not in {w["egs_unit_id"] for w in warned}
    assert "expires in 9 day(s)" in caplog.text or "expires in 10 day(s)" in caplog.text
    assert "has EXPIRED" in caplog.text
    assert tasks.check_certificate_expiry() == 2


def test_status_enum_has_submitting():
    assert Invoice.Status.SUBMITTING == "submitting" and len("submitting") <= Invoice._meta.get_field("status").max_length
    assert FAKE_SECRET  # keep the import used
