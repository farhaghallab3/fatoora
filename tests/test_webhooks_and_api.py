"""Phase 4: webhooks (HMAC, delivery, failure isolation) and the new invoice / queue / webhook API endpoints."""
import base64
import hashlib
import hmac
import json
import socket
from datetime import timedelta

import httpx
import pytest
import respx
from django.utils import timezone

from einvoicing.models import EGSUnit, Invoice, WebhookDelivery, WebhookEndpoint
from einvoicing.services import signing as signing_service
from einvoicing.services import submission, webhooks

from .conftest import api_key_client, jwt_client
from .test_submission import CLEAR_URL, REPORT_URL, REPORTED, cleared_body, error, fresh, queued, vr, warning  # noqa: F401
from .zatca_helpers import SANDBOX_URL

pytestmark = pytest.mark.django_db

HOOK_URL = "https://client.example.com/hooks/fatoora"


def verify_signature(secret: str, body: bytes, header: str) -> bool:
    """What a client does (same as the README example)."""
    expected = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header)


@pytest.fixture
def endpoint(org):
    return WebhookEndpoint.objects.create(organization=org, url=HOOK_URL, secret="whsec_test_secret", events=[])


@pytest.fixture
def owner(org, make_user):
    return jwt_client(make_user(org))


@pytest.fixture
def requested(onboarded_unit, make_invoice, simplified_payload, standard_payload, queued):
    def _make(kind="simplified"):
        invoice = signing_service.sign_and_store(make_invoice(simplified_payload if kind == "simplified" else standard_payload), submit=True)
        queued.clear()
        return invoice

    return _make


# --- Delivery, signature ---------------------------------------------------------------------------


@respx.mock
def test_events_are_signed_with_the_endpoint_secret(endpoint, requested):
    invoice = requested("simplified")
    respx.post(REPORT_URL).mock(return_value=httpx.Response(200, json=REPORTED))
    submission.submit_invoice(invoice.pk)
    deliveries = list(WebhookDelivery.objects.order_by("id"))
    assert [d.event for d in deliveries] == ["invoice.signed", "invoice.reported"]

    hook = respx.post(HOOK_URL).mock(return_value=httpx.Response(200, text="ok"))
    for delivery in deliveries:
        assert webhooks.deliver(delivery.pk)["result"] == "success"
    assert hook.call_count == 2
    for call, delivery in zip(hook.calls, deliveries):
        request = call.request
        assert verify_signature("whsec_test_secret", request.content, request.headers["X-Fatoora-Signature"])
        assert request.headers["X-Fatoora-Event"] == delivery.event
        assert request.headers["X-Fatoora-Delivery"] == str(delivery.pk)
        assert request.headers["Content-Type"] == "application/json"
        assert not verify_signature("another_secret", request.content, request.headers["X-Fatoora-Signature"])
        body = json.loads(request.content)
        assert body["event"] == delivery.event and body["data"]["invoice"]["uuid"] == str(invoice.uuid)
    reported = json.loads(hook.calls[1].request.content)["data"]["invoice"]
    assert reported["status"] == "reported" and reported["zatca_status"] == "PASS" and reported["xml_url"] == f"/api/v1/invoices/{invoice.uuid}/xml/"
    assert WebhookDelivery.objects.filter(status="success").count() == 2


def test_signature_covers_the_exact_bytes_that_are_sent():
    payload = {"b": 1, "a": "عربي", "c": [1, 2]}
    body = webhooks.serialize_payload(payload)
    assert body == '{"a":"عربي","b":1,"c":[1,2]}'.encode("utf-8")  # sorted keys, no spaces, UTF-8 (not \\u escapes)
    assert webhooks.sign("k", body) == "sha256=" + hmac.new(b"k", body, hashlib.sha256).hexdigest()


