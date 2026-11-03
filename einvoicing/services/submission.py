"""Send signed invoices to ZATCA: clearance (standard / B2B) and reporting (simplified / B2C).

THE RULE: an invoice is signed exactly once (services/signing.py). Every attempt below resends the very same
stored bytes: ``xml_signed``, ``invoice_hash`` and ``uuid``. Nothing is rebuilt, re-signed or re-numbered, so the
ICV/PIH chain is never touched by retries.

One attempt, in three steps (``submit_invoice``):

1. CLAIM (short transaction, row lock): check the invoice is due and the unit's queue is not paused, set the
   status to ``submitting``, take a lease (``lease_until``) so no other worker submits it at the same time, and
   create the Submission row (outcome ``in_flight``). Committed before the network call.
2. SEND (no transaction): one POST to ZATCA. A timeout or dropped connection means the outcome is UNKNOWN: ZATCA
   may or may not have processed it.
3. FINISH (short transaction, row lock): write the outcome.

    200 / 202   accepted (202 = with warnings)      -> cleared / reported   (cleared XML + ZATCA QR stored)
    409         duplicate: ZATCA already has it      -> cleared / reported   (recorded as accepted_as_duplicate)
    400         rejected                             -> rejected             (errors stored, NEVER retried)
    401 / 403   our credentials are refused          -> unit queue paused, attempt not counted, no retry burnt
    303         clearance is switched off            -> report the same payload instead (same attempt)
    429         rate limited                         -> retried later, attempt not counted
    5xx, timeout, network error                      -> stays ``submitting``; retried with exponential backoff
                                                        (+ jitter); after the last attempt -> error

Retried requests that hit "duplicate" are therefore treated as success, which is what makes retrying an
unknown outcome safe.
"""
import base64
import logging
import random
import time
from dataclasses import dataclass
from datetime import timedelta

from django.conf import settings
from django.core.cache import cache
from django.db import OperationalError, transaction
from django.db.models import Max
from django.utils import timezone

from core.errors import bilingual

from ..models import EGSUnit, Invoice, Submission
from ..zatca import signing as zatca_signing
from ..zatca.client import SubmissionResponse, ZatcaClient
from ..zatca.exceptions import ZatcaUnavailableError
from . import webhooks

logger = logging.getLogger(__name__)

Status = Invoice.Status


class SubmissionError(Exception):
    """Raised by the API-facing helpers (request_submission / retry_invoice). `code` is a catalog code."""

    def __init__(self, code: str, **params):
        super().__init__(code)
        self.code = code
        self.params = params

    @property
    def payload(self) -> dict:
        return bilingual(self.code, **self.params)


def _now():
    return timezone.now()


# --- Scheduling ----------------------------------------------------------------------------------


def retry_delay(attempt_count: int) -> float:
    """Seconds to wait after the `attempt_count`-th failed attempt: 1m, 5m, 15m, 1h, 3h, 6h, 6h ... (+/- jitter)."""
    schedule = settings.ZATCA_SUBMIT_BACKOFF
    base = schedule[min(max(attempt_count, 1) - 1, len(schedule) - 1)]
    jitter = settings.ZATCA_SUBMIT_JITTER
    return base * (1 + random.uniform(-jitter, jitter)) if jitter else float(base)


def enqueue_submission(invoice_id: int, countdown: float = 0) -> None:
    """Put a submit task on the `zatca` queue. A broker outage must not break the caller: the beat job
    `recover_pending_submissions` picks the invoice up later."""
    from .. import tasks

    Invoice.objects.filter(pk=invoice_id).update(enqueued_at=_now())
    try:
        tasks.submit_invoice.apply_async(args=[invoice_id], countdown=max(0, int(countdown)))
    except Exception:  # noqa: BLE001 - kombu/redis errors are many; recovery covers it
        logger.exception("Could not queue submit_invoice(%s); the recovery job will retry", invoice_id)


def schedule_submission(invoice_id: int, countdown: float = 0) -> None:
    """Queue the submit task once the current transaction has committed (or now, outside a transaction)."""
    transaction.on_commit(lambda: enqueue_submission(invoice_id, countdown))


def rate_limit_wait(organization_id: int) -> int:
    """Per-organization fixed-window limiter (ZATCA calls per minute). Returns 0 if allowed, else seconds to wait."""
    limit = settings.ZATCA_ORG_RATE_LIMIT_PER_MINUTE
    if limit <= 0:
        return 0
    now = time.time()
    key = f"zatca-rate:{organization_id}:{int(now // 60)}"
    cache.add(key, 0, 120)
    if cache.incr(key) <= limit:
        return 0
    return int(60 - now % 60) + random.randint(1, 5)


