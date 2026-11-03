"""Production settings. Everything that differs per server comes from the environment (see deploy/env.production.example).

Typical setup behind nginx + TLS: set DOMAIN_API and DOMAIN_APP and the rest follows. Any of the derived values can
still be overridden by its own variable.
"""
import logging.handlers  # noqa: F401  (documents that the rotating file handlers below need it)
import os

from django.core.exceptions import ImproperlyConfigured

from .base import *  # noqa: F401,F403
from .base import BASE_DIR, REST_FRAMEWORK, env

DEBUG = False

# --- Hostnames -------------------------------------------------------------------------------
DOMAIN_API = env("DOMAIN_API", default="")  # e.g. api.example.com (no scheme)
DOMAIN_APP = env("DOMAIN_APP", default="")  # e.g. app.example.com (the dashboard)

ALLOWED_HOSTS = env.list("DJANGO_ALLOWED_HOSTS", default=[DOMAIN_API] if DOMAIN_API else [])
if not ALLOWED_HOSTS:
    raise ImproperlyConfigured("Set DOMAIN_API (or DJANGO_ALLOWED_HOSTS) for production.")
CSRF_TRUSTED_ORIGINS = env.list(
    "DJANGO_CSRF_TRUSTED_ORIGINS", default=[f"https://{host}" for host in (DOMAIN_API, DOMAIN_APP) if host]
)
CORS_ALLOWED_ORIGINS = env.list("CORS_ALLOWED_ORIGINS", default=[f"https://{DOMAIN_APP}"] if DOMAIN_APP else [])

# --- Admin URL: not /admin/, so bots do not find the login page ---------------------------------
_admin = env("DJANGO_ADMIN_URL", default="").strip("/")
if not _admin or _admin == "admin":
    raise ImproperlyConfigured('Set DJANGO_ADMIN_URL to a secret path (not "admin"), e.g. DJANGO_ADMIN_URL=ops-7f3k29x/')
ADMIN_URL = f"{_admin}/"

# --- HTTPS ---------------------------------------------------------------------------------------
# nginx terminates TLS and sends X-Forwarded-Proto; gunicorn only listens on a unix socket.
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = env.bool("DJANGO_SECURE_SSL_REDIRECT", default=True)
SECURE_REDIRECT_EXEMPT = [r"^api/health/$"]  # monitors and deploy.sh may call it without TLS
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_HSTS_SECONDS = env.int("DJANGO_SECURE_HSTS_SECONDS", default=60 * 60 * 24 * 30)
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD = env.bool("DJANGO_SECURE_HSTS_PRELOAD", default=False)
if not SECURE_HSTS_PRELOAD:
    # Preloading is a one-way door (browsers ship the domain in their list), so it is opt-in, not a default.
    SILENCED_SYSTEM_CHECKS = ["security.W021"]
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"

# One reverse proxy (nginx) in front: the client IP is the last X-Forwarded-For entry. Used by the auth throttles.
REST_FRAMEWORK = {**REST_FRAMEWORK, "NUM_PROXIES": env.int("THROTTLE_NUM_PROXIES", default=1)}

# --- Static files (collected by deploy.sh; served by nginx if you ever expose /admin static) -------------
STATIC_ROOT = env("STATIC_ROOT", default=str(BASE_DIR / "staticfiles"))

# --- Logging: stdout (journalctl) + rotating files ------------------------------------------------------
LOG_DIR = env("LOG_DIR", default=str(BASE_DIR / "logs"))
os.makedirs(LOG_DIR, exist_ok=True)
_log_level = env("LOG_LEVEL", default="INFO")
_file = {"class": "logging.handlers.RotatingFileHandler", "maxBytes": 10 * 1024 * 1024, "backupCount": 10, "encoding": "utf-8", "formatter": "standard"}
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"standard": {"format": "%(asctime)s %(levelname)s %(name)s %(message)s"}},
    "handlers": {
        "console": {"class": "logging.StreamHandler", "formatter": "standard"},
        "app_file": {**_file, "filename": f"{LOG_DIR}/app.log"},
        "error_file": {**_file, "filename": f"{LOG_DIR}/error.log", "level": "ERROR"},
    },
    "root": {"handlers": ["console", "app_file", "error_file"], "level": _log_level},
    "loggers": {"django.request": {"level": "WARNING"}},
}

# --- Sentry (optional: only when SENTRY_DSN is set) ------------------------------------------------------
SENTRY_DSN = env("SENTRY_DSN", default="")
if SENTRY_DSN:
    import sentry_sdk
    from sentry_sdk.integrations.celery import CeleryIntegration
    from sentry_sdk.integrations.django import DjangoIntegration

    sentry_sdk.init(
        dsn=SENTRY_DSN,
        integrations=[DjangoIntegration(), CeleryIntegration()],
        environment=env("SENTRY_ENVIRONMENT", default="production"),
        traces_sample_rate=env.float("SENTRY_TRACES_SAMPLE_RATE", default=0.0),
        send_default_pii=False,  # invoices hold customer data: never ship request bodies or users to a third party
    )