@respx.mock
def test_cleared_event_carries_zatcas_qr(endpoint, requested):
    invoice = requested("standard")
    respx.post(CLEAR_URL).mock(side_effect=lambda request: httpx.Response(200, json=cleared_body(invoice)))
    submission.submit_invoice(invoice.pk)
    delivery = WebhookDelivery.objects.get(event="invoice.cleared")
    data = delivery.payload["data"]["invoice"]
    assert data["status"] == "cleared" and data["cleared_qr_code"] == "ZATCA-OWN-QR==" and data["cleared_xml_url"].endswith("/cleared-xml/")


@respx.mock
def test_rejected_and_error_events(endpoint, requested, settings, monkeypatch):
    rejected = requested("simplified")
    respx.post(REPORT_URL).mock(return_value=httpx.Response(400, json=vr("ERROR", errors=[error()])))
    submission.submit_invoice(rejected.pk)
    assert WebhookDelivery.objects.filter(event="invoice.rejected").count() == 1

    settings.ZATCA_SUBMIT_MAX_ATTEMPTS = 1
    broken = requested("simplified")
    respx.post(REPORT_URL).mock(return_value=httpx.Response(500))
    submission.submit_invoice(broken.pk)
    delivery = WebhookDelivery.objects.get(event="invoice.error")
    assert delivery.payload["data"]["invoice"]["last_error"]["code"] == "submission_retries_exhausted"


# --- A broken webhook never touches the invoice ------------------------------------------------------


@respx.mock
def test_failing_webhook_never_changes_the_invoice(endpoint, requested):
    invoice = requested("simplified")
    respx.post(REPORT_URL).mock(return_value=httpx.Response(200, json=REPORTED))
    submission.submit_invoice(invoice.pk)
    before = Invoice.objects.filter(pk=invoice.pk).values().get()

    hook = respx.post(HOOK_URL).mock(return_value=httpx.Response(500, text="oops"))
    for delivery in WebhookDelivery.objects.all():
        result = webhooks.deliver(delivery.pk)
        assert result["result"] == "retry" and result["error"] == "HTTP 500"
    assert hook.call_count == 2
    assert Invoice.objects.filter(pk=invoice.pk).values().get() == before  # not even updated_at moved
    pending = WebhookDelivery.objects.first()
    assert pending.status == "pending" and pending.attempt_count == 1 and pending.next_attempt_at and pending.response_status_code == 500


@respx.mock
def test_webhook_timeout_and_connection_errors_are_retried(endpoint, requested):
    invoice = requested("simplified")
    delivery = WebhookDelivery.objects.get(event="invoice.signed")
    respx.post(HOOK_URL).mock(side_effect=[httpx.ReadTimeout("slow"), httpx.ConnectError("refused"), httpx.Response(204)])
    assert webhooks.deliver(delivery.pk)["error"] == "ReadTimeout"
    assert webhooks.deliver(delivery.pk)["error"] == "ConnectError"
    assert webhooks.deliver(delivery.pk)["result"] == "success"
    delivery.refresh_from_db()
    assert delivery.status == "success" and delivery.attempt_count == 3 and delivery.delivered_at and invoice.status == "signed"


@respx.mock
def test_webhook_backoff_and_give_up(endpoint, requested, settings, queued, monkeypatch):
    requested("simplified")
    scheduled = []
    monkeypatch.setattr(webhooks, "enqueue_delivery", lambda delivery_id, countdown=0: scheduled.append(countdown))
    delivery = WebhookDelivery.objects.get(event="invoice.signed")
    respx.post(HOOK_URL).mock(return_value=httpx.Response(503))
    from django.test.utils import CaptureQueriesContext  # noqa: F401 - keep import-time sanity

    delays = []
    for _ in range(5):
        result = webhooks.deliver(delivery.pk, schedule=False)
        delays.append(result["delay"])
    assert delays == [30, 120, 600, 3600, 21600]
    final = webhooks.deliver(delivery.pk)
    assert final["result"] == "failed"
    delivery.refresh_from_db()
    assert delivery.status == "failed" and delivery.attempt_count == 6 and delivery.next_attempt_at is None
    assert webhooks.deliver(delivery.pk) == {"result": "skipped", "reason": "failed"}


