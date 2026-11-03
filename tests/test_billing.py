"""Plans and usage limits: quota metering at signing, plan limits on create, production gate, activation, /billing/."""
import threading
from datetime import datetime, timedelta
from datetime import timezone as dt_timezone
from zoneinfo import ZoneInfo

import httpx
import pytest
import respx
from django.contrib import admin
from django.db import connection
from django.test import RequestFactory
from django.utils import timezone

from billing import services as billing
from billing.admin import SubscriptionAdmin
from billing.models import Plan, Subscription, UsageCounter
from einvoicing.models import EGSUnit, Invoice, WebhookDelivery, WebhookEndpoint
from einvoicing.services import signing as signing_service
from einvoicing.services import submission
from tenants.models import Membership

from .conftest import api_key_client, jwt_client
from .test_submission import REPORT_URL, REPORTED

pytestmark = pytest.mark.django_db

RIYADH = ZoneInfo("Asia/Riyadh")


def use_plan(org, *, quota=200, egs=2, keys=3, hooks=2, price=0, active_days=30, **extra):
    """Put `org` on a throw-away plan with the given limits (paid when price > 0 and active_days is not None)."""
    plan = Plan.objects.create(
        code=f"t{Plan.objects.count()}", name_ar="تجريبية", name_en="Test", monthly_invoice_quota=quota,
        max_egs_units=egs, max_api_keys=keys, max_webhooks=hooks, price_sar_monthly=price,
    )
    sub = billing.get_subscription(org)
    sub.plan = plan
    sub.status = Subscription.Status.ACTIVE
    if active_days is not None:
        sub.current_period_start = timezone.now()
        sub.current_period_end = timezone.now() + timedelta(days=active_days)
    for key, value in extra.items():
        setattr(sub, key, value)
    sub.save()
    return plan


# --- Plans and subscriptions ----------------------------------------------------------------------------


def test_default_plans_are_seeded_with_the_agreed_numbers():
    billing.ensure_default_plans()
    plans = {p.code: p for p in Plan.objects.all()}
    assert set(plans) == {"sandbox", "starter", "business", "pro"}
    assert plans["sandbox"].monthly_invoice_quota == 200 and not plans["sandbox"].is_paid
    assert (plans["starter"].price_sar_monthly, plans["starter"].monthly_invoice_quota, plans["starter"].max_egs_units) == (99, 500, 1)
    assert (plans["business"].price_sar_monthly, plans["business"].monthly_invoice_quota, plans["business"].max_egs_units) == (249, 3000, 3)
    assert (plans["pro"].price_sar_monthly, plans["pro"].monthly_invoice_quota, plans["pro"].max_egs_units) == (599, 15000, 10)


def test_new_organizations_start_on_sandbox(make_org):
    org = make_org()
    subscription = Subscription.objects.get(organization=org)
    assert subscription.plan.code == "sandbox" and subscription.status == "active"
    assert not billing.is_paid_active(subscription)


def test_activate_sets_and_extends_the_period():
    org = None
    from tenants.models import Organization

    org = Organization.objects.create(name="X", vat_number="300000000000003")
    starter = Plan.objects.get(code="starter") if Plan.objects.filter(code="starter").exists() else (billing.ensure_default_plans() or Plan.objects.get(code="starter"))
    sub = billing.get_subscription(org)
    sub.plan = starter
    now = datetime(2026, 1, 31, 10, 0, tzinfo=dt_timezone.utc)
    billing.activate(sub, months=1, note="paid by transfer", now=now)
    assert sub.current_period_end == datetime(2026, 2, 28, 10, 0, tzinfo=dt_timezone.utc)  # Jan 31 + 1 month
    assert "paid by transfer" in sub.notes
    billing.activate(sub, months=12, now=now + timedelta(days=1))  # still running: starts at the end of the period
    assert sub.current_period_end == datetime(2027, 2, 28, 10, 0, tzinfo=dt_timezone.utc)


def test_expired_or_cancelled_paid_plan_is_not_active(org):
    use_plan(org, price=99, active_days=30)
    assert billing.can_use_production(org)
    sub = Subscription.objects.get(organization=org)
    sub.current_period_end = timezone.now() - timedelta(minutes=1)
    sub.save()
    assert not billing.can_use_production(org)
    sub.current_period_end = timezone.now() + timedelta(days=5)
    sub.status = Subscription.Status.CANCELLED
    sub.save()
    assert not billing.can_use_production(org)


