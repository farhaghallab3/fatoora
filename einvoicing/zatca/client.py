"""HTTP client for ZATCA's Fatoora e-invoicing APIs (httpx).

Rules:
- Common headers: Accept-Version: V2, Accept-Language: en, Content-Type/Accept: application/json.
- Retries only on network errors and 5xx (exponential backoff). 4xx is never retried.
- Nothing secret (private keys, CSID secrets, tokens, OTPs, Authorization) is ever logged.
  Each call returns/raises a `ZatcaCall` with a redacted request summary and response body
  that callers can store (e.g. OnboardingLog).

Phase 2 implements the Compliance CSID request; Phase 3 adds the compliance invoice check and the
Production CSID. Reporting and clearance are stubs for Phase 4; all endpoints share `_post()`.
"""
import base64
import json
import logging
import time
from dataclasses import dataclass, field

import httpx
from django.conf import settings

from .environments import ZatcaEnvironment, for_organization
from .exceptions import ZatcaAPIError, ZatcaInvalidResponseError, ZatcaUnavailableError
from .redaction import redact

logger = logging.getLogger(__name__)

COMMON_HEADERS = {
    "Accept": "application/json",
    "Accept-Version": "V2",
    "Accept-Language": "en",
    "Content-Type": "application/json",
}

# ZATCA errorCategory -> our catalog code (core/errors.py)
ERROR_CODE_MAP = {
    "invalid-otp": "zatca_invalid_otp",
    "invalid-csr": "zatca_invalid_csr",
}


@dataclass
class ZatcaCall:
    """What happened on the wire, safe to store: secrets are redacted."""

    endpoint: str
    url: str
    request_summary: dict
    status_code: int | None = None
    response_body: dict | list | str | None = None
    attempts: int = 0


@dataclass
class ComplianceCSIDResult:
    request_id: str
    binary_security_token: str  # secret-ish: store encrypted, never log
    secret: str  # secret: store encrypted, never log
    disposition_message: str = ""
    call: ZatcaCall | None = field(default=None, repr=False)

    def __repr__(self):  # never print secrets by accident
        return f"ComplianceCSIDResult(request_id={self.request_id!r}, disposition_message={self.disposition_message!r})"


ProductionCSIDResult = ComplianceCSIDResult  # same response shape as /compliance


# Outcomes of a clearance / reporting call (SubmissionResponse.outcome). The caller decides what to do:
#   accepted            200 / 202 - passed (202 = accepted with warnings)
#   duplicate           409 (or a 400 that says the invoice already exists) - ZATCA already has it
#   rejected            400 - the invoice itself is wrong; never retried
#   unauthorized        401 / 403 - our credentials are not accepted; retrying cannot help
#   clearance_disabled  303 - clearance is switched off for this taxpayer: report instead
#   rate_limited        429 - retry later
#   server_error        5xx - outcome unknown, retry the same payload
#   unexpected          any other status - not retried
OUTCOMES = ("accepted", "duplicate", "rejected", "unauthorized", "clearance_disabled", "rate_limited", "server_error", "unexpected")
DUPLICATE_MARKERS = ("duplicate", "already reported", "already cleared", "already been reported", "already been cleared", "already exist")


@dataclass
class SubmissionResponse:
    """What ZATCA answered to one clearance / reporting call (one attempt, never retried by the client)."""

    endpoint: str  # "clearance" | "reporting"
    http_status: int
    outcome: str
    status: str = ""  # validationResults.status: PASS | WARNING | ERROR
    infos: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    errors: list = field(default_factory=list)
    reporting_status: str = ""
    clearance_status: str = ""
    cleared_invoice_b64: str = ""
    retry_after: int | None = None
    duration_ms: int | None = None
    call: ZatcaCall | None = field(default=None, repr=False)

    @property
    def success(self) -> bool:
        return self.outcome in ("accepted", "duplicate")


