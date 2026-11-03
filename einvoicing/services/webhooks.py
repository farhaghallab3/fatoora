"""Webhooks: tell the client's system what happened to an invoice.

- ``emit(invoice, event)`` records one WebhookDelivery per subscribed endpoint (inside the caller's transaction, so a
  rolled-back change sends nothing) and queues the delivery after commit. It never raises: a broken webhook setup
  must not change an invoice.
- ``deliver(delivery_id)`` POSTs the JSON with ``X-Fatoora-Signature: sha256=<hex HMAC-SHA256 of the raw body>``,
  ``X-Fatoora-Event`` and ``X-Fatoora-Delivery``; retries with backoff (settings.WEBHOOK_BACKOFF) up to
  settings.WEBHOOK_MAX_ATTEMPTS. Delivery results live only on the WebhookDelivery row.
"""
import hashlib
import hmac
import ipaddress
import json
import logging
import secrets
import socket
from datetime import timedelta
from urllib.parse import urlparse

import httpx
from django.conf import settings
from django.db import OperationalError, transaction
from django.utils import timezone

from ..models import Invoice, WebhookDelivery, WebhookEndpoint

logger = logging.getLogger(__name__)

SIGNATURE_HEADER = "X-Fatoora-Signature"
EVENT_HEADER = "X-Fatoora-Event"
DELIVERY_HEADER = "X-Fatoora-Delivery"
TEST_EVENT = "webhook.test"
EVENTS = tuple(WebhookEndpoint.EVENT_CHOICES)


class WebhookURLError(ValueError):
    pass


# --- Helpers -------------------------------------------------------------------------------------


def generate_secret() -> str:
    return "whsec_" + secrets.token_urlsafe(32)


def serialize_payload(payload: dict) -> bytes:
    """The exact bytes that are signed and sent (stable key order, UTF-8, no spaces)."""
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def sign(secret: str, body: bytes) -> str:
    return "sha256=" + hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()


def validate_url(url: str) -> str:
    """http(s) only; refuse hosts that resolve to private / loopback / link-local addresses (SSRF), unless
    settings.WEBHOOK_ALLOW_PRIVATE_URLS (development)."""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise WebhookURLError("The webhook URL must be an http(s) URL.")
    if parsed.scheme == "http" and not settings.WEBHOOK_ALLOW_PRIVATE_URLS:
        raise WebhookURLError("The webhook URL must use https.")
    if settings.WEBHOOK_ALLOW_PRIVATE_URLS:
        return url
    try:
        addresses = {info[4][0] for info in socket.getaddrinfo(parsed.hostname, parsed.port or 443, proto=socket.IPPROTO_TCP)}
    except socket.gaierror as exc:
        raise WebhookURLError("The webhook host cannot be resolved.") from exc
    for address in addresses:
        ip = ipaddress.ip_address(address)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
            raise WebhookURLError("The webhook URL must not point to a private or local address.")
    return url


def invoice_payload(invoice: Invoice, event: str, extra: dict | None = None) -> dict:
    data = {
        "uuid": str(invoice.uuid),
        "external_id": invoice.external_id,
        "invoice_number": invoice.invoice_number,
        "invoice_type": invoice.invoice_type,
        "document_type": invoice.document_type,
        "status": invoice.status,
        "icv": invoice.icv,
        "invoice_hash": invoice.invoice_hash,
        "qr_code": invoice.qr_code,
        "cleared_qr_code": invoice.cleared_qr_code,
        "zatca_status": invoice.zatca_status,
        "zatca_warnings": invoice.zatca_warnings,
        "zatca_errors": invoice.zatca_errors,
        "accepted_as_duplicate": invoice.accepted_as_duplicate,
        "signed_at": invoice.signed_at.isoformat() if invoice.signed_at else None,
        "submitted_at": invoice.submitted_at.isoformat() if invoice.submitted_at else None,
        "last_error": invoice.last_error,
        "xml_url": f"/api/v1/invoices/{invoice.uuid}/xml/" if invoice.xml_signed else None,
        "cleared_xml_url": f"/api/v1/invoices/{invoice.uuid}/cleared-xml/" if invoice.cleared_xml else None,
        **(extra or {}),
    }
    return {"event": event, "created_at": timezone.now().isoformat(), "data": {"invoice": data}}


# --- Emitting ------------------------------------------------------------------------------------


def emit(invoice: Invoice, event: str, extra: dict | None = None) -> list[int]:
    """Create a delivery for every active endpoint of the invoice's organization that wants `event`."""
    created: list[int] = []
    try:
        with transaction.atomic():  # savepoint: a failure here must not poison the caller's transaction
            endpoints = WebhookEndpoint.objects.filter(organization_id=invoice.organization_id, is_active=True)
            payload = None
            for endpoint in endpoints:
                if not endpoint.wants(event):
                    continue
                payload = payload or invoice_payload(invoice, event, extra)
                delivery = WebhookDelivery.objects.create(endpoint=endpoint, invoice=invoice, event=event, payload=payload)
                created.append(delivery.pk)
        for delivery_id in created:
            transaction.on_commit(lambda delivery_id=delivery_id: enqueue_delivery(delivery_id))
    except Exception:  # noqa: BLE001 - webhooks never affect the invoice
        logger.exception("Could not record webhook deliveries for %s (%s)", invoice.uuid, event)
        return []
    return created