# --- API-facing helpers ----------------------------------------------------------------------------


def request_submission(invoice: Invoice) -> Invoice:
    """Mark a signed invoice as wanted by ZATCA and queue it. Idempotent; never re-signs or rebuilds."""
    with transaction.atomic():
        locked = Invoice.objects.select_for_update(of=("self",)).get(pk=invoice.pk)
        if locked.status in (Status.CLEARED, Status.REPORTED, Status.REJECTED):
            return locked
        if locked.status == Status.ERROR:
            raise SubmissionError("invoice_in_error", status=locked.status)
        if locked.status not in (Status.SIGNED, Status.SUBMITTING) or not locked.xml_signed:
            raise SubmissionError("invoice_not_submittable", status=locked.status)
        if locked.submit_requested_at is None or locked.submit_disabled:
            locked.submit_requested_at = locked.submit_requested_at or _now()
            locked.submit_disabled = False  # an explicit request overrides an earlier opt-out
            locked.save(update_fields=["submit_requested_at", "submit_disabled", "updated_at"])
        schedule_submission(locked.pk)
    return locked


def retry_invoice(invoice: Invoice) -> Invoice:
    """Re-open an invoice that ended in `error` (retries exhausted / unexpected answer). The stored signed XML is
    resent unchanged. A `rejected` invoice cannot be retried: ZATCA judged its content; issue a corrected document."""
    with transaction.atomic():
        locked = Invoice.objects.select_for_update(of=("self",)).get(pk=invoice.pk)
        if locked.status != Status.ERROR:
            raise SubmissionError("invoice_not_retryable", status=locked.status)
        if locked.egs_unit.queue_paused:
            raise SubmissionError("queue_paused")
        locked.status = Status.SUBMITTING  # the outcome of the last attempt is still unknown
        locked.attempt_count = 0
        locked.next_retry_at = None
        locked.lease_until = None
        locked.submit_requested_at = locked.submit_requested_at or _now()
        locked.submit_disabled = False
        locked.save(
            update_fields=["status", "attempt_count", "next_retry_at", "lease_until", "submit_requested_at", "submit_disabled", "updated_at"]
        )
        schedule_submission(locked.pk)
    return locked


def resume_unit_queue(unit: EGSUnit) -> EGSUnit:
    """Un-pause a unit's queue (after its credentials were fixed) and re-queue everything that waited."""
    unit.credentials_need_attention = False
    unit.queue_paused_at = None
    unit.queue_pause_reason = ""
    unit.save(update_fields=["credentials_need_attention", "queue_paused_at", "queue_pause_reason", "updated_at"])
    waiting = Invoice.objects.filter(
        egs_unit=unit, status__in=[Status.SIGNED, Status.SUBMITTING], submit_disabled=False
    ).values_list("pk", flat=True)
    for invoice_id in waiting:
        schedule_submission(invoice_id)
    return unit


# --- The attempt ---------------------------------------------------------------------------------


@dataclass
class Claim:
    invoice_id: int
    submission_id: int
    previous_status: str
    endpoint: str
    token: str
    secret: str
    invoice_hash: str
    uuid: str
    invoice_b64: str
    organization_id: int
    egs_unit_id: int


def submit_invoice(invoice_id: int, *, client: ZatcaClient | None = None) -> dict:
    """Run one submission attempt for an invoice. Safe to call from any number of workers at the same time and
    safe to call repeatedly: it returns ``{"result": <reason>}`` without doing anything when the invoice is not due."""
    claim = _claim(invoice_id)
    if isinstance(claim, dict):
        return claim

    invoice = Invoice.objects.select_related("organization").get(pk=invoice_id)
    zatca = client or ZatcaClient(invoice.organization)
    responses: list[tuple[Claim, SubmissionResponse | None, Exception | None]] = []
    current = claim
    for _ in range(2):  # at most: clearance -> 303 -> reporting
        response, error = _send(zatca, current)
        responses.append((current, response, error))
        if response is not None and response.outcome == "clearance_disabled" and current.endpoint == "clearance":
            _finish_clearance_disabled(current, response)
            current = _continue_as_reporting(current)
            continue
        break
    claim_, response, error = responses[-1]
    return _finish(claim_, response, error)