# --- Quota at signing -----------------------------------------------------------------------------------


def test_signing_counts_and_quota_exceeded_is_402_and_bilingual(org, onboarded_unit, org_client, simplified_payload):
    use_plan(org, quota=2)
    uuids = [org_client.post("/api/v1/invoices/", simplified_payload | {"external_id": f"E{i}", "invoice_number": f"I{i}"}, format="json").json()["uuid"] for i in range(3)]
    assert org_client.post(f"/api/v1/invoices/{uuids[0]}/sign/").status_code == 200
    assert org_client.post(f"/api/v1/invoices/{uuids[1]}/sign/").status_code == 200
    blocked = org_client.post(f"/api/v1/invoices/{uuids[2]}/sign/")
    assert blocked.status_code == 402
    body = blocked.json()
    assert body["code"] == "quota_exceeded" and body["message_ar"] and body["message_en"]
    assert "2" in body["message_en"]
    assert Invoice.objects.get(uuid=uuids[2]).status != "signed"
    assert UsageCounter.objects.get(organization=org).signed_count == 2
    # Re-requesting an invoice that is already signed is idempotent and never counts (or fails) again.
    assert org_client.post(f"/api/v1/invoices/{uuids[0]}/sign/").status_code == 200
    assert UsageCounter.objects.get(organization=org).signed_count == 2


def test_failed_signing_does_not_consume_quota(org, onboarded_unit, make_invoice, simplified_payload, monkeypatch):
    use_plan(org, quota=5)
    from einvoicing.zatca import signing as zs

    def boom(*args, **kwargs):
        raise RuntimeError("signing blew up")

    monkeypatch.setattr(zs, "sign_invoice", boom)
    with pytest.raises(Exception):  # noqa: B017 - whichever error the service raises
        signing_service.sign_and_store(make_invoice(simplified_payload))
    assert not UsageCounter.objects.filter(organization=org, signed_count__gt=0).exists()


@respx.mock
def test_already_signed_invoices_are_still_submitted_when_over_quota(org, onboarded_unit, make_invoice, simplified_payload, monkeypatch):
    """The legal obligation to report a signed invoice outlives the plan: the quota gates signing only."""
    use_plan(org, quota=1)
    monkeypatch.setattr(submission, "schedule_submission", lambda invoice_id, countdown=0: None)
    monkeypatch.setattr(submission, "enqueue_submission", lambda invoice_id, countdown=0: None)
    signed = signing_service.sign_and_store(make_invoice(simplified_payload), submit=True)
    with pytest.raises(signing_service.SigningServiceError) as exc:  # quota is used up: new signing refused
        signing_service.sign_and_store(make_invoice(simplified_payload))
    assert exc.value.code == "quota_exceeded"
    Subscription.objects.filter(organization=org).update(status="cancelled")  # even a cancelled plan
    route = respx.post(REPORT_URL).mock(return_value=httpx.Response(200, json=REPORTED))
    assert submission.submit_invoice(signed.pk) == {"result": "reported", "duplicate": False}
    assert route.called
    assert Invoice.objects.get(pk=signed.pk).status == "reported"


def test_thresholds_fire_the_webhook_once_each(org, onboarded_unit, make_invoice, simplified_payload, monkeypatch):
    from einvoicing.services import webhooks

    monkeypatch.setattr(webhooks, "enqueue_delivery", lambda *a, **k: None)
    use_plan(org, quota=5)
    WebhookEndpoint.objects.create(organization=org, url="https://client.example/hook", secret="s", events=["usage.threshold"])
    for _ in range(5):
        signing_service.sign_and_store(make_invoice(simplified_payload), submit=False)
    deliveries = list(WebhookDelivery.objects.filter(event="usage.threshold").order_by("id"))
    assert [d.payload["data"]["threshold"] for d in deliveries] == [80, 100]
    assert deliveries[0].payload["data"]["used"] == 4 and deliveries[1].payload["data"]["quota"] == 5
    counter = UsageCounter.objects.get(organization=org)
    assert counter.notified_80 and counter.notified_100


def test_usage_threshold_is_a_selectable_webhook_event(org, make_user):
    use_plan(org, hooks=5)
    created = jwt_client(make_user(org)).post("/api/v1/webhooks/", {"url": "https://client.example/h", "events": ["usage.threshold"]}, format="json")
    assert created.status_code == 201, created.content


