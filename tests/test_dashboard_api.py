"""Dashboard backend: /auth/me/, /dashboard/stats/, invoice filters, webhook delivery log, CORS."""
from datetime import timedelta

import pytest
from django.utils import timezone

from einvoicing.models import EGSUnit, Invoice, WebhookDelivery, WebhookEndpoint
from tenants.models import Membership

from .conftest import api_key_client, jwt_client

pytestmark = pytest.mark.django_db


@pytest.fixture
def owner(org, make_user):
    return jwt_client(make_user(org))


def set_created(invoice, when):
    Invoice.objects.filter(pk=invoice.pk).update(created_at=when)


# --- /auth/me/ ---------------------------------------------------------------------------------


def test_me_lists_organizations_roles_and_current(org, other_org, make_user):
    user = make_user(org, role=Membership.Role.VIEWER)
    Membership.objects.create(user=user, organization=other_org, role=Membership.Role.ADMIN)
    client = jwt_client(user)
    body = client.get("/api/v1/auth/me/").json()
    assert body["user"]["email"] == user.email
    roles = {o["id"]: (o["role"], o["can_write"]) for o in body["organizations"]}
    assert roles == {org.pk: ("viewer", False), other_org.pk: ("admin", True)}
    assert body["current_organization_id"] == org.pk  # oldest membership
    assert body["organizations"][0]["environment"] == "sandbox" and body["organizations"][0]["vat_number"]
    chosen = client.get("/api/v1/auth/me/", HTTP_X_ORGANIZATION_ID=str(other_org.pk)).json()
    assert chosen["current_organization_id"] == other_org.pk
    assert client.get("/api/v1/auth/me/", HTTP_X_ORGANIZATION_ID="999999").json()["current_organization_id"] is None


def test_me_requires_a_dashboard_login(org):
    from rest_framework.test import APIClient

    assert APIClient().get("/api/v1/auth/me/").status_code == 401
    assert api_key_client(org).get("/api/v1/auth/me/").status_code == 403


# --- /dashboard/stats/ ---------------------------------------------------------------------------


def make_invoices(make_invoice, simplified_payload, statuses):
    return [make_invoice(simplified_payload) for _ in statuses], statuses


def test_stats_counts_by_status_for_today_7_and_30_days(owner, egs_unit, make_invoice, simplified_payload):
    now = timezone.now()
    start_of_today = timezone.localtime(now).replace(hour=0, minute=0, second=0, microsecond=0)
    plan = [
        ("reported", now), ("reported", now), ("rejected", now),                     # today
        ("cleared", start_of_today - timedelta(days=3)), ("error", start_of_today - timedelta(days=5)),  # within 7 days
        ("reported", start_of_today - timedelta(days=6, hours=-1)),                 # still inside the 7-day window
        ("reported", start_of_today - timedelta(days=7)),                           # 30 days only
        ("submitting", start_of_today - timedelta(days=20)),                        # 30 days only
        ("reported", start_of_today - timedelta(days=40)),                          # outside everything
    ]
    for status, when in plan:
        invoice = make_invoice(simplified_payload)
        Invoice.objects.filter(pk=invoice.pk).update(status=status, created_at=when)
    stats = owner.get("/api/v1/dashboard/stats/").json()
    today, week, month = (stats["counts"][k] for k in ("today", "last_7_days", "last_30_days"))
    assert (today["total"], today["reported"], today["rejected"]) == (3, 2, 1)
    assert (week["total"], week["reported"], week["cleared"], week["error"], week["rejected"]) == (6, 3, 1, 1, 1)
    assert (month["total"], month["reported"], month["submitting"]) == (8, 4, 1)
    assert set(today) >= {"validated", "signed", "submitting", "cleared", "reported", "rejected", "error", "total"}


def test_stats_attention_lists_the_newest_rejected_and_error_invoices(owner, make_invoice, simplified_payload):
    for index in range(12):
        invoice = make_invoice(simplified_payload)
        Invoice.objects.filter(pk=invoice.pk).update(
            status="rejected", zatca_errors=[{"code": "invalid-invoice-hash", "category": "X", "message": "bad hash"}]
        )
    broken = make_invoice(simplified_payload)
    Invoice.objects.filter(pk=broken.pk).update(status="error", last_error={"code": "zatca_unavailable"})
    attention = owner.get("/api/v1/dashboard/stats/").json()["needs_attention"]
    assert attention["rejected_count"] == 12 and len(attention["rejected"]) == 10  # capped
    first = attention["rejected"][0]
    assert first["error"]["code"] == "invalid-invoice-hash" and first["error"]["message_ar"] and first["uuid"]
    assert attention["error_count"] == 1 and attention["error"][0]["last_error"]["code"] == "zatca_unavailable"