def _claim(invoice_id: int):
    """Step 1. Returns a Claim, or a ``{"result": reason}`` dict when there is nothing to do."""
    try:
        with transaction.atomic():
            try:
                invoice = (
                    Invoice.objects.select_for_update(nowait=True, of=("self",))
                    .select_related("egs_unit", "organization")
                    .get(pk=invoice_id)
                )
            except Invoice.DoesNotExist:
                return {"result": "not_found"}
            now = _now()
            unit = invoice.egs_unit
            if invoice.status not in (Status.SIGNED, Status.SUBMITTING):
                return {"result": "not_submittable", "status": invoice.status}
            if invoice.submit_disabled:  # the client opted out; only an explicit /submit/ lifts it
                return {"result": "submit_disabled"}
            if not invoice.xml_signed or not invoice.invoice_hash:
                return {"result": "not_signed"}
            if unit.queue_paused:
                return {"result": "unit_paused"}
            if invoice.lease_until and invoice.lease_until > now:
                return {"result": "leased"}
            if invoice.next_retry_at and invoice.next_retry_at > now:
                return {"result": "not_due", "retry_at": invoice.next_retry_at.isoformat()}
            if not unit.production_csid_token:
                _pause_unit(unit, "no production CSID")
                return {"result": "unit_paused"}
            wait = rate_limit_wait(invoice.organization_id)
            if wait:
                return {"result": "rate_limited", "wait": wait}

            endpoint = invoice.submission_endpoint or ("clearance" if invoice.invoice_type == "standard" else "reporting")
            previous_status = invoice.status
            invoice.status = Status.SUBMITTING
            invoice.submission_endpoint = endpoint
            invoice.attempt_count += 1
            invoice.lease_until = now + timedelta(seconds=settings.ZATCA_SUBMIT_LEASE_SECONDS)
            invoice.save(update_fields=["status", "submission_endpoint", "attempt_count", "lease_until", "updated_at"])
            number = (invoice.submissions.aggregate(m=Max("attempt_number"))["m"] or 0) + 1
            submission = Submission.objects.create(
                invoice=invoice,
                attempt_number=number,
                endpoint=endpoint,
                outcome="in_flight",
                request_body={"invoiceHash": invoice.invoice_hash, "uuid": str(invoice.uuid), "bytes": len(invoice.xml_signed.encode("utf-8"))},
            )
            return Claim(
                invoice_id=invoice.pk,
                submission_id=submission.pk,
                previous_status=previous_status,
                endpoint=endpoint,
                token=unit.production_csid_token,
                secret=unit.production_csid_secret,
                invoice_hash=invoice.invoice_hash,
                uuid=str(invoice.uuid),
                invoice_b64=base64.b64encode(invoice.xml_signed.encode("utf-8")).decode("ascii"),
                organization_id=invoice.organization_id,
                egs_unit_id=unit.pk,
            )
    except OperationalError:  # another worker holds the row lock right now
        return {"result": "locked"}


def _send(zatca: ZatcaClient, claim: Claim):
    """Step 2. Never raises: returns (response, None) or (None, exception)."""
    method = zatca.clear_invoice if claim.endpoint == "clearance" else zatca.report_invoice
    try:
        return method(claim.token, claim.secret, invoice_hash=claim.invoice_hash, uuid=claim.uuid, invoice_b64=claim.invoice_b64), None
    except ZatcaUnavailableError as exc:
        return None, exc
    except Exception as exc:  # noqa: BLE001 - a bug must not strand the invoice with a held lease
        logger.exception("Unexpected error while submitting invoice %s", claim.invoice_id)
        return None, exc


def _record(claim: Claim, response: SubmissionResponse | None, error: Exception | None, outcome: str) -> None:
    """Update this attempt's Submission row (redacted: ZatcaCall already stripped secrets)."""
    call = (response.call if response else getattr(error, "call", None))
    Submission.objects.filter(pk=claim.submission_id).update(
        outcome=outcome,
        response_status_code=response.http_status if response else None,
        response_body=call.response_body if call else None,
        validation_status=response.status if response else "",
        warnings=response.warnings if response else [],
        errors=response.errors if response else [],
        error_message=(f"{type(error).__name__}: {error}"[:500] if error else ""),
        duration_ms=response.duration_ms if response else None,
        request_body={**(call.request_summary if call else {}), "invoiceHash": claim.invoice_hash, "uuid": claim.uuid},
    )