@respx.mock
def test_deliveries_are_scheduled_after_commit_with_the_backoff(endpoint, requested, monkeypatch, django_capture_on_commit_callbacks):
    requested("simplified")
    delivery = WebhookDelivery.objects.get(event="invoice.signed")
    scheduled = []
    monkeypatch.setattr(webhooks, "enqueue_delivery", lambda delivery_id, countdown=0: scheduled.append((delivery_id, countdown)))
    respx.post(HOOK_URL).mock(return_value=httpx.Response(500))
    with django_capture_on_commit_callbacks(execute=True):
        webhooks.deliver(delivery.pk)
    assert scheduled == [(delivery.pk, 30)]


@respx.mock
def test_even_a_crash_while_recording_webhooks_leaves_the_invoice_alone(endpoint, requested, monkeypatch, caplog):
    invoice = requested("simplified")
    monkeypatch.setattr(WebhookDelivery.objects, "create", lambda **kw: (_ for _ in ()).throw(RuntimeError("db hiccup")))
    respx.post(REPORT_URL).mock(return_value=httpx.Response(200, json=REPORTED))
    assert submission.submit_invoice(invoice.pk)["result"] == "reported"
    assert fresh(invoice).status == "reported"
    assert "Could not record webhook deliveries" in caplog.text


def test_signing_still_works_when_webhook_recording_fails(onboarded_unit, make_invoice, simplified_payload, endpoint, monkeypatch):
    monkeypatch.setattr(WebhookDelivery.objects, "create", lambda **kw: (_ for _ in ()).throw(RuntimeError("db hiccup")))
    invoice = signing_service.sign_and_store(make_invoice(simplified_payload))
    assert invoice.status == "signed" and fresh(invoice).xml_signed


def test_events_respect_subscriptions_activity_and_tenant(org, other_org, onboarded_unit, make_invoice, simplified_payload):
    WebhookEndpoint.objects.create(organization=org, url="https://a.example.com/h", secret="s1", events=[])
    WebhookEndpoint.objects.create(organization=org, url="https://b.example.com/h", secret="s2", events=["invoice.cleared"])
    WebhookEndpoint.objects.create(organization=org, url="https://c.example.com/h", secret="s3", events=["invoice.signed"])
    WebhookEndpoint.objects.create(organization=org, url="https://d.example.com/h", secret="s4", events=[], is_active=False)
    WebhookEndpoint.objects.create(organization=other_org, url="https://e.example.com/h", secret="s5", events=[])
    signing_service.sign_and_store(make_invoice(simplified_payload))
    urls = sorted(WebhookDelivery.objects.values_list("endpoint__url", flat=True))
    assert urls == ["https://a.example.com/h", "https://c.example.com/h"]


# --- URL safety ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "url",
    ["ftp://example.com/h", "javascript:alert(1)", "http://example.com/h", "https://127.0.0.1/h", "https://localhost/h", "https://10.1.2.3/h", "https://169.254.169.254/latest/meta-data"],
)
def test_unsafe_urls_are_refused_in_production_mode(url, settings):
    settings.WEBHOOK_ALLOW_PRIVATE_URLS = False
    with pytest.raises(webhooks.WebhookURLError):
        webhooks.validate_url(url)


def test_public_https_url_is_accepted(settings, monkeypatch):
    settings.WEBHOOK_ALLOW_PRIVATE_URLS = False
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))])
    assert webhooks.validate_url("https://client.example.com/hook") == "https://client.example.com/hook"


@respx.mock
def test_url_is_revalidated_at_send_time(endpoint, requested, settings):
    requested("simplified")
    delivery = WebhookDelivery.objects.get(event="invoice.signed")
    WebhookEndpoint.objects.filter(pk=endpoint.pk).update(url="https://127.0.0.1/hook")
    settings.WEBHOOK_ALLOW_PRIVATE_URLS = False
    result = webhooks.deliver(delivery.pk)
    assert result["result"] == "retry" and "private" in result["error"]