def emit_organization_event(organization, event: str, data: dict) -> list[int]:
    """Like emit(), for events that belong to the organization rather than to one invoice (usage.threshold)."""
    created: list[int] = []
    try:
        with transaction.atomic():
            payload = {"event": event, "created_at": timezone.now().isoformat(), "data": data}
            for endpoint in WebhookEndpoint.objects.filter(organization=organization, is_active=True):
                if endpoint.wants(event):
                    created.append(WebhookDelivery.objects.create(endpoint=endpoint, event=event, payload=payload).pk)
        for delivery_id in created:
            transaction.on_commit(lambda delivery_id=delivery_id: enqueue_delivery(delivery_id))
    except Exception:  # noqa: BLE001 - webhooks never affect the caller
        logger.exception("Could not record webhook deliveries for organization %s (%s)", organization.pk, event)
        return []
    return created


def enqueue_delivery(delivery_id: int, countdown: float = 0) -> None:
    from .. import tasks

    try:
        tasks.deliver_webhook.apply_async(args=[delivery_id], countdown=max(0, int(countdown)))
    except Exception:  # noqa: BLE001
        logger.exception("Could not queue webhook delivery %s", delivery_id)


# --- Delivering ----------------------------------------------------------------------------------


def retry_delay(attempt_count: int) -> int:
    schedule = settings.WEBHOOK_BACKOFF
    return schedule[min(max(attempt_count, 1) - 1, len(schedule) - 1)]


def deliver(delivery_id: int, *, http_client: httpx.Client | None = None, schedule: bool = True) -> dict:
    """One delivery attempt. Returns {"result": "success" | "retry" | "failed" | "skipped", ...}. Never raises."""
    try:
        with transaction.atomic():
            try:
                delivery = (
                    WebhookDelivery.objects.select_for_update(nowait=True, of=("self",))
                    .select_related("endpoint")
                    .get(pk=delivery_id)
                )
            except WebhookDelivery.DoesNotExist:
                return {"result": "skipped", "reason": "not_found"}
            except OperationalError:
                return {"result": "skipped", "reason": "locked"}
            if delivery.status != WebhookDelivery.Status.PENDING:
                return {"result": "skipped", "reason": delivery.status}
            return _attempt(delivery, http_client, schedule)
    except Exception:  # noqa: BLE001
        logger.exception("Webhook delivery %s crashed", delivery_id)
        return {"result": "failed", "reason": "internal_error"}


def _attempt(delivery: WebhookDelivery, http_client, schedule: bool) -> dict:
    endpoint = delivery.endpoint
    body = serialize_payload(delivery.payload)
    headers = {
        "Content-Type": "application/json",
        "User-Agent": "FatooraConnect-Webhooks/1.0",
        SIGNATURE_HEADER: sign(endpoint.secret, body),
        EVENT_HEADER: delivery.event,
        DELIVERY_HEADER: str(delivery.pk),
    }
    delivery.attempt_count += 1
    status_code, response_text, error = None, "", ""
    try:
        validate_url(endpoint.url)
        if http_client is not None:
            response = http_client.post(endpoint.url, content=body, headers=headers, timeout=settings.WEBHOOK_TIMEOUT)
        else:
            with httpx.Client(timeout=settings.WEBHOOK_TIMEOUT, follow_redirects=False) as client:
                response = client.post(endpoint.url, content=body, headers=headers)
        status_code, response_text = response.status_code, response.text[:1000]
        ok = 200 <= status_code < 300
        if not ok:
            error = f"HTTP {status_code}"
    except WebhookURLError as exc:
        ok, error = False, str(exc)
    except httpx.HTTPError as exc:
        ok, error = False, f"{type(exc).__name__}"

    delivery.response_status_code, delivery.response_body, delivery.error = status_code, response_text, error
    if ok:
        delivery.status = WebhookDelivery.Status.SUCCESS
        delivery.delivered_at = timezone.now()
        delivery.next_attempt_at = None
        delivery.save()
        return {"result": "success", "status_code": status_code}
    if delivery.attempt_count >= settings.WEBHOOK_MAX_ATTEMPTS:
        delivery.status = WebhookDelivery.Status.FAILED
        delivery.next_attempt_at = None
        delivery.save()
        logger.warning("Webhook delivery %s to %s failed for good (%s)", delivery.pk, endpoint.url, error)
        return {"result": "failed", "error": error}
    delay = retry_delay(delivery.attempt_count)
    delivery.next_attempt_at = timezone.now() + timedelta(seconds=delay)
    delivery.save()
    if schedule:
        transaction.on_commit(lambda: enqueue_delivery(delivery.pk, delay))
    return {"result": "retry", "delay": delay, "error": error}


def send_test(endpoint: WebhookEndpoint) -> WebhookDelivery:
    """Deliver a `webhook.test` event right now (one attempt, no retries) and return the delivery log."""
    payload = {
        "event": TEST_EVENT,
        "created_at": timezone.now().isoformat(),
        "data": {"message": "This is a test event from Fatoora Connect.", "endpoint_id": endpoint.pk},
    }
    delivery = WebhookDelivery.objects.create(endpoint=endpoint, event=TEST_EVENT, payload=payload)
    deliver(delivery.pk, schedule=False)
    delivery.refresh_from_db()
    if delivery.status == WebhookDelivery.Status.PENDING:  # a test is never retried: report it as failed
        delivery.status = WebhookDelivery.Status.FAILED
        delivery.next_attempt_at = None
        delivery.save(update_fields=["status", "next_attempt_at"])
    return delivery