def _finish_clearance_disabled(claim: Claim, response: SubmissionResponse) -> None:
    """303: ZATCA says clearance is off. Remember to report this invoice instead (same signed XML)."""
    with transaction.atomic():
        _record(claim, response, None, "clearance_disabled")
        Invoice.objects.filter(pk=claim.invoice_id).update(submission_endpoint="reporting", updated_at=_now())
    logger.info("Invoice %s: ZATCA answered 303 (clearance disabled); reporting it instead", claim.invoice_id)


def _continue_as_reporting(claim: Claim) -> Claim:
    with transaction.atomic():
        invoice = Invoice.objects.select_for_update(of=("self",)).get(pk=claim.invoice_id)
        number = (invoice.submissions.aggregate(m=Max("attempt_number"))["m"] or 0) + 1
        submission = Submission.objects.create(
            invoice=invoice,
            attempt_number=number,
            endpoint="reporting",
            outcome="in_flight",
            request_body={"invoiceHash": claim.invoice_hash, "uuid": claim.uuid},
        )
    return Claim(**{**claim.__dict__, "submission_id": submission.pk, "endpoint": "reporting"})


def _pause_unit(unit: EGSUnit, reason: str) -> None:
    unit.credentials_need_attention = True
    unit.queue_paused_at = _now()
    unit.queue_pause_reason = reason[:255]
    unit.save(update_fields=["credentials_need_attention", "queue_paused_at", "queue_pause_reason", "updated_at"])
    logger.error("EGS unit %s: submission queue paused (%s)", unit.pk, reason)


def _finish(claim: Claim, response: SubmissionResponse | None, error: Exception | None) -> dict:
    """Step 3: write the outcome."""
    with transaction.atomic():
        invoice = Invoice.objects.select_for_update(of=("self",)).select_related("egs_unit").get(pk=claim.invoice_id)
        now = _now()
        invoice.lease_until = None
        fields = ["lease_until", "updated_at"]

        def save(*names):
            invoice.save(update_fields=list({*fields, *names}))

        if invoice.status in (Status.CLEARED, Status.REPORTED, Status.REJECTED):
            # Someone else (a parallel worker after our lease expired) already settled it; just keep our log.
            _record(claim, response, error, response.outcome if response else "failed")
            save()
            return {"result": "already_settled", "status": invoice.status}

        # --- transport failure / timeout / bug: outcome unknown --------------------------------
        if response is None:
            _record(claim, response, error, "retry")
            return _schedule_retry(invoice, save, error_code="zatca_unavailable", detail=type(error).__name__)

        outcome = response.outcome

        if outcome in ("accepted", "duplicate"):
            _record(claim, response, None, outcome)
            _apply_success(invoice, response, now)
            save(*_SUCCESS_FIELDS)
            webhooks.emit(invoice, "invoice.cleared" if invoice.status == Status.CLEARED else "invoice.reported")
            logger.info("Invoice %s %s (%s)", invoice.uuid, invoice.status, outcome)
            return {"result": invoice.status, "duplicate": outcome == "duplicate"}

        if outcome == "rejected":
            _record(claim, response, None, "rejected")
            invoice.status = Status.REJECTED
            invoice.zatca_status = response.status or "ERROR"
            invoice.zatca_warnings, invoice.zatca_errors = response.warnings, response.errors
            invoice.next_retry_at = None
            invoice.last_error = None
            save("status", "zatca_status", "zatca_warnings", "zatca_errors", "next_retry_at", "last_error")
            webhooks.emit(invoice, "invoice.rejected")
            logger.warning("Invoice %s rejected by ZATCA: %s", invoice.uuid, [e.get("code") for e in response.errors])
            return {"result": "rejected"}

        if outcome == "unauthorized":
            # ZATCA refused our credentials, so it did NOT process the request: no retry is burnt.
            _record(claim, response, None, "unauthorized")
            _pause_unit(invoice.egs_unit, f"ZATCA answered {response.http_status}: credentials not accepted")
            invoice.status = claim.previous_status
            invoice.attempt_count = max(0, invoice.attempt_count - 1)
            invoice.last_error = bilingual("zatca_unauthorized", detail=f"HTTP {response.http_status}")
            save("status", "attempt_count", "last_error")
            return {"result": "unit_paused"}

        if outcome == "rate_limited":
            _record(claim, response, None, "rate_limited")
            invoice.status = claim.previous_status
            invoice.attempt_count = max(0, invoice.attempt_count - 1)
            wait = max(response.retry_after or 0, 60)
            invoice.next_retry_at = now + timedelta(seconds=wait)
            save("status", "attempt_count", "next_retry_at")
            schedule_submission(invoice.pk, wait)
            return {"result": "rate_limited", "wait": wait}

        if outcome == "server_error":
            _record(claim, response, None, "retry")
            return _schedule_retry(invoice, save, error_code="zatca_unavailable", detail=f"HTTP {response.http_status}")

        # Anything else (404, 405, 303 on reporting, ...): ZATCA answered in a way we do not understand.
        _record(claim, response, None, "failed")
        invoice.status = Status.ERROR
        invoice.last_error = bilingual("submission_unexpected_response", detail=f"HTTP {response.http_status}")
        invoice.next_retry_at = None
        save("status", "last_error", "next_retry_at")
        webhooks.emit(invoice, "invoice.error")
        logger.error("Invoice %s: unexpected ZATCA answer %s", invoice.uuid, response.http_status)
        return {"result": "error", "reason": "unexpected_response"}


