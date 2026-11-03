"""Settings shared by every environment. Values come from the environment (or a .env file)."""
import os
from datetime import timedelta
from pathlib import Path

import environ

BASE_DIR = Path(__file__).resolve().parent.parent.parent

env = environ.Env()
if os.environ.get("DJANGO_READ_DOTENV", "1") != "0":  # "0" = ignore the .env file (used by tests)
    environ.Env.read_env(BASE_DIR / ".env", overwrite=False)

SECRET_KEY = env("DJANGO_SECRET_KEY")
DEBUG = env.bool("DJANGO_DEBUG", default=False)
ALLOWED_HOSTS = env.list("DJANGO_ALLOWED_HOSTS", default=[])

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # Third party
    "corsheaders",
    "rest_framework",
    "rest_framework_simplejwt",
    "drf_spectacular",
    # Local
    "core",
    "accounts",
    "tenants",
    "einvoicing",
    "api_keys",
    "billing",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "corsheaders.middleware.CorsMiddleware",  # before CommonMiddleware
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

DATABASES = {"default": env.db("DATABASE_URL")}
DATABASES["default"]["ATOMIC_REQUESTS"] = False
DATABASES["default"]["CONN_MAX_AGE"] = env.int("DATABASE_CONN_MAX_AGE", default=60)

AUTH_USER_MODEL = "accounts.User"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en"
LANGUAGES = [("en", "English"), ("ar", "العربية")]
TIME_ZONE = "Asia/Riyadh"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# --- Field encryption --------------------------------------------------------
# Fernet key(s) used by core.fields.EncryptedTextField. Comma-separate several keys
# to rotate: the first one encrypts, all of them are tried to decrypt.
FIELD_ENCRYPTION_KEY = env("FIELD_ENCRYPTION_KEY", default="")

# --- ZATCA / EGS -------------------------------------------------------------
EGS_SOLUTION_NAME = env("EGS_SOLUTION_NAME", default="FatooraConnect")
EGS_MODEL_NAME = env("EGS_MODEL_NAME", default="1.0")

# ZATCA API base URLs per Organization.environment (override for proxies / mocks).
ZATCA_BASE_URLS = {
    "sandbox": env("ZATCA_SANDBOX_URL", default="https://gw-fatoora.zatca.gov.sa/e-invoicing/developer-portal"),
    "simulation": env("ZATCA_SIMULATION_URL", default="https://gw-fatoora.zatca.gov.sa/e-invoicing/simulation"),
    "production": env("ZATCA_PRODUCTION_URL", default="https://gw-fatoora.zatca.gov.sa/e-invoicing/core"),
}
ZATCA_TIMEOUT = env.float("ZATCA_TIMEOUT", default=30.0)  # seconds, read/write/pool
ZATCA_CONNECT_TIMEOUT = env.float("ZATCA_CONNECT_TIMEOUT", default=10.0)
ZATCA_MAX_RETRIES = env.int("ZATCA_MAX_RETRIES", default=2)  # extra attempts on network errors / 5xx
ZATCA_RETRY_BACKOFF = env.float("ZATCA_RETRY_BACKOFF", default=1.0)  # seconds, doubled per retry
ZATCA_VERIFY_TLS = env.bool("ZATCA_VERIFY_TLS", default=True)
# The developer-portal sandbox does not check the OTP; 123345 is the value ZATCA's docs use.
ZATCA_SANDBOX_OTP = env("ZATCA_SANDBOX_OTP", default="123345")
# Folder of the unzipped ZATCA SDK (Java `fatoora` CLI) used by `manage.py zatca_validate`.
ZATCA_SDK_PATH = env("ZATCA_SDK_PATH", default=str(BASE_DIR / "zatca-sdk"))

# --- Django REST Framework ---------------------------------------------------
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework_simplejwt.authentication.JWTAuthentication",
        "api_keys.authentication.APIKeyAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser"],
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "PAGE_SIZE": 50,
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "EXCEPTION_HANDLER": "core.exceptions.bilingual_exception_handler",
}

SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=env.int("JWT_ACCESS_TOKEN_MINUTES", default=15)),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=env.int("JWT_REFRESH_TOKEN_DAYS", default=7)),
    "AUTH_HEADER_TYPES": ("Bearer",),
    "UPDATE_LAST_LOGIN": True,
}

SPECTACULAR_SETTINGS = {
    "TITLE": "Fatoora Connect API",
    "DESCRIPTION": (
        "Middleware API for Saudi ZATCA Phase 2 e-invoicing. External systems send invoice JSON "
        "with `Authorization: Api-Key <key>`; dashboard users authenticate with JWT."
    ),
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
    "COMPONENT_SPLIT_REQUEST": True,
}

# --- CORS (the dashboard runs on its own origin; Vite's dev server by default) ---------------
CORS_ALLOWED_ORIGINS = env.list("CORS_ALLOWED_ORIGINS", default=["http://localhost:5173", "http://127.0.0.1:5173"])
CORS_ALLOW_HEADERS = [
    "accept", "authorization", "content-type", "origin", "x-requested-with", "accept-language",
    "x-organization-id",
]
CORS_EXPOSE_HEADERS = ["Idempotent-Replayed", "Content-Disposition"]

