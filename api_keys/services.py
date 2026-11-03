import hashlib
import secrets
from datetime import timedelta

from django.utils import timezone

from .models import APIKey

KEY_PREFIX = "fc"
SECRET_BYTES = 32
# Write last_used_at at most this often per key, to avoid a DB write on every request.
LAST_USED_RESOLUTION = timedelta(minutes=1)


def hash_key(raw_key: str) -> str:
    # Keys are 256-bit random values, so a fast hash is safe (no brute-force risk like passwords).
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def generate_raw_key(mode: str) -> tuple[str, str]:
    """Return (full_key, prefix). Format: fc_live_<secret> / fc_test_<secret>."""
    secret = secrets.token_urlsafe(SECRET_BYTES)
    return f"{KEY_PREFIX}_{mode}_{secret}", secret[:8]


def create_api_key(*, organization, name: str, mode: str | None = None) -> tuple[APIKey, str]:
    """Create a key and return (instance, full_key). The full key is never stored or shown again."""
    if mode is None:
        mode = APIKey.Mode.LIVE if organization.environment == "production" else APIKey.Mode.TEST
    raw_key, prefix = generate_raw_key(mode)
    api_key = APIKey.objects.create(
        organization=organization, name=name, mode=mode, prefix=prefix, hashed_key=hash_key(raw_key)
    )
    return api_key, raw_key


def authenticate_key(raw_key: str) -> APIKey | None:
    """Return the active APIKey for raw_key (with an active organization), or None."""
    if not raw_key.startswith(f"{KEY_PREFIX}_live_") and not raw_key.startswith(f"{KEY_PREFIX}_test_"):
        return None
    api_key = (
        APIKey.objects.select_related("organization")
        .filter(hashed_key=hash_key(raw_key), is_active=True, organization__is_active=True)
        .first()
    )
    if api_key is not None:
        touch_last_used(api_key)
    return api_key


def touch_last_used(api_key: APIKey) -> None:
    now = timezone.now()
    if api_key.last_used_at is None or now - api_key.last_used_at >= LAST_USED_RESOLUTION:
        APIKey.objects.filter(pk=api_key.pk).update(last_used_at=now)
        api_key.last_used_at = now


def revoke_api_key(api_key: APIKey) -> None:
    api_key.is_active = False
    api_key.save(update_fields=["is_active"])
