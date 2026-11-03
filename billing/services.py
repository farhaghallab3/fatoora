"""Plans, subscriptions and usage limits.

What is enforced, and what deliberately is not:

- SIGNING is metered: `reserve_signing()` runs inside the signing transaction, takes a row lock on the month's counter,
  refuses (402 `quota_exceeded`) when the quota is used up, and otherwise counts the invoice. If signing fails afterwards
  the transaction rolls back and the count with it.
- SUBMISSION is never blocked. An invoice that is already signed carries a legal obligation to reach ZATCA, whatever the
  plan or the quota says, so nothing in einvoicing/services/submission.py calls into this module.
- Creating EGS units, API keys and webhooks is limited by the plan (402 `plan_limit_*`).
- The `production` environment needs an active paid subscription.
"""
import calendar
import logging
from contextlib import contextmanager
from datetime import datetime

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from core.exceptions import BilingualAPIException

from .models import Plan, Subscription, UsageCounter
from .plans import DEFAULT_PLANS, SANDBOX

logger = logging.getLogger(__name__)

RESOURCES = {"egs_units": "max_egs_units", "api_keys": "max_api_keys", "webhooks": "max_webhooks"}
THRESHOLDS = (80, 100)


class BillingError(BilingualAPIException):
    """402 Payment Required with a bilingual catalog code. Usable as a plain exception in services (it carries
    `code` and `params`) and as an API exception (the DRF handler renders it)."""

    def __init__(self, code: str, **params):
        super().__init__(code, status_code=402, **params)
        self.code = code
        self.params = params


# --- Plans / subscriptions ------------------------------------------------------------------------------


def ensure_default_plans() -> None:
    """Create any default plan that is missing (never overwrites a plan an operator edited)."""
    for data in DEFAULT_PLANS:
        Plan.objects.get_or_create(code=data["code"], defaults={k: v for k, v in data.items() if k != "code"})


def sandbox_plan() -> Plan:
    plan = Plan.objects.filter(code=SANDBOX).first()
    if plan is None:
        ensure_default_plans()
        plan = Plan.objects.get(code=SANDBOX)
    return plan


def get_subscription(organization) -> Subscription:
    """The organization's subscription, created on the Sandbox plan if it has none yet."""
    try:
        return Subscription.objects.select_related("plan").get(organization=organization)
    except Subscription.DoesNotExist:
        subscription, _ = Subscription.objects.get_or_create(
            organization=organization, defaults={"plan": sandbox_plan(), "status": Subscription.Status.ACTIVE}
        )
        return Subscription.objects.select_related("plan").get(pk=subscription.pk)


def is_paid_active(subscription: Subscription, now=None) -> bool:
    """A paid plan that is trial/active and whose period has not ended."""
    now = now or timezone.now()
    if not subscription.plan.is_paid:
        return False
    if subscription.status not in (Subscription.Status.ACTIVE, Subscription.Status.TRIAL):
        return False
    return subscription.current_period_end is not None and subscription.current_period_end > now


def can_use_production(organization) -> bool:
    return is_paid_active(get_subscription(organization))


def add_months(moment: datetime, months: int) -> datetime:
    """Calendar-aware month arithmetic (Jan 31 + 1 month = Feb 28/29)."""
    index = moment.month - 1 + months
    year, month = moment.year + index // 12, index % 12 + 1
    day = min(moment.day, calendar.monthrange(year, month)[1])
    return moment.replace(year=year, month=month, day=day)


def activate(subscription: Subscription, *, months: int, note: str = "", now=None) -> Subscription:
    """Activate (or extend) a subscription by hand. If it is still running the new period starts at its end,
    so paying early never loses days."""
    now = now or timezone.now()
    running = subscription.status == Subscription.Status.ACTIVE and subscription.current_period_end and subscription.current_period_end > now
    start = subscription.current_period_end if running else now
    subscription.status = Subscription.Status.ACTIVE
    subscription.current_period_start = subscription.current_period_start if running else now
    subscription.current_period_end = add_months(start, months)
    if note:
        stamp = timezone.localtime(now).strftime("%Y-%m-%d")
        subscription.notes = f"{subscription.notes}\n[{stamp}] {note}".strip()
    subscription.save()
    return subscription


# --- Usage ------------------------------------------------------------------------------------------------


def current_period(now=None) -> str:
    """The calendar month in Asia/Riyadh, e.g. "2026-11"."""
    return timezone.localtime(now or timezone.now()).strftime("%Y-%m")


def _quota_error(counter: UsageCounter, plan: Plan, period: str) -> BillingError:
    return BillingError("quota_exceeded", used=counter.signed_count, quota=plan.monthly_invoice_quota, period=period)


