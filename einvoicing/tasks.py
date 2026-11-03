"""Celery tasks. Business logic lives in einvoicing.services; these are thin, idempotent wrappers.

Run (Windows): ``celery -A config worker -P solo -l info -Q zatca,default`` and, in a second terminal,
``celery -A config beat -l info``.
"""
from celery import shared_task

from .services import maintenance, submission, webhooks


@shared_task(name="einvoicing.tasks.submit_invoice", ignore_result=True)
def submit_invoice(invoice_id: int) -> str:
    """One submission attempt (queue `zatca`). Follow-up attempts are queued by the service with a countdown."""
    result = submission.submit_invoice(invoice_id)
    if result.get("result") == "rate_limited" and result.get("wait"):
        submission.enqueue_submission(invoice_id, countdown=result["wait"])  # the organization's budget is spent
    return result.get("result", "")


@shared_task(name="einvoicing.tasks.deliver_webhook", ignore_result=True)
def deliver_webhook(delivery_id: int) -> str:
    return webhooks.deliver(delivery_id).get("result", "")


@shared_task(name="einvoicing.tasks.recover_pending_submissions", ignore_result=True)
def recover_pending_submissions() -> int:
    return maintenance.recover_pending_submissions()


@shared_task(name="einvoicing.tasks.check_reporting_deadlines", ignore_result=True)
def check_reporting_deadlines() -> int:
    return len(maintenance.check_reporting_deadlines())


@shared_task(name="einvoicing.tasks.check_certificate_expiry", ignore_result=True)
def check_certificate_expiry() -> int:
    return len(maintenance.check_certificate_expiry())