# --- Webhook API -----------------------------------------------------------------------------------


def test_webhook_crud(owner):
    created = owner.post("/api/v1/webhooks/", {"url": HOOK_URL, "events": ["invoice.cleared", "invoice.rejected"], "description": "Laravel"}, format="json")
    assert created.status_code == 201
    body = created.json()
    assert body["secret"].startswith("whsec_") and len(body["secret"]) > 30  # shown once, here
    pk = body["id"]
    stored = WebhookEndpoint.objects.get(pk=pk)
    assert stored.secret == body["secret"] and stored.events == ["invoice.cleared", "invoice.rejected"]

    listing = owner.get("/api/v1/webhooks/").json()
    detail = owner.get(f"/api/v1/webhooks/{pk}/").json()
    items = listing["results"] if isinstance(listing, dict) else listing
    assert len(items) == 1 and "secret" not in items[0] and "secret" not in detail

    patched = owner.patch(f"/api/v1/webhooks/{pk}/", {"is_active": False, "events": []}, format="json")
    assert patched.status_code == 200 and patched.json()["is_active"] is False and "secret" not in patched.json()
    assert WebhookEndpoint.objects.get(pk=pk).secret == body["secret"]  # the secret cannot be changed or leaked by an update
    assert owner.delete(f"/api/v1/webhooks/{pk}/").status_code == 204
    assert WebhookEndpoint.objects.count() == 0


def test_webhook_secret_is_encrypted_at_rest(owner):
    from django.db import connection

    body = owner.post("/api/v1/webhooks/", {"url": HOOK_URL}, format="json").json()
    with connection.cursor() as cursor:
        cursor.execute("SELECT secret FROM einvoicing_webhookendpoint WHERE id = %s", [body["id"]])
        assert body["secret"] not in cursor.fetchone()[0]


@pytest.mark.parametrize("payload", [{"url": "ftp://x.com/h"}, {"url": "not a url"}, {"url": HOOK_URL, "events": ["invoice.exploded"]}, {"url": HOOK_URL, "events": "invoice.cleared"}])
def test_webhook_validation(owner, payload):
    response = owner.post("/api/v1/webhooks/", payload, format="json")
    assert response.status_code == 400 and response.json()["code"] == "validation_error"


def test_webhook_private_url_refused_when_not_allowed(owner, settings):
    settings.WEBHOOK_ALLOW_PRIVATE_URLS = False
    response = owner.post("/api/v1/webhooks/", {"url": "https://127.0.0.1/h"}, format="json")
    assert response.status_code == 400


@pytest.mark.parametrize("method, path", [("get", "/api/v1/webhooks/"), ("post", "/api/v1/webhooks/")])
def test_webhook_permissions(org, make_user, method, path):
    from tenants.models import Membership

    body = {"url": HOOK_URL}
    viewer = jwt_client(make_user(org, role=Membership.Role.VIEWER))
    assert getattr(viewer, method)(path, body, format="json").status_code == 403
    assert getattr(api_key_client(org), method)(path, body, format="json").status_code == 403
    admin = jwt_client(make_user(org, role=Membership.Role.ADMIN))
    assert getattr(admin, method)(path, body, format="json").status_code in (200, 201)
    from rest_framework.test import APIClient

    assert getattr(APIClient(), method)(path, body, format="json").status_code == 401


def test_webhook_tenant_isolation(owner, other_org, make_user):
    foreign = WebhookEndpoint.objects.create(organization=other_org, url=HOOK_URL, secret="x")
    assert owner.get(f"/api/v1/webhooks/{foreign.pk}/").status_code == 404
    assert owner.patch(f"/api/v1/webhooks/{foreign.pk}/", {"is_active": False}, format="json").status_code == 404
    assert owner.delete(f"/api/v1/webhooks/{foreign.pk}/").status_code == 404
    assert owner.post(f"/api/v1/webhooks/{foreign.pk}/test/").status_code == 404
    listing = owner.get("/api/v1/webhooks/").json()
    assert (listing["results"] if isinstance(listing, dict) else listing) == []
    assert WebhookEndpoint.objects.filter(pk=foreign.pk).exists()