def reserve_signing(organization, *, now=None) -> UsageCounter:
    """Count one signed invoice against this month's quota. MUST run inside the transaction that signs the invoice.

    Raises BillingError("subscription_inactive") for a production organization without an active paid plan, and
    BillingError("quota_exceeded") when the month's quota is used up. Fires the `usage.threshold` webhook the first
    time usage reaches 80 % and 100 %.
    """
    if not transaction.get_connection().in_atomic_block:
        raise RuntimeError("reserve_signing() must be called inside transaction.atomic().")
    now = now or timezone.now()
    subscription = get_subscription(organization)
    plan = subscription.plan
    if organization.environment == "production" and not is_paid_active(subscription, now):
        raise BillingError("subscription_inactive")

    period = current_period(now)
    # INSERT ... ON CONFLICT DO NOTHING, then lock the row: safe when two requests create the first row at once.
    UsageCounter.objects.bulk_create([UsageCounter(organization=organization, period=period)], ignore_conflicts=True)
    counter = UsageCounter.objects.select_for_update().get(organization=organization, period=period)
    if counter.signed_count >= plan.monthly_invoice_quota:
        raise _quota_error(counter, plan, period)

    counter.signed_count += 1
    fired = []
    for threshold in THRESHOLDS:
        flag = f"notified_{threshold}"
        if not getattr(counter, flag) and counter.signed_count * 100 >= plan.monthly_invoice_quota * threshold:
            setattr(counter, flag, True)
            fired.append(threshold)
    counter.save()
    for threshold in fired:
        _emit_threshold(organization, threshold, counter, plan, period)
    return counter


def _emit_threshold(organization, threshold: int, counter: UsageCounter, plan: Plan, period: str) -> None:
    from einvoicing.services import webhooks

    logger.warning("Organization %s reached %s%% of its monthly invoice quota (%s/%s)", organization.pk, threshold, counter.signed_count, plan.monthly_invoice_quota)
    webhooks.emit_organization_event(
        organization,
        "usage.threshold",
        {"threshold": threshold, "used": counter.signed_count, "quota": plan.monthly_invoice_quota, "period": period, "plan": plan.code},
    )


def resource_usage(organization) -> dict[str, int]:
    from api_keys.models import APIKey
    from einvoicing.models import EGSUnit, WebhookEndpoint

    return {
        "egs_units": EGSUnit.objects.filter(organization=organization, is_active=True).count(),
        "api_keys": APIKey.objects.filter(organization=organization, is_active=True).count(),
        "webhooks": WebhookEndpoint.objects.filter(organization=organization).count(),
    }


@contextmanager
def guard_resource(organization, resource: str):
    """Use around the creation of an EGS unit / API key / webhook:

        with billing.guard_resource(org, "api_keys"):
            create_the_key()

    The subscription row is locked for the duration, so two parallel creations cannot both slip under the limit.
    """
    field = RESOURCES[resource]
    with transaction.atomic():
        subscription = Subscription.objects.select_for_update().select_related("plan").filter(organization=organization).first()
        if subscription is None:
            get_subscription(organization)
            subscription = Subscription.objects.select_for_update().select_related("plan").get(organization=organization)
        limit = getattr(subscription.plan, field)
        used = resource_usage(organization)[resource]
        if used >= limit:
            raise BillingError(f"plan_limit_{resource}", max=limit, used=used, plan=subscription.plan.name_en)
        yield


def usage_snapshot(organization, now=None) -> dict:
    """Everything the billing page and the dashboard banner need."""
    now = now or timezone.now()
    subscription = get_subscription(organization)
    plan = subscription.plan
    period = current_period(now)
    counter = UsageCounter.objects.filter(organization=organization, period=period).first()
    signed = counter.signed_count if counter else 0
    quota = plan.monthly_invoice_quota
    used = resource_usage(organization)
    local = timezone.localtime(now)
    next_month = add_months(local.replace(day=1, hour=0, minute=0, second=0, microsecond=0), 1)
    return {
        "plan": plan,
        "subscription": subscription,
        "paid_active": is_paid_active(subscription, now),
        "period": period,
        "signed": signed,
        "quota": quota,
        "remaining": max(0, quota - signed),
        "percent": min(100, int(signed * 100 / quota)) if quota else 100,
        "resets_at": next_month,
        "limits": {name: {"used": used[name], "max": getattr(plan, field)} for name, field in RESOURCES.items()},
    }


__all__ = ["BillingError", "activate", "can_use_production", "ensure_default_plans", "get_subscription", "guard_resource", "reserve_signing", "usage_snapshot"]
