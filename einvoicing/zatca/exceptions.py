"""Errors raised by the ZATCA integration. Messages never contain secrets, tokens or OTPs."""


class ZatcaError(Exception):
    """Base class. `code` is a core.errors catalog code."""

    code = "zatca_error"
    call = None  # client.ZatcaCall (redacted) when the error came from an HTTP exchange

    def __init__(self, message: str = "", *, code: str | None = None, **params):
        super().__init__(message or self.code)
        if code:
            self.code = code
        self.params = params

    def with_call(self, call):
        self.call = call
        return self


class CSRDataError(ZatcaError):
    """The organization / EGS unit data cannot produce a valid CSR (fix the data, then retry)."""


class ZatcaAPIError(ZatcaError):
    """ZATCA answered with a 4xx. Not retried.

    `zatca_code` / `zatca_message` are ZATCA's own error category and English message.
    `body` is the parsed response (already redacted).
    """

    code = "zatca_rejected"

    def __init__(self, status_code: int, zatca_code: str, zatca_message: str, body=None, *, code: str | None = None):
        super().__init__(f"ZATCA returned {status_code}: {zatca_code} {zatca_message}".strip(), code=code)
        self.status_code = status_code
        self.zatca_code = zatca_code
        self.zatca_message = zatca_message
        self.body = body


class ZatcaUnavailableError(ZatcaError):
    """Network failure or 5xx after all retries."""

    code = "zatca_unavailable"

    def __init__(self, message: str, status_code: int | None = None, body=None):
        super().__init__(message)
        self.status_code = status_code
        self.body = body


class ZatcaInvalidResponseError(ZatcaError):
    """ZATCA answered 2xx but the body is not what the API documents."""

    code = "zatca_invalid_response"

    def __init__(self, message: str, status_code: int | None = None, body=None):
        super().__init__(message)
        self.status_code = status_code
        self.body = body