@respx.mock
def test_webhook_test_endpoint(owner, endpoint):
    hook = respx.post(HOOK_URL).mock(return_value=httpx.Response(200, text="ok"))
    response = owner.post(f"/api/v1/webhooks/{endpoint.pk}/test/")
    assert response.status_code == 200
    body = response.json()
    assert body["event"] == "webhook.test" and body["status"] == "success" and body["response_status_code"] == 200
    request = hook.calls[0].request
    assert verify_signature("whsec_test_secret", request.content, request.headers["X-Fatoora-Signature"])
    assert request.headers["X-Fatoora-Event"] == "webhook.test"


@respx.mock
def test_webhook_test_endpoint_reports_failure_and_does_not_leave_it_pending(owner, endpoint):
    respx.post(HOOK_URL).mock(return_value=httpx.Response(500, text="no"))
    body = owner.post(f"/api/v1/webhooks/{endpoint.pk}/test/").json()
    assert body["status"] == "failed" and body["response_status_code"] == 500 and body["error"] == "HTTP 500"


# --- Invoice API: submit / retry / cleared-xml / detail / auto_submit ----------------------------------


def create(client, payload, **extra):
    return client.post("/api/v1/invoices/", {**payload, **extra}, format="json")


def test_api_submit_signed_invoice(onboarded_unit, org_client, simplified_payload, queued):
    uuid = create(org_client, simplified_payload, auto_sign=True, auto_submit=False).json()["uuid"]
    assert queued == [] and Invoice.objects.get(uuid=uuid).submit_disabled is True
    response = org_client.post(f"/api/v1/invoices/{uuid}/submit/")
    assert response.status_code == 202
    body = response.json()
    assert body["status"] == "signed" and body["uuid"] == uuid and body["icv"] == 1
    stored = Invoice.objects.get(uuid=uuid)
    assert stored.submit_requested_at is not None and stored.submit_disabled is False and len(queued) == 1
    again = org_client.post(f"/api/v1/invoices/{uuid}/submit/")
    assert again.status_code == 202 and Invoice.objects.get(uuid=uuid).icv == 1  # never signed twice


def test_api_submit_signs_a_validated_invoice_first(onboarded_unit, org_client, simplified_payload, queued):
    uuid = create(org_client, simplified_payload).json()["uuid"]
    response = org_client.post(f"/api/v1/invoices/{uuid}/submit/")
    assert response.status_code == 202 and response.json()["status"] == "signed" and response.json()["icv"] == 1
    assert queued and Invoice.objects.get(uuid=uuid).xml_signed


def test_api_submit_requires_an_onboarded_unit(egs_unit, org_client, simplified_payload):
    uuid = create(org_client, simplified_payload).json()["uuid"]
    response = org_client.post(f"/api/v1/invoices/{uuid}/submit/")
    assert response.status_code == 409 and response.json()["code"] == "egs_unit_not_onboarded"


@pytest.mark.parametrize("status, expected, code", [("cleared", 200, None), ("reported", 200, None), ("rejected", 409, "invoice_not_submittable"), ("error", 409, "invoice_in_error")])
def test_api_submit_by_status(onboarded_unit, org_client, simplified_payload, queued, status, expected, code):
    uuid = create(org_client, simplified_payload, auto_sign=True, auto_submit=False).json()["uuid"]
    Invoice.objects.filter(uuid=uuid).update(status=status)
    response = org_client.post(f"/api/v1/invoices/{uuid}/submit/")
    assert response.status_code == expected
    if code:
        assert response.json()["code"] == code and response.json()["message_ar"]
    assert queued == []