def test_month_rollover_uses_riyadh_calendar(org):
    # 2026-10-31 21:30 UTC is already 2026-11-01 00:30 in Riyadh (UTC+3).
    late = datetime(2026, 10, 31, 21, 30, tzinfo=dt_timezone.utc)
    assert billing.current_period(late) == "2026-11"
    assert billing.current_period(late - timedelta(hours=1)) == "2026-10"
    use_plan(org, quota=1)
    from django.db import transaction

    with transaction.atomic():
        billing.reserve_signing(org, now=late - timedelta(hours=1))  # October's only invoice
    with transaction.atomic():
        billing.reserve_signing(org, now=late)  # November starts from zero again
    with pytest.raises(billing.BillingError) as exc, transaction.atomic():
        billing.reserve_signing(org, now=late + timedelta(minutes=1))
    assert exc.value.code == "quota_exceeded"
    assert sorted(UsageCounter.objects.filter(organization=org).values_list("period", flat=True)) == ["2026-10", "2026-11"]
    snapshot = billing.usage_snapshot(org, now=late)
    assert snapshot["period"] == "2026-11" and snapshot["resets_at"].astimezone(RIYADH) == datetime(2026, 12, 1, tzinfo=RIYADH)


@pytest.mark.django_db(transaction=True)
def test_concurrent_signing_never_exceeds_the_quota(org, onboarded_unit, make_invoice, simplified_payload):
    use_plan(org, quota=3)
    invoices = [make_invoice(simplified_payload) for _ in range(6)]
    outcomes, barrier = [], threading.Barrier(len(invoices))

    def work(invoice):
        try:
            barrier.wait(timeout=10)
            signing_service.sign_and_store(invoice, submit=False)
            outcomes.append("signed")
        except signing_service.SigningServiceError as exc:
            outcomes.append(exc.code)
        finally:
            connection.close()

    threads = [threading.Thread(target=work, args=(i,)) for i in invoices]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=90)
    assert sorted(outcomes) == ["quota_exceeded"] * 3 + ["signed"] * 3
    assert UsageCounter.objects.get(organization=org).signed_count == 3
    assert Invoice.objects.filter(status="signed").count() == 3


# --- Production gate --------------------------------------------------------------------------------------


def test_production_signing_needs_an_active_paid_plan(org, onboarded_unit, make_invoice, simplified_payload):
    org.environment = "production"
    org.save()
    with pytest.raises(signing_service.SigningServiceError) as exc:
        signing_service.sign_and_store(make_invoice(simplified_payload))
    assert exc.value.code == "subscription_inactive"
    use_plan(org, quota=10, price=99, active_days=30)
    assert signing_service.sign_and_store(make_invoice(simplified_payload), submit=False).status == "signed"
    Subscription.objects.filter(organization=org).update(current_period_end=timezone.now() - timedelta(days=1))
    with pytest.raises(signing_service.SigningServiceError) as exc:
        signing_service.sign_and_store(make_invoice(simplified_payload))
    assert exc.value.code == "subscription_inactive"


def test_cannot_switch_to_production_without_a_paid_plan(org, make_user):
    owner = jwt_client(make_user(org))
    refused = owner.patch("/api/v1/organization/", {"environment": "production"}, format="json")
    assert refused.status_code == 400, refused.content
    assert "production_requires_plan" in refused.content.decode()
    use_plan(org, price=99, active_days=30)
    assert owner.patch("/api/v1/organization/", {"environment": "production"}, format="json").status_code == 200
    assert owner.patch("/api/v1/organization/", {"environment": "simulation"}, format="json").status_code == 200


# --- Plan limits on create ---------------------------------------------------------------------------------


def test_egs_unit_limit(org, make_user):
    use_plan(org, egs=2)
    owner = jwt_client(make_user(org))
    assert owner.post("/api/v1/egs-units/", {"name": "A"}, format="json").status_code == 201
    assert owner.post("/api/v1/egs-units/", {"name": "B"}, format="json").status_code == 201
    blocked = owner.post("/api/v1/egs-units/", {"name": "C"}, format="json")
    assert blocked.status_code == 402 and blocked.json()["code"] == "plan_limit_egs_units" and blocked.json()["message_ar"]
    assert EGSUnit.objects.filter(organization=org).count() == 2