# --- Cache (shared across worker processes: per-organization rate limit) ----------
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.redis.RedisCache",
        "LOCATION": env("CACHE_URL", default=env("REDIS_URL", default="redis://localhost:6379/0")),
        "KEY_PREFIX": "fatoora",
    }
}

# --- Celery -----------------------------------------------------------------------
REDIS_URL = env("REDIS_URL", default="redis://localhost:6379/0")
CELERY_BROKER_URL = env("CELERY_BROKER_URL", default=REDIS_URL)
CELERY_RESULT_BACKEND = env("CELERY_RESULT_BACKEND", default=REDIS_URL)
CELERY_ACCEPT_CONTENT = ["json"]
CELERY_TASK_SERIALIZER = "json"
CELERY_RESULT_SERIALIZER = "json"
CELERY_TIMEZONE = TIME_ZONE
CELERY_TASK_ACKS_LATE = True
CELERY_WORKER_PREFETCH_MULTIPLIER = 1
CELERY_TASK_DEFAULT_QUEUE = "default"
CELERY_TASK_ROUTES = {"einvoicing.tasks.submit_invoice": {"queue": "zatca"}}
CELERY_BEAT_SCHEDULE = {
    # Crash recovery: signed / stuck-submitting invoices that nobody queued.
    "recover-pending-submissions": {"task": "einvoicing.tasks.recover_pending_submissions", "schedule": 5 * 60},
    # ZATCA's limit for simplified invoices is 24 h; alert after 20 h.
    "reporting-deadline-alerts": {"task": "einvoicing.tasks.check_reporting_deadlines", "schedule": 30 * 60},
    "certificate-expiry-warnings": {"task": "einvoicing.tasks.check_certificate_expiry", "schedule": 24 * 60 * 60},
}

# --- Submission to ZATCA (Phase 4) -------------------------------------------------
# Attempts include the first one. Only network errors, timeouts and 5xx are retried, never a 400.
ZATCA_SUBMIT_MAX_ATTEMPTS = env.int("ZATCA_SUBMIT_MAX_ATTEMPTS", default=7)
# Seconds to wait after the 1st, 2nd, ... failed attempt (the last value repeats): 1m, 5m, 15m, 1h, 3h, 6h.
ZATCA_SUBMIT_BACKOFF = env.list("ZATCA_SUBMIT_BACKOFF", cast=int, default=[60, 300, 900, 3600, 10800, 21600])
ZATCA_SUBMIT_JITTER = env.float("ZATCA_SUBMIT_JITTER", default=0.2)  # +/- fraction of the delay
# A worker owns an invoice for this long; it must exceed the HTTP timeout.
ZATCA_SUBMIT_LEASE_SECONDS = env.int("ZATCA_SUBMIT_LEASE_SECONDS", default=120)
# Beat re-queues requested invoices that were last queued longer ago than this.
ZATCA_RECOVERY_GRACE_SECONDS = env.int("ZATCA_RECOVERY_GRACE_SECONDS", default=600)
ZATCA_RECOVERY_BATCH = env.int("ZATCA_RECOVERY_BATCH", default=200)
# Recovery only touches invoices signed longer ago than this (gives the normal on-commit task time to run).
ZATCA_RECOVERY_MIN_AGE_SECONDS = env.int("ZATCA_RECOVERY_MIN_AGE_SECONDS", default=600)
# Max ZATCA calls per organization per minute (fixed window); excess work is delayed, not dropped.
ZATCA_ORG_RATE_LIMIT_PER_MINUTE = env.int("ZATCA_ORG_RATE_LIMIT_PER_MINUTE", default=60)
ZATCA_DEADLINE_ALERT_HOURS = env.int("ZATCA_DEADLINE_ALERT_HOURS", default=20)
ZATCA_CERT_EXPIRY_WARNING_DAYS = env.int("ZATCA_CERT_EXPIRY_WARNING_DAYS", default=30)

# --- Plans (manual activation; no payment gateway) ----------------------------------
# WhatsApp number (international format, digits only, e.g. 9665XXXXXXXX) that the dashboard's Upgrade button opens.
SALES_WHATSAPP_NUMBER = env("SALES_WHATSAPP_NUMBER", default="")

# --- Throttling of the auth endpoints (per client IP) ---------------------------------
AUTH_THROTTLE_RATE = env("AUTH_THROTTLE_RATE", default="10/min")  # login + refresh
REGISTER_THROTTLE_RATE = env("REGISTER_THROTTLE_RATE", default="5/hour")

# Path of the Django admin. Production requires a secret one (DJANGO_ADMIN_URL); see settings/prod.py.
ADMIN_URL = env("DJANGO_ADMIN_URL", default="admin").strip("/") + "/"

# --- Webhooks -----------------------------------------------------------------------
WEBHOOK_TIMEOUT = env.float("WEBHOOK_TIMEOUT", default=10.0)
WEBHOOK_MAX_ATTEMPTS = env.int("WEBHOOK_MAX_ATTEMPTS", default=6)
WEBHOOK_BACKOFF = env.list("WEBHOOK_BACKOFF", cast=int, default=[30, 120, 600, 3600, 21600])
# Webhook URLs that resolve to private / loopback addresses are refused unless this is on (dev only).
WEBHOOK_ALLOW_PRIVATE_URLS = env.bool("WEBHOOK_ALLOW_PRIVATE_URLS", default=False)

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": env("LOG_LEVEL", default="INFO")},
}
