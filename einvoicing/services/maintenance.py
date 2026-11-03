"""Periodic jobs (Celery beat): crash recovery, the 24-hour reporting deadline, certificate expiry."""
import logging
from datetime import timedelta

from django.conf import settings
from django.db.models import Q
from django.utils import timezone

from ..models import EGSUnit, Invoice
from . import submission, webhooks

logger = logging.getLogger(__name__)

Status = Invoice.Status


def recover_pending_submissions(now=None) -> int:
    """Queue invoices that should have been sent but have no live task: the worker or broker died after signing, a
    countdown task was lost, or a lease expired mid-flight. Selects `signed` and stuck `submitting` invoices that
    were signed more than ZATCA_RECOVERY_MIN_AGE_SECONDS (10 min) ago, are due, whose unit is not paused, that were
    not queued within ZATCA_RECOVERY_GRACE_SECONDS, and that the client did not opt out of (`submit_disabled`).
    Submission is the default, so signed-but-never-submitted invoices are included. Resends the stored payload;
    never re-signs. Returns how many were queued."""
    now = now or timezone.now()
    grace = now - timedelta(seconds=settings.ZATCA_RECOVERY_GRACE_SECONDS)
    old_enough = now - timedelta(seconds=settings.ZATCA_RECOVERY_MIN_AGE_SECONDS)
    due = (
        Invoice.objects.filter(
            status__in=[Status.SIGNED, Status.SUBMITTING],
            submit_disabled=False,
            signed_at__lte=old_enough,
            egs_unit__queue_paused_at__isnull=True,
        )
        .filter(Q(next_retry_at__isnull=True) | Q(next_retry_at__lte=now))
        .filter(Q(lease_until__isnull=True) | Q(lease_until__lte=now))
        .filter(Q(enqueued_at__isnull=True) | Q(enqueued_at__lte=grace))
        .order_by("signed_at")
        .values_list("pk", flat=True)[: settings.ZATCA_RECOVERY_BATCH]
    )
    ids = list(due)
    Invoice.objects.filter(pk__in=ids, submit_requested_at__isnull=True).update(submit_requested_at=now)
    for invoice_id in ids:
        submission.enqueue_submission(invoice_id)
    if ids:
        logger.warning("Recovery: re-queued %s invoice(s) for submission", len(ids))
    return len(ids)


def check_reporting_deadlines(now=None) -> list[str]:
    """Simplified invoices must reach ZATCA within 24 h of issue. Warn once, after ZATCA_DEADLINE_ALERT_HOURS, about
    signed invoices that are still not reported (including ones stuck in `error`), and fire the
    `invoice.reporting_deadline_approaching` webhook. Returns the invoice UUIDs alerted."""
    now = now or timezone.now()
    limit = now - timedelta(hours=settings.ZATCA_DEADLINE_ALERT_HOURS)
    late = Invoice.objects.filter(
        invoice_type=Invoice.InvoiceType.SIMPLIFIED,
        status__in=[Status.SIGNED, Status.SUBMITTING, Status.ERROR],
        signed_at__lte=limit,
        deadline_alert_sent_at__isnull=True,
    ).select_related("organization")
    alerted = []
    for invoice in late:
        hours = (now - invoice.signed_at).total_seconds() / 3600
        deadline = invoice.signed_at + timedelta(hours=24)
        logger.warning(
            "Invoice %s (%s, org %s) signed %.1f h ago is still %s; ZATCA's 24 h reporting limit ends at %s",
            invoice.uuid, invoice.invoice_number, invoice.organization_id, hours, invoice.status, deadline.isoformat(),
        )
        invoice.deadline_alert_sent_at = now
        invoice.save(update_fields=["deadline_alert_sent_at", "updated_at"])
        webhooks.emit(invoice, "invoice.reporting_deadline_approaching", {"hours_since_signed": round(hours, 1), "deadline_at": deadline.isoformat()})
        alerted.append(str(invoice.uuid))
    return alerted


def check_certificate_expiry(now=None) -> list[dict]:
    """Warn about EGS units whose certificate expires within ZATCA_CERT_EXPIRY_WARNING_DAYS (or already has)."""
    now = now or timezone.now()
    horizon = now + timedelta(days=settings.ZATCA_CERT_EXPIRY_WARNING_DAYS)
    units = EGSUnit.objects.filter(is_active=True, certificate_expires_at__isnull=False, certificate_expires_at__lte=horizon).select_related(
        "organization"
    )
    warned = []
    for unit in units:
        days = (unit.certificate_expires_at - now).days
        state = "has EXPIRED" if days < 0 else f"expires in {days} day(s)"
        logger.warning("Certificate of EGS unit %s (%s, org %s) %s (%s)", unit.pk, unit.name, unit.organization_id, state, unit.certificate_expires_at.date())
        warned.append({"egs_unit_id": unit.pk, "organization_id": unit.organization_id, "expires_at": unit.certificate_expires_at.isoformat(), "days_left": days})
    return warned