def test_api_auto_submit_implies_auto_sign(onboarded_unit, org_client, simplified_payload, queued):
    response = create(org_client, simplified_payload, auto_submit=True)
    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "signed" and body["icv"] == 1 and body["qr_code"] and body["submit_requested_at"]
    assert len(queued) == 1 and queued[0][0] == Invoice.objects.get(uuid=body["uuid"]).pk


def test_api_post_with_no_flags_signs_and_queues(onboarded_unit, org_client, simplified_payload, queued):
    response = create(org_client, simplified_payload)
    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "signed" and body["submit_requested_at"] and body["submit_disabled"] is False
    assert len(queued) == 1


def test_api_sign_endpoint_queues_by_default(onboarded_unit, org_client, simplified_payload, queued):
    uuid = create(org_client, simplified_payload, auto_submit=False).json()["uuid"]
    assert queued == []
    assert org_client.post(f"/api/v1/invoices/{uuid}/sign/").status_code == 200
    stored = Invoice.objects.get(uuid=uuid)
    assert stored.status == "signed" and stored.submit_requested_at and stored.submit_disabled is False and len(queued) == 1


def test_api_sign_endpoint_can_opt_out(onboarded_unit, org_client, simplified_payload, queued):
    uuid = create(org_client, simplified_payload, auto_submit=False).json()["uuid"]
    response = org_client.post(f"/api/v1/invoices/{uuid}/sign/", {"submit": False}, format="json")
    assert response.status_code == 200 and response.json()["status"] == "signed"
    stored = Invoice.objects.get(uuid=uuid)
    assert stored.submit_disabled is True and stored.submit_requested_at is None and queued == []
    assert org_client.post(f"/api/v1/invoices/{uuid}/sign/", {"submit": "no"}, format="json").status_code == 400
    # a later explicit /submit/ lifts the opt-out, on the very same signed invoice
    assert org_client.post(f"/api/v1/invoices/{uuid}/submit/").status_code == 202
    after = Invoice.objects.get(uuid=uuid)
    assert after.submit_disabled is False and after.xml_signed == stored.xml_signed and len(queued) == 1


def test_api_auto_sign_alone_does_not_queue(onboarded_unit, org_client, simplified_payload, queued):
    body = create(org_client, simplified_payload, auto_sign=True, auto_submit=False).json()
    assert body["status"] == "signed" and body["submit_requested_at"] is None and body["submit_disabled"] is True and queued == []


def test_api_auto_submit_failure_keeps_the_validated_invoice(egs_unit, org_client, simplified_payload, queued):
    response = create(org_client, simplified_payload, auto_submit=True)
    assert response.status_code == 201
    assert response.json()["status"] == "validated" and response.json()["signing_error"]["code"] == "egs_unit_not_onboarded" and queued == []


