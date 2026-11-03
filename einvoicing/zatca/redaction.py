"""Strip secrets from anything we store or log about ZATCA calls."""

REDACTED = "[REDACTED]"

SECRET_KEYS = {
    "binarysecuritytoken",
    "secret",
    "otp",
    "authorization",
    "private_key",
    "privatekey",
    "password",
}


def redact(value):
    """Return a copy of a JSON-like value with secret keys replaced by "[REDACTED]" (any depth)."""
    if isinstance(value, dict):
        return {k: (REDACTED if str(k).lower() in SECRET_KEYS and v not in (None, "") else redact(v)) for k, v in value.items()}
    if isinstance(value, list):
        return [redact(item) for item in value]
    return value
