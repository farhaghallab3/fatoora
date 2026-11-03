"""Numbers for the customer dashboard (GET /api/v1/dashboard/stats/). Everything is scoped to one organization.

Query budget (independent of how many invoices exist): 3 grouped counts (today / 7 days / 30 days), 2 counts +
2 short lists for rejected / error invoices, 1 for the reporting-deadline list, 1 for EGS units. The lists are capped.
"""
from datetime import timedelta

from django.conf import settings
from django.db.models import Count
from django.utils import timezone

from ..models import EGSUnit, Invoice
from ..zatca.messages import localize

Status = Invoice.Status
ATTENTION_LIMIT = 10
STATUSES = [value for value, _ in Invoice.Status.choices]


def _counts_since(organization, since) -> dict:
    rows = Invoice.objects.filter(organization=organization, created_at__gte=since).values("status").annotate(n=Count("id"))
    counts = {status: 0 for status in STATUSES}
    for row in rows:
        counts[row["status"]] = row["n"]
    counts["total"] = sum(counts.values())
    return counts


def _brief(invoice: Invoice) -> dict:
    first_error = (localize(invoice.zatca_errors) or [None])[0]
    return {
        "uuid": str(invoice.uuid),
        "invoice_number": invoice.invoice_number,
        "external_id": invoice.external_id,
        "invoice_type": invoice.invoice_type,
        "status": invoice.status,
        "payable_amount": str(invoice.payable_amount),
        "updated_at": invoice.updated_at,
        "signed_at": invoice.signed_at,
        "error": first_error,
        "last_error": invoice.last_error,
    }


def build_stats(organization, now=None) -> dict:
    now = now or timezone.now()
    start_of_today = timezone.localtime(now).replace(hour=0, minute=0, second=0, microsecond=0)
    counts = {
        "today": _counts_since(organization, start_of_today),
        "last_7_days": _counts_since(organization, start_of_today - timedelta(days=6)),
        "last_30_days": _counts_since(organization, start_of_today - timedelta(days=29)),
    }

    invoices = Invoice.objects.filter(organization=organization)
    attention = {}
    for status in (Status.REJECTED, Status.ERROR):
        queryset = invoices.filter(status=status)
        attention[f"{status}_count"] = queryset.count()
        attention[status] = [_brief(i) for i in queryset.order_by("-updated_at")[:ATTENTION_LIMIT]]

    deadline_hours = settings.ZATCA_DEADLINE_ALERT_HOURS
    late = invoices.filter(
        invoice_type=Invoice.InvoiceType.SIMPLIFIED,
        status__in=[Status.SIGNED, Status.SUBMITTING, Status.ERROR],
        signed_at__lte=now - timedelta(hours=deadline_hours),
    ).order_by("signed_at")
    deadline = {
        "threshold_hours": deadline_hours,
        "limit_hours": 24,
        "count": late.count(),
        "invoices": [
            {**_brief(i), "hours_since_signed": round((now - i.signed_at).total_seconds() / 3600, 1)}
            for i in late[:ATTENTION_LIMIT]
        ],
    }

    units = list(EGSUnit.objects.filter(organization=organization, is_active=True))
    horizon = now + timedelta(days=settings.ZATCA_CERT_EXPIRY_WARNING_DAYS)
    certificates = []
    for unit in units:
        if unit.certificate_expires_at and unit.certificate_expires_at <= horizon:
            days_left = (unit.certificate_expires_at - now).days
            certificates.append(
                {
                    "egs_unit_id": unit.pk,
                    "name": unit.name,
                    "expires_at": unit.certificate_expires_at,
                    "days_left": days_left,
                    "state": "expired" if unit.certificate_expires_at < now else "expiring",
                }
            )
    certificates.sort(key=lambda c: c["expires_at"])
    paused = [
        {
            "egs_unit_id": unit.pk,
            "name": unit.name,
            "reason": unit.queue_pause_reason,
            "paused_at": unit.queue_paused_at,
            "credentials_need_attention": unit.credentials_need_attention,
        }
        for unit in units
        if unit.queue_paused_at is not None
    ]
    return {
        "generated_at": now,
        "counts": counts,
        "needs_attention": attention,
        "reporting_deadline": deadline,
        "certificates": certificates,
        "paused_queues": paused,
        "egs_units": {
            "total": len(units),
            "onboarded": sum(1 for u in units if u.onboarding_status == EGSUnit.OnboardingStatus.PRODUCTION_CSID),
        },
    }