@dataclass
class ComplianceCheckResult:
    """Answer of POST /compliance/invoices. `passed` is true for PASS and WARNING."""

    status: str  # validationResults.status: PASS | WARNING | ERROR
    http_status: int | None
    reporting_status: str = ""
    clearance_status: str = ""
    infos: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    errors: list = field(default_factory=list)
    call: ZatcaCall | None = field(default=None, repr=False)

    @property
    def passed(self) -> bool:
        return self.status.upper() in ("PASS", "WARNING")


class ZatcaClient:
    def __init__(self, organization=None, *, environment: ZatcaEnvironment | None = None, http_client=None, sleep=None):
        if environment is None:
            if organization is None:
                raise ValueError("Pass an organization or an environment.")
            environment = for_organization(organization)
        self.environment = environment
        self._http = http_client
        self._sleep = sleep or time.sleep
        self.max_retries = settings.ZATCA_MAX_RETRIES
        self.backoff = settings.ZATCA_RETRY_BACKOFF
        self.timeout = httpx.Timeout(settings.ZATCA_TIMEOUT, connect=settings.ZATCA_CONNECT_TIMEOUT)

    # --- Phase 2 --------------------------------------------------------------------------------

    def request_compliance_csid(self, csr_pem: str, otp: str) -> ComplianceCSIDResult:
        """POST {base}/compliance — exchange a CSR + portal OTP for a Compliance CSID.

        Body: {"csr": base64(CSR PEM)}; header OTP: <6 digits>.
        Returns requestID, binarySecurityToken (base64 of base64 DER certificate) and secret.
        """
        body = {"csr": base64.b64encode(csr_pem.encode("ascii")).decode("ascii")}
        data, call = self._post("compliance", body, extra_headers={"OTP": otp})
        try:
            result = ComplianceCSIDResult(
                request_id=str(data["requestID"]),
                binary_security_token=data["binarySecurityToken"],
                secret=data["secret"],
                disposition_message=str(data.get("dispositionMessage") or ""),
                call=call,
            )
        except (KeyError, TypeError) as exc:
            raise ZatcaInvalidResponseError(
                "Compliance CSID response is missing requestID, binarySecurityToken or secret.",
                status_code=call.status_code,
                body=call.response_body,
            ) from exc
        if not (result.request_id and result.binary_security_token and result.secret):
            raise ZatcaInvalidResponseError(
                "Compliance CSID response has empty fields.", status_code=call.status_code, body=call.response_body
            )
        return result

    # --- Phase 3 --------------------------------------------------------------------------------

    def compliance_check_invoice(
        self, token: str, secret: str, *, invoice_hash: str, uuid: str, invoice_b64: str
    ) -> ComplianceCheckResult:
        """POST {base}/compliance/invoices — submit a signed sample invoice with the Compliance CSID.

        Auth: Basic base64(binarySecurityToken:secret) of the *compliance* CSID (see `basic_auth`).
        Body: {"invoiceHash": <base64 SHA-256 of canonical XML>, "uuid": <invoice UUID>,
               "invoice": <base64 signed XML>}
        ZATCA requires one passing sample per document type the EGS will issue
        (standard/simplified x invoice/credit/debit) before a Production CSID is granted.

        ZATCA answers 200 (PASS) / 202 (WARNING) with validationResults, or 400 with the same block
        and status ERROR. A 400 that carries validationResults is *returned* (passed=False), because
        the errors are the useful part; any other failure (401, 5xx, no validationResults) raises.
        """
        body = {"invoiceHash": invoice_hash, "uuid": uuid, "invoice": invoice_b64}
        try:
            data, call = self._post("compliance/invoices", body, auth=(token, secret))
        except ZatcaAPIError as exc:
            if isinstance(exc.body, dict) and isinstance(exc.body.get("validationResults"), dict):
                return self._check_result(exc.body, exc.status_code, exc.call)
            raise
        return self._check_result(data, call.status_code, call)

    @staticmethod
    def _check_result(data: dict, status_code: int | None, call: ZatcaCall | None) -> ComplianceCheckResult:
        results = data.get("validationResults")
        if not isinstance(results, dict):
            raise ZatcaInvalidResponseError(
                "Compliance check response has no validationResults.", status_code=status_code, body=data
            ).with_call(call)
        return ComplianceCheckResult(
            status=str(results.get("status") or ""),
            http_status=status_code,
            reporting_status=str(data.get("reportingStatus") or ""),
            clearance_status=str(data.get("clearanceStatus") or ""),
            infos=list(results.get("infoMessages") or []),
            warnings=list(results.get("warningMessages") or []),
            errors=list(results.get("errorMessages") or []),
            call=call,
        )

    def request_production_csid(self, token: str, secret: str, *, compliance_request_id: str) -> ProductionCSIDResult:
        """POST {base}/production/csids — exchange a compliance requestID for a Production CSID.

        Auth: Basic (compliance CSID token:secret). Body: {"compliance_request_id": "<requestID>"}.
        Response has the same shape as /compliance (requestID, binarySecurityToken, secret).
        Renewal is PATCH /production/csids with an OTP header and {"csr": ...} (not implemented).
        """
        body = {"compliance_request_id": str(compliance_request_id)}
        data, call = self._post("production/csids", body, auth=(token, secret))
        try:
            result = ProductionCSIDResult(
                request_id=str(data["requestID"]),
                binary_security_token=data["binarySecurityToken"],
                secret=data["secret"],
                disposition_message=str(data.get("dispositionMessage") or ""),
                call=call,
            )
        except (KeyError, TypeError) as exc:
            raise ZatcaInvalidResponseError(
                "Production CSID response is missing requestID, binarySecurityToken or secret.",
                status_code=call.status_code,
                body=call.response_body,
            ).with_call(call) from exc
        if not (result.request_id and result.binary_security_token and result.secret):
            raise ZatcaInvalidResponseError(
                "Production CSID response has empty fields.", status_code=call.status_code, body=call.response_body
            ).with_call(call)
        return result

    # --- Phase 4: clearance and reporting --------------------------------------------------------

    def report_invoice(self, token: str, secret: str, *, invoice_hash: str, uuid: str, invoice_b64: str) -> SubmissionResponse:
        """POST {base}/invoices/reporting/single with `Clearance-Status: 0` - report a signed invoice
        (simplified invoices: within 24 h). Auth: Basic (the *production* CSID).
        Body: {"invoiceHash", "uuid", "invoice": base64(signed XML)}.
        """
        return self._submit("invoices/reporting/single", "reporting", "0", token, secret, invoice_hash, uuid, invoice_b64)

    def clear_invoice(self, token: str, secret: str, *, invoice_hash: str, uuid: str, invoice_b64: str) -> SubmissionResponse:
        """POST {base}/invoices/clearance/single with `Clearance-Status: 1` - clear a signed standard (B2B)
        invoice. Same auth and body as reporting. A cleared invoice comes back as `clearedInvoice` (base64 of
        ZATCA's stamped XML, including ZATCA's own QR); that is what the buyer must receive.
        HTTP 303 means clearance is switched off for this taxpayer: the caller must report instead.
        """
        return self._submit("invoices/clearance/single", "clearance", "1", token, secret, invoice_hash, uuid, invoice_b64)

    def _submit(self, path, endpoint, clearance_status, token, secret, invoice_hash, uuid, invoice_b64) -> SubmissionResponse:
        """One attempt, no client-side retries (the queue owns retry timing). Transport errors raise
        ZatcaUnavailableError (outcome unknown); every HTTP answer is returned, classified."""
        url = self.environment.url(path)
        body = {"invoiceHash": invoice_hash, "uuid": uuid, "invoice": invoice_b64}
        headers = {
            **COMMON_HEADERS,
            "Clearance-Status": clearance_status,
            "Authorization": self.basic_auth(token, secret),
        }
        call = ZatcaCall(
            endpoint=path,
            url=url,
            request_summary=redact(
                {"method": "POST", "url": url, "environment": self.environment.name, "headers": headers, "body": _summarize_body(body)}
            ),
            attempts=1,
        )
        started = time.monotonic()
        try:
            response = self._send(url, headers, body)
        except httpx.TransportError as exc:  # connect errors, timeouts, dropped connections: outcome UNKNOWN
            logger.warning("ZATCA POST %s failed (%s)", url, type(exc).__name__)
            raise ZatcaUnavailableError(f"Could not complete the request to ZATCA ({type(exc).__name__}).").with_call(call) from exc
        elapsed_ms = int((time.monotonic() - started) * 1000)
        logger.info("ZATCA POST %s -> %s in %sms", url, response.status_code, elapsed_ms)

        parsed = _parse_body(response)
        call.status_code = response.status_code
        call.response_body = redact(_shorten_cleared(parsed))
        return self._classify(endpoint, response, parsed, call, elapsed_ms)

    @staticmethod
    def _classify(endpoint, response, parsed, call, elapsed_ms) -> SubmissionResponse:
        code = response.status_code
        data = parsed if isinstance(parsed, dict) else {}
        results = data.get("validationResults") if isinstance(data.get("validationResults"), dict) else {}
        result = SubmissionResponse(
            endpoint=endpoint,
            http_status=code,
            outcome="unexpected",
            status=str(results.get("status") or ""),
            infos=list(results.get("infoMessages") or []),
            warnings=list(results.get("warningMessages") or []),
            errors=list(results.get("errorMessages") or []),
            reporting_status=str(data.get("reportingStatus") or ""),
            clearance_status=str(data.get("clearanceStatus") or ""),
            cleared_invoice_b64=str(data.get("clearedInvoice") or ""),
            duration_ms=elapsed_ms,
            call=call,
        )
        if not result.errors and code >= 400:  # error shapes without validationResults
            zatca_code, message = extract_error(parsed)
            if zatca_code or message:
                result.errors = [{"type": "ERROR", "code": zatca_code, "category": "", "message": message, "status": "ERROR"}]
        if code in (200, 202):
            failed = result.status.upper() == "ERROR" or result.errors
            result.outcome = "rejected" if failed else "accepted"
        elif code == 303:
            result.outcome = "clearance_disabled"
        elif code == 409 or (code == 400 and _says_duplicate(parsed)):
            result.outcome = "duplicate"
        elif code == 400:
            result.outcome = "rejected"
        elif code in (401, 403):
            result.outcome = "unauthorized"
        elif code == 429:
            result.outcome = "rate_limited"
            try:
                result.retry_after = int(response.headers.get("Retry-After", ""))
            except ValueError:
                result.retry_after = None
        elif code >= 500:
            result.outcome = "server_error"
        return result

    @staticmethod
    def basic_auth(token: str, secret: str) -> str:
        """Authorization header value for authenticated ZATCA calls: Basic base64(token:secret)."""
        return "Basic " + base64.b64encode(f"{token}:{secret}".encode()).decode("ascii")

    # --- Plumbing -------------------------------------------------------------------------------

    def _post(self, path: str, body: dict, *, extra_headers: dict | None = None, auth: tuple[str, str] | None = None):
        url = self.environment.url(path)
        headers = {**COMMON_HEADERS, **(extra_headers or {})}
        if auth is not None:
            headers["Authorization"] = self.basic_auth(*auth)
        call = ZatcaCall(
            endpoint=path,
            url=url,
            request_summary=redact(
                {
                    "method": "POST",
                    "url": url,
                    "environment": self.environment.name,
                    "headers": headers,
                    "body": _summarize_body(body),
                }
            ),
        )

        attempts = 1 + max(0, self.max_retries)
        last_error: str = ""
        for attempt in range(1, attempts + 1):
            call.attempts = attempt
            started = time.monotonic()
            try:
                response = self._send(url, headers, body)
            except httpx.TransportError as exc:  # connect errors, timeouts, protocol errors
                last_error = f"{type(exc).__name__}"
                logger.warning("ZATCA POST %s failed (%s), attempt %s/%s", url, last_error, attempt, attempts)
                if attempt < attempts:
                    self._backoff(attempt)
                    continue
                raise ZatcaUnavailableError(f"Could not reach ZATCA ({last_error}).").with_call(call) from exc

            elapsed_ms = int((time.monotonic() - started) * 1000)
            logger.info("ZATCA POST %s -> %s in %sms (attempt %s)", url, response.status_code, elapsed_ms, attempt)
            call.status_code = response.status_code
            parsed = _parse_body(response)
            call.response_body = redact(parsed)

            if response.status_code >= 500:
                if attempt < attempts:
                    self._backoff(attempt)
                    continue
                raise ZatcaUnavailableError(
                    f"ZATCA returned {response.status_code}.", status_code=response.status_code, body=call.response_body
                ).with_call(call)
            if response.status_code >= 400:
                zatca_code, zatca_message = extract_error(parsed)
                code = ERROR_CODE_MAP.get(zatca_code.lower())
                if code is None:
                    code = "zatca_unauthorized" if response.status_code in (401, 403) else "zatca_rejected"
                raise ZatcaAPIError(
                    response.status_code, zatca_code, zatca_message, call.response_body, code=code
                ).with_call(call)
            if not isinstance(parsed, dict):
                raise ZatcaInvalidResponseError(
                    "ZATCA returned a non-JSON success response.", status_code=response.status_code, body=call.response_body
                ).with_call(call)
            return parsed, call
        raise AssertionError("unreachable")  # pragma: no cover

    def _send(self, url: str, headers: dict, body: dict) -> httpx.Response:
        if self._http is not None:
            return self._http.post(url, headers=headers, json=body, timeout=self.timeout)
        with httpx.Client(timeout=self.timeout, verify=settings.ZATCA_VERIFY_TLS) as client:
            return client.post(url, headers=headers, json=body)

    def _backoff(self, attempt: int) -> None:
        if self.backoff > 0:
            self._sleep(self.backoff * (2 ** (attempt - 1)))