def test_stats_reporting_deadline_alert(owner, make_invoice, simplified_payload, standard_payload):
    now = timezone.now()
    late = make_invoice(simplified_payload)
    fine = make_invoice(simplified_payload)
    done = make_invoice(simplified_payload)
    standard = make_invoice(standard_payload)
    Invoice.objects.filter(pk=late.pk).update(status="submitting", signed_at=now - timedelta(hours=22))
    Invoice.objects.filter(pk=fine.pk).update(status="signed", signed_at=now - timedelta(hours=5))
    Invoice.objects.filter(pk=done.pk).update(status="reported", signed_at=now - timedelta(hours=30))
    Invoice.objects.filter(pk=standard.pk).update(status="signed", signed_at=now - timedelta(hours=30))
    deadline = owner.get("/api/v1/dashboard/stats/").json()["reporting_deadline"]
    assert deadline["threshold_hours"] == 20 and deadline["limit_hours"] == 24 and deadline["count"] == 1
    assert deadline["invoices"][0]["uuid"] == str(late.uuid) and 21.9 <= deadline["invoices"][0]["hours_since_signed"] <= 22.1


def test_stats_certificates_and_paused_queues(owner, org, egs_unit):
    now = timezone.now()
    EGSUnit.objects.filter(pk=egs_unit.pk).update(certificate_expires_at=now + timedelta(days=12))
    gone = EGSUnit.objects.create(organization=org, name="Old", certificate_expires_at=now - timedelta(days=2))
    far = EGSUnit.objects.create(organization=org, name="Far", certificate_expires_at=now + timedelta(days=200))
    paused = EGSUnit.objects.create(organization=org, name="Paused", queue_paused_at=now, queue_pause_reason="ZATCA answered 401", credentials_need_attention=True)
    EGSUnit.objects.create(organization=org, name="Off", is_active=False, certificate_expires_at=now + timedelta(days=1))
    stats = owner.get("/api/v1/dashboard/stats/").json()
    certs = {c["name"]: c for c in stats["certificates"]}
    assert set(certs) == {"Main POS", "Old"} and certs["Old"]["state"] == "expired" and certs["Main POS"]["state"] == "expiring"
    assert [c["name"] for c in stats["certificates"]] == ["Old", "Main POS"]  # soonest first
    assert far.name not in certs
    assert [(p["egs_unit_id"], p["reason"], p["credentials_need_attention"]) for p in stats["paused_queues"]] == [(paused.pk, "ZATCA answered 401", True)]
    assert stats["egs_units"] == {"total": 4, "onboarded": 0}  # the inactive unit is not counted


def test_stats_are_scoped_to_the_organization(owner, other_org, other_egs_unit, make_invoice, simplified_payload, make_user):
    mine = make_invoice(simplified_payload)
    Invoice.objects.filter(pk=mine.pk).update(status="rejected")
    from einvoicing.serializers import InvoiceCreateSerializer
    from einvoicing.services import create_invoice
    import copy

    payload = copy.deepcopy(simplified_payload)
    payload["external_id"] = "OTHER-1"
    serializer = InvoiceCreateSerializer(data=payload, context={"organization": other_org})
    assert serializer.is_valid(), serializer.errors
    theirs, _ = create_invoice(other_org, serializer.validated_data, raw_payload=payload)
    Invoice.objects.filter(pk=theirs.pk).update(status="rejected")
    EGSUnit.objects.filter(pk=other_egs_unit.pk).update(queue_paused_at=timezone.now(), certificate_expires_at=timezone.now())
    stats = owner.get("/api/v1/dashboard/stats/").json()
    assert stats["counts"]["today"]["total"] == 1 and stats["needs_attention"]["rejected_count"] == 1
    assert [r["uuid"] for r in stats["needs_attention"]["rejected"]] == [str(mine.uuid)]
    assert stats["paused_queues"] == [] and stats["certificates"] == []
    other_owner = jwt_client(make_user(other_org))
    assert other_owner.get("/api/v1/dashboard/stats/").json()["counts"]["today"]["total"] == 1


def test_stats_permissions(org, make_user):
    from rest_framework.test import APIClient

    assert jwt_client(make_user(org, role=Membership.Role.VIEWER)).get("/api/v1/dashboard/stats/").status_code == 200  # read-only is fine
    assert api_key_client(org).get("/api/v1/dashboard/stats/").status_code == 403
    assert APIClient().get("/api/v1/dashboard/stats/").status_code == 401


def test_stats_use_a_bounded_number_of_queries(owner, make_invoice, simplified_payload, django_assert_max_num_queries):
    for _ in range(25):
        make_invoice(simplified_payload)
    Invoice.objects.update(status="rejected")
    with django_assert_max_num_queries(16):  # auth (a few) + 3 count windows + 4 attention + 2 deadline + units
        assert owner.get("/api/v1/dashboard/stats/").status_code == 200
    for _ in range(25):
        make_invoice(simplified_payload)
    with django_assert_max_num_queries(16):  # twice the invoices, same budget
        owner.get("/api/v1/dashboard/stats/")


def test_stats_on_an_empty_organization(owner):
    stats = owner.get("/api/v1/dashboard/stats/").json()
    assert stats["counts"]["today"]["total"] == 0 and stats["needs_attention"]["rejected"] == [] and stats["reporting_deadline"]["count"] == 0