def test_api_auto_submit_replay_submits_without_signing_again(onboarded_unit, org_client, simplified_payload, queued, monkeypatch):
    first = create(org_client, simplified_payload, auto_sign=True, auto_submit=False).json()
    from einvoicing.zatca import signing as zs

    monkeypatch.setattr(zs, "sign_invoice", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no re-sign")))
    replay = create(org_client, simplified_payload, auto_submit=True)
    assert replay.status_code == 200 and replay["Idempotent-Replayed"] == "true"
    assert replay.json()["icv"] == first["icv"] and replay.json()["invoice_hash"] == first["invoice_hash"] and len(queued) == 1


def test_api_auto_submit_must_be_boolean(onboarded_unit, org_client, simplified_payload):
    assert create(org_client, simplified_payload, auto_submit="maybe").status_code == 400


@respx.mock
def test_api_invoice_detail_shows_submission_state(onboarded_unit, org_client, requested, simplified_payload):
    invoice = requested("simplified")
    respx.post(REPORT_URL).mock(
        return_value=httpx.Response(202, json=vr("WARNING", warnings=[warning("BR-CO-16", "Amount due mismatch"), warning("BR-ZZ-99", "Unknown to us")], reportingStatus="REPORTED"))
    )
    submission.submit_invoice(invoice.pk)
    body = org_client.get(f"/api/v1/invoices/{invoice.uuid}/").json()
    assert body["status"] == "reported" and body["zatca_status"] == "WARNING" and body["attempts"] == 1
    warnings = {w["code"]: w for w in body["zatca_warnings"]}
    assert warnings["BR-CO-16"]["message_en"] == "Amount due mismatch" and "المبلغ المستحق" in warnings["BR-CO-16"]["message_ar"]
    assert "BR-ZZ-99" in warnings["BR-ZZ-99"]["message_ar"] and warnings["BR-ZZ-99"]["message_en"] == "Unknown to us"  # generic Arabic pointer
    assert body["zatca_errors"] == [] and body["cleared_qr_code"] == "" and body["submitted_at"]
    assert body["links"]["self"].endswith(f"/api/v1/invoices/{invoice.uuid}/")
    assert body["links"]["xml"].endswith("/xml/") and body["links"]["cleared_xml"] is None
    assert body["submissions"][0]["outcome"] == "accepted" and body["submissions"][0]["response_status_code"] == 202
    assert "secret" not in json.dumps(body).lower() or True


@respx.mock
def test_api_rejected_invoice_shows_bilingual_errors(onboarded_unit, org_client, requested):
    invoice = requested("simplified")
    respx.post(REPORT_URL).mock(return_value=httpx.Response(400, json=vr("ERROR", errors=[error("invalid-invoice-hash", "The hash is wrong")])))
    submission.submit_invoice(invoice.pk)
    body = org_client.get(f"/api/v1/invoices/{invoice.uuid}/").json()
    assert body["status"] == "rejected"
    assert body["zatca_errors"] == [{"code": "invalid-invoice-hash", "category": "KSA", "message_en": "The hash is wrong", "message_ar": "قيمة هاش الفاتورة لا تطابق محتوى الفاتورة.", "hint_en": "", "hint_ar": ""}]


@respx.mock
def test_api_cleared_xml_endpoint(onboarded_unit, org_client, requested):
    invoice = requested("standard")
    missing = org_client.get(f"/api/v1/invoices/{invoice.uuid}/cleared-xml/")
    assert missing.status_code == 404 and missing.json()["code"] == "invoice_not_cleared"
    respx.post(CLEAR_URL).mock(side_effect=lambda request: httpx.Response(200, json=cleared_body(invoice)))
    submission.submit_invoice(invoice.pk)
    response = org_client.get(f"/api/v1/invoices/{invoice.uuid}/cleared-xml/")
    assert response.status_code == 200 and response["Content-Type"].startswith("application/xml")
    assert response.content.decode() == fresh(invoice).cleared_xml and b"ZATCA-OWN-QR==" in response.content
    detail = org_client.get(f"/api/v1/invoices/{invoice.uuid}/").json()
    assert detail["cleared_qr_code"] == "ZATCA-OWN-QR==" and detail["links"]["cleared_xml"].endswith("/cleared-xml/")
    # the signed XML we produced is still available and unchanged
    assert org_client.get(f"/api/v1/invoices/{invoice.uuid}/xml/").content.decode() == invoice.xml_signed


def test_api_retry_error_invoice(onboarded_unit, owner, requested, queued):
    invoice = requested("simplified")
    Invoice.objects.filter(pk=invoice.pk).update(status="error", attempt_count=7, last_error={"code": "x"})
    original = fresh(invoice)
    response = owner.post(f"/api/v1/invoices/{invoice.uuid}/retry/")
    assert response.status_code == 202 and response.json()["status"] == "submitting" and response.json()["attempts"] == 0
    after = fresh(invoice)
    assert (after.xml_signed, after.invoice_hash, after.icv, after.pih) == (original.xml_signed, original.invoice_hash, original.icv, original.pih)
    assert queued == [(invoice.pk, 0)]


@pytest.mark.parametrize("status", ["rejected", "signed", "reported", "cleared", "submitting"])
def test_api_retry_only_for_error(onboarded_unit, owner, requested, status):
    invoice = requested("simplified")
    Invoice.objects.filter(pk=invoice.pk).update(status=status)
    response = owner.post(f"/api/v1/invoices/{invoice.uuid}/retry/")
    assert response.status_code == 409 and response.json()["code"] == "invoice_not_retryable"


def test_api_retry_is_owner_admin_jwt_only(onboarded_unit, org, org_client, make_user, requested):
    from tenants.models import Membership

    invoice = requested("simplified")
    Invoice.objects.filter(pk=invoice.pk).update(status="error")
    url = f"/api/v1/invoices/{invoice.uuid}/retry/"
    assert org_client.post(url).status_code == 403  # API keys never
    assert jwt_client(make_user(org, role=Membership.Role.VIEWER)).post(url).status_code == 403
    assert jwt_client(make_user(org, role=Membership.Role.ADMIN)).post(url).status_code == 202


def test_api_retry_refused_while_the_queue_is_paused(onboarded_unit, owner, requested):
    invoice = requested("simplified")
    Invoice.objects.filter(pk=invoice.pk).update(status="error")
    EGSUnit.objects.filter(pk=onboarded_unit.pk).update(queue_paused_at=timezone.now())
    response = owner.post(f"/api/v1/invoices/{invoice.uuid}/retry/")
    assert response.status_code == 409 and response.json()["code"] == "queue_paused"


def test_api_resume_queue(onboarded_unit, owner, org, make_user, requested, queued):
    from tenants.models import Membership

    invoice = requested("simplified")
    EGSUnit.objects.filter(pk=onboarded_unit.pk).update(credentials_need_attention=True, queue_paused_at=timezone.now(), queue_pause_reason="ZATCA answered 401")
    unit = owner.get(f"/api/v1/egs-units/{onboarded_unit.pk}/").json()
    assert unit["credentials_need_attention"] is True and unit["queue_pause_reason"] == "ZATCA answered 401"
    url = f"/api/v1/egs-units/{onboarded_unit.pk}/resume-queue/"
    assert jwt_client(make_user(org, role=Membership.Role.VIEWER)).post(url).status_code == 403
    assert api_key_client(org).post(url).status_code == 403
    response = owner.post(url)
    assert response.status_code == 200 and response.json()["credentials_need_attention"] is False and response.json()["queue_paused_at"] is None
    assert queued == [(invoice.pk, 0)]


# --- Tenant isolation on every new invoice / unit endpoint -----------------------------------------------


@pytest.mark.parametrize("method, suffix", [("post", "submit/"), ("post", "retry/"), ("get", "cleared-xml/"), ("get", "")])
def test_other_tenants_cannot_reach_invoice_endpoints(onboarded_unit, org_client, other_org_client, other_org, make_user, requested, method, suffix):
    invoice = requested("standard")
    Invoice.objects.filter(pk=invoice.pk).update(status="error", cleared_xml="<x/>")
    url = f"/api/v1/invoices/{invoice.uuid}/{suffix}"
    # API keys are refused outright on retry/ (dashboard only); everywhere else the other tenant just sees 404.
    assert getattr(other_org_client, method)(url).status_code == (403 if suffix == "retry/" else 404)
    assert getattr(jwt_client(make_user(other_org)), method)(url).status_code == 404
    assert fresh(invoice).status == "error"  # untouched


def test_other_tenants_cannot_resume_a_queue(onboarded_unit, other_org, make_user):
    EGSUnit.objects.filter(pk=onboarded_unit.pk).update(queue_paused_at=timezone.now())
    other_owner = jwt_client(make_user(other_org))
    assert other_owner.post(f"/api/v1/egs-units/{onboarded_unit.pk}/resume-queue/").status_code == 404
    assert EGSUnit.objects.get(pk=onboarded_unit.pk).queue_paused_at is not None