def _summarize_body(body: dict) -> dict:
    """Request bodies can be large (base64 CSR / invoice XML); store sizes, not content."""
    summary = {}
    for key, value in body.items():
        if isinstance(value, str) and len(value) > 120:
            summary[key] = f"<{len(value)} chars>"
        else:
            summary[key] = value
    return summary


def _parse_body(response: httpx.Response):
    if not response.content:
        return None
    try:
        return response.json()
    except (json.JSONDecodeError, ValueError):
        text = response.text
        return text[:2000]


def extract_error(body) -> tuple[str, str]:
    """Pull ZATCA's (error code/category, English message) out of the error shapes it uses:

    {"errorCode": "400", "errorCategory": "Invalid-CSR", "errorMessage": "..."}
    {"code": "Invalid-OTP", "message": "..."}
    {"errors": ["...", {"code": "...", "message": "..."}]}
    {"validationResults": {"errorMessages": [{"code": "...", "message": "..."}]}}
    """
    if isinstance(body, dict):
        if body.get("errorCategory") or body.get("errorMessage"):
            return str(body.get("errorCategory") or body.get("errorCode") or ""), str(body.get("errorMessage") or "")
        if body.get("code") or body.get("message"):
            return str(body.get("code") or ""), str(body.get("message") or "")
        errors = body.get("errors")
        if not errors:
            errors = (body.get("validationResults") or {}).get("errorMessages")
        if isinstance(errors, list) and errors:
            codes, messages = [], []
            for item in errors:
                if isinstance(item, dict):
                    if item.get("code"):
                        codes.append(str(item["code"]))
                    messages.append(str(item.get("message") or item.get("code") or ""))
                else:
                    messages.append(str(item))
            return (codes[0] if codes else ""), "; ".join(m for m in messages if m)
        return "", ""
    if isinstance(body, str):
        return "", body[:500]
    return "", ""


def _says_duplicate(body) -> bool:
    """A 400 whose ZATCA error text says the invoice was already reported / cleared / is a duplicate."""
    text = json.dumps(body, ensure_ascii=False).lower() if body is not None else ""
    return any(marker in text for marker in DUPLICATE_MARKERS)


def _shorten_cleared(body):
    """Keep the stored response small: the cleared XML is stored on the invoice, not in the log."""
    if isinstance(body, dict) and body.get("clearedInvoice"):
        return {**body, "clearedInvoice": f"<{len(str(body['clearedInvoice']))} chars base64>"}
    return body