_SUCCESS_FIELDS = (
    "status", "zatca_status", "zatca_warnings", "zatca_errors", "submitted_at", "next_retry_at", "last_error",
    "accepted_as_duplicate", "cleared_xml", "cleared_qr_code",
)


def _apply_success(invoice: Invoice, response: SubmissionResponse, now) -> None:
    endpoint = response.endpoint
    invoice.status = Status.CLEARED if endpoint == "clearance" else Status.REPORTED
    invoice.zatca_status = response.status or ("PASS" if not response.warnings else "WARNING")
    if response.outcome == "accepted":  # a duplicate answer carries no validation of ours: keep what we stored
        invoice.zatca_warnings, invoice.zatca_errors = response.warnings, []
    invoice.accepted_as_duplicate = response.outcome == "duplicate"
    invoice.submitted_at = invoice.submitted_at or now
    invoice.next_retry_at = None
    invoice.last_error = None
    if response.cleared_invoice_b64 and not invoice.cleared_xml:
        # ZATCA re-stamps the invoice on every call (new SigningTime / signature). The first copy we stored may already
        # be with the buyer, so it is never overwritten; a repeat only fills it in when we never received one.
        invoice.cleared_xml, invoice.cleared_qr_code = decode_cleared_invoice(response.cleared_invoice_b64)
    elif endpoint == "clearance" and not invoice.cleared_xml:
        logger.warning(
            "Invoice %s: ZATCA says it already cleared this invoice but did not return the cleared XML again.", invoice.uuid
        )


def decode_cleared_invoice(cleared_b64: str) -> tuple[str, str]:
    """(cleared XML text, ZATCA's QR) from the `clearedInvoice` field. The QR is ZATCA's own, not ours."""
    xml = base64.b64decode(cleared_b64).decode("utf-8")
    qr = ""
    try:
        root = zatca_signing.parse_xml(xml)
        nodes = root.xpath(
            "//cac:AdditionalDocumentReference[cbc:ID='QR']/cac:Attachment/cbc:EmbeddedDocumentBinaryObject", namespaces=zatca_signing.NS
        )
        qr = (nodes[0].text or "").strip() if nodes else ""
    except Exception:  # noqa: BLE001 - keep the XML even if we cannot read the QR out of it
        logger.exception("Could not read the QR out of the cleared XML")
    return xml, qr


def _schedule_retry(invoice: Invoice, save, *, error_code: str, detail: str) -> dict:
    """Outcome unknown (timeout / network / 5xx): keep `submitting` and retry the SAME payload later, or give up."""
    now = _now()
    if invoice.attempt_count >= settings.ZATCA_SUBMIT_MAX_ATTEMPTS:
        invoice.status = Status.ERROR
        invoice.next_retry_at = None
        invoice.last_error = bilingual("submission_retries_exhausted", attempts=invoice.attempt_count, detail=detail)
        save("status", "next_retry_at", "last_error")
        webhooks.emit(invoice, "invoice.error")
        logger.error("Invoice %s: giving up after %s attempts (%s)", invoice.uuid, invoice.attempt_count, detail)
        return {"result": "error", "reason": "retries_exhausted", "attempts": invoice.attempt_count}
    delay = retry_delay(invoice.attempt_count)
    invoice.status = Status.SUBMITTING
    invoice.next_retry_at = now + timedelta(seconds=delay)
    invoice.last_error = bilingual(error_code, detail=detail)
    save("status", "next_retry_at", "last_error")
    schedule_submission(invoice.pk, delay)
    logger.warning("Invoice %s: attempt %s failed (%s); retrying in %ss", invoice.uuid, invoice.attempt_count, detail, int(delay))
    return {"result": "retry", "delay": delay, "attempts": invoice.attempt_count}
