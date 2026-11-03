"""Reusable encrypted model field backed by cryptography.fernet."""
from functools import lru_cache

from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.db import models


@lru_cache(maxsize=4)
def _build_fernet(raw_keys: str) -> MultiFernet:
    keys = [k.strip() for k in raw_keys.split(",") if k.strip()]
    if not keys:
        raise ImproperlyConfigured("FIELD_ENCRYPTION_KEY is not set.")
    return MultiFernet([Fernet(k.encode()) for k in keys])


def get_fernet() -> MultiFernet:
    """Return a MultiFernet for FIELD_ENCRYPTION_KEY (comma-separated keys allow rotation)."""
    return _build_fernet(settings.FIELD_ENCRYPTION_KEY)


class EncryptedTextField(models.TextField):
    """TextField that is encrypted at rest with Fernet.

    - Values are encrypted on save and decrypted on load; Python code only sees plaintext.
    - Ciphertext is non-deterministic, so filtering/lookups on the plaintext are not possible.
    - Empty strings and NULL are stored as-is.
    """

    description = "Text encrypted at rest with Fernet"

    def get_prep_value(self, value):
        value = super().get_prep_value(value)
        if value is None or value == "":
            return value
        return get_fernet().encrypt(str(value).encode("utf-8")).decode("ascii")

    def from_db_value(self, value, expression, connection):
        if value is None or value == "":
            return value
        try:
            return get_fernet().decrypt(value.encode("ascii")).decode("utf-8")
        except InvalidToken as exc:
            raise ImproperlyConfigured(
                f"Could not decrypt {self.model.__name__}.{self.name}: wrong FIELD_ENCRYPTION_KEY?"
            ) from exc