def test_api_key_limit_counts_active_keys_only(org, make_user):
    use_plan(org, keys=2)
    owner = jwt_client(make_user(org))
    first = owner.post("/api/v1/api-keys/", {"name": "k1"}, format="json")
    assert first.status_code == 201
    assert owner.post("/api/v1/api-keys/", {"name": "k2"}, format="json").status_code == 201
    blocked = owner.post("/api/v1/api-keys/", {"name": "k3"}, format="json")
    assert blocked.status_code == 402 and blocked.json()["code"] == "plan_limit_api_keys"
    assert owner.delete(f"/api/v1/api-keys/{first.json()['id']}/").status_code in (200, 204)  # revoke one
    assert owner.post("/api/v1/api-keys/", {"name": "k4"}, format="json").status_code == 201


def test_webhook_limit(org, make_user):
    use_plan(org, hooks=1)
    owner = jwt_client(make_user(org))
    assert owner.post("/api/v1/webhooks/", {"url": "https://a.example/h"}, format="json").status_code == 201
    blocked = owner.post("/api/v1/webhooks/", {"url": "https://b.example/h"}, format="json")
    assert blocked.status_code == 402 and blocked.json()["code"] == "plan_limit_webhooks"


# --- Admin actions ------------------------------------------------------------------------------------------


def test_admin_actions_activate_one_month_and_one_year(org, make_user):
    starter = (billing.ensure_default_plans(), Plan.objects.get(code="starter"))[1]
    sub = billing.get_subscription(org)
    sub.plan = starter
    sub.save()
    staff = make_user(is_staff=True, is_superuser=True)
    model_admin = SubscriptionAdmin(Subscription, admin.site)
    request = RequestFactory().post("/")
    request.user = staff
    request._messages = type("M", (), {"add": lambda *a, **k: None})()
    model_admin.activate_one_month(request, Subscription.objects.filter(pk=sub.pk))
    sub.refresh_from_db()
    assert sub.status == "active" and billing.is_paid_active(sub)
    first_end = sub.current_period_end
    assert timedelta(days=27) < first_end - timezone.now() < timedelta(days=32)
    model_admin.activate_one_year(request, Subscription.objects.filter(pk=sub.pk))
    sub.refresh_from_db()
    assert sub.current_period_end > first_end + timedelta(days=360)
    assert str(staff) in sub.notes


# --- GET /api/v1/billing/ -----------------------------------------------------------------------------------


def test_billing_endpoint(org, make_user, settings):
    settings.SALES_WHATSAPP_NUMBER = "966500000000"
    use_plan(org, quota=10, price=99, active_days=30)
    UsageCounter.objects.create(organization=org, period=billing.current_period(), signed_count=4)
    viewer = jwt_client(make_user(org, role=Membership.Role.VIEWER))
    response = viewer.get("/api/v1/billing/")
    assert response.status_code == 200
    body = response.json()
    assert body["plan"]["code"].startswith("t") and body["paid_active"] is True and body["period_end"]
    assert body["usage"]["signed"] == 4 and body["usage"]["quota"] == 10 and body["usage"]["percent"] == 40
    assert body["usage"]["remaining"] == 6 and body["usage"]["resets_at"]
    assert set(body["limits"]) == {"egs_units", "api_keys", "webhooks"}
    assert body["limits"]["api_keys"]["max"] == 3
    assert body["sales_whatsapp_number"] == "966500000000"
    assert {p["code"] for p in body["plans"]} >= {"sandbox"}


def test_billing_endpoint_is_tenant_scoped_and_needs_login(org, other_org, make_user, api_client):
    use_plan(other_org, quota=999)
    UsageCounter.objects.create(organization=other_org, period=billing.current_period(), signed_count=500)
    body = jwt_client(make_user(org)).get("/api/v1/billing/").json()
    assert body["usage"]["signed"] == 0 and body["usage"]["quota"] == 200
    assert api_client.get("/api/v1/billing/").status_code in (401, 403)
    assert api_key_client(org).get("/api/v1/billing/").status_code in (401, 403)  # dashboard only


def test_submission_code_never_depends_on_billing():
    """Structural guarantee behind 'already signed invoices are always submitted': nothing on the submission path imports billing."""
    import pathlib

    import einvoicing.tasks as tasks_module

    submission_files = [pathlib.Path(submission.__file__), pathlib.Path(tasks_module.__file__)]
    for path in submission_files:
        source = path.read_text(encoding="utf-8")
        assert "billing" not in source, f"{path.name} must not import or call billing"
