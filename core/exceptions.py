"""DRF exception handler that turns every error into the bilingual format."""
from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.http import Http404
from rest_framework import exceptions, status
from rest_framework.response import Response
from rest_framework.views import set_rollback

from .errors import bilingual


class BilingualAPIException(exceptions.APIException):
    """Raise with a catalog code: BilingualAPIException("egs_unit_in_use", status_code=409)."""

    def __init__(self, code: str, status_code: int = status.HTTP_400_BAD_REQUEST, **params):
        self.status_code = status_code
        self.payload = bilingual(code, **params)
        super().__init__(detail=self.payload["message_en"], code=code)


class Conflict(BilingualAPIException):
    def __init__(self, code: str, **params):
        super().__init__(code, status_code=status.HTTP_409_CONFLICT, **params)


def _is_bilingual(value) -> bool:
    return isinstance(value, dict) and {"code", "message_en", "message_ar"} <= set(value.keys())


def _convert(value):
    """Recursively turn DRF error details into bilingual dicts."""
    if _is_bilingual(value):
        return {k: str(v) for k, v in value.items()}
    if isinstance(value, dict):
        return {key: _convert(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_convert(item) for item in value]
    code = getattr(value, "code", None) or "invalid"
    return bilingual(code, message_en=str(value))


def bilingual_exception_handler(exc, context):
    if isinstance(exc, Http404):
        exc = exceptions.NotFound()
    elif isinstance(exc, DjangoPermissionDenied):
        exc = exceptions.PermissionDenied()

    if not isinstance(exc, exceptions.APIException):
        return None  # let Django turn it into a 500

    headers = {}
    if getattr(exc, "auth_header", None):
        headers["WWW-Authenticate"] = exc.auth_header
    if getattr(exc, "wait", None):
        headers["Retry-After"] = "%d" % exc.wait

    if isinstance(exc, BilingualAPIException):
        data = dict(exc.payload)
    elif isinstance(exc, exceptions.ValidationError):
        data = bilingual("validation_error")
        detail = exc.detail
        if isinstance(detail, list):
            detail = {"non_field_errors": detail}
        data["errors"] = _convert(detail)
    else:
        detail = exc.detail
        if isinstance(detail, dict):
            # simplejwt style: {"detail": "...", "code": "..."}
            code = str(detail.get("code") or exc.default_code)
            message = str(detail.get("detail") or exc.default_detail)
        else:
            code = getattr(detail, "code", None) or exc.default_code
            message = str(detail)
        data = bilingual(code, message_en=message)

    set_rollback()
    return Response(data, status=exc.status_code, headers=headers)
