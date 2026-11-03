from django.conf import settings
from django.core.checks import Error, register

from .fields import get_fernet


@register()
def field_encryption_key_check(app_configs, **kwargs):
    if not settings.FIELD_ENCRYPTION_KEY:
        return [
            Error(
                "FIELD_ENCRYPTION_KEY is not set.",
                hint="Generate one with: python -c \"from cryptography.fernet import Fernet; "
                "print(Fernet.generate_key().decode())\"",
                id="core.E001",
            )
        ]
    try:
        get_fernet()
    except Exception as exc:  # noqa: BLE001
        return [Error(f"FIELD_ENCRYPTION_KEY is invalid: {exc}", id="core.E002")]
    return []