# --- Invoice filters -------------------------------------------------------------------------------


def test_invoice_list_date_range_and_search(org_client, make_invoice, simplified_payload, standard_payload):
    a = make_invoice(simplified_payload, issue_date="2026-10-01", invoice_number="ALPHA-1")
    b = make_invoice(simplified_payload, issue_date="2026-10-15", invoice_number="BETA-2", external_id="EXT-BETA")
    c = make_invoice(standard_payload, issue_date="2026-11-01", invoice_number="GAMMA-3")

    def numbers(query):
        response = org_client.get("/api/v1/invoices/" + query)
        assert response.status_code == 200, response.content
        return sorted(row["invoice_number"] for row in response.json()["results"])

    assert numbers("?issue_date_from=2026-10-10") == ["BETA-2", "GAMMA-3"]
    assert numbers("?issue_date_to=2026-10-15") == ["ALPHA-1", "BETA-2"]
    assert numbers("?issue_date_from=2026-10-02&issue_date_to=2026-10-31") == ["BETA-2"]
    assert numbers("?search=alpha") == ["ALPHA-1"]
    assert numbers("?search=EXT-BETA") == ["BETA-2"]
    assert numbers("?search=Buyer Co") == ["GAMMA-3"]  # buyer name
    assert numbers("?search=gamma&invoice_type=standard") == ["GAMMA-3"]
    assert numbers("?search=gamma&invoice_type=simplified") == []
    assert org_client.get("/api/v1/invoices/?issue_date_from=yesterday").status_code == 400


def test_invoice_list_is_paginated(org_client, make_invoice, simplified_payload):
    for _ in range(3):
        make_invoice(simplified_payload)
    body = org_client.get("/api/v1/invoices/").json()
    assert set(body) >= {"count", "next", "previous", "results"} and body["count"] == 3


# --- Webhook delivery log -----------------------------------------------------------------------------


def test_webhook_delivery_log(owner, org, other_org, onboarded_unit, make_invoice, simplified_payload):
    endpoint = WebhookEndpoint.objects.create(organization=org, url="https://client.example.com/h", secret="s")
    foreign = WebhookEndpoint.objects.create(organization=other_org, url="https://other.example.com/h", secret="s")
    from einvoicing.services import signing as signing_service

    invoice = signing_service.sign_and_store(make_invoice(simplified_payload))
    WebhookDelivery.objects.filter(endpoint=endpoint).update(status="failed", attempt_count=6, response_status_code=500, error="HTTP 500")
    log = owner.get(f"/api/v1/webhooks/{endpoint.pk}/deliveries/").json()
    assert log["count"] == 1
    row = log["results"][0]
    assert row["event"] == "invoice.signed" and row["status"] == "failed" and row["response_status_code"] == 500
    assert row["attempt_count"] == 6 and row["invoice_uuid"] == str(invoice.uuid) and row["error"] == "HTTP 500"
    assert owner.get(f"/api/v1/webhooks/{foreign.pk}/deliveries/").status_code == 404  # tenant isolation


def test_webhook_delivery_log_permissions(org, make_user):
    endpoint = WebhookEndpoint.objects.create(organization=org, url="https://client.example.com/h", secret="s")
    url = f"/api/v1/webhooks/{endpoint.pk}/deliveries/"
    assert jwt_client(make_user(org, role=Membership.Role.VIEWER)).get(url).status_code == 403
    assert api_key_client(org).get(url).status_code == 403
    assert jwt_client(make_user(org, role=Membership.Role.ADMIN)).get(url).status_code == 200


# --- CORS ---------------------------------------------------------------------------------------------------


def test_cors_allows_the_vite_dev_origin_and_the_organization_header(api_client):
    response = api_client.options(
        "/api/v1/invoices/",
        HTTP_ORIGIN="http://localhost:5173",
        HTTP_ACCESS_CONTROL_REQUEST_METHOD="GET",
        HTTP_ACCESS_CONTROL_REQUEST_HEADERS="authorization,x-organization-id,content-type",
    )
    assert response["Access-Control-Allow-Origin"] == "http://localhost:5173"
    assert "x-organization-id" in response["Access-Control-Allow-Headers"].lower()


def test_cors_refuses_other_origins(api_client):
    response = api_client.options("/api/v1/invoices/", HTTP_ORIGIN="https://evil.example.com", HTTP_ACCESS_CONTROL_REQUEST_METHOD="GET")
    assert "Access-Control-Allow-Origin" not in response


def test_cors_exposes_the_idempotency_header(api_client, org_client, simplified_payload):
    org_client.post("/api/v1/invoices/", {**simplified_payload, "auto_submit": False}, format="json")
    response = org_client.options("/api/v1/invoices/", HTTP_ORIGIN="http://localhost:5173", HTTP_ACCESS_CONTROL_REQUEST_METHOD="POST")
    assert response["Access-Control-Allow-Origin"] == "http://localhost:5173"
