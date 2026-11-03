"""Settings for pytest. Uses the same PostgreSQL as dev (DATABASE_URL), with a throwaway test DB."""
import os

from cryptography.fernet import Fernet

os.environ.setdefault("DJANGO_SECRET_KEY", "test-secret-key-not-for-production")
os.environ.setdefault("DATABASE_URL", "postgres://fatoora:fatoora@localhost:5432/fatoora")
# Celery gives the CELERY_BROKER_URL environment variable (which .env fills in) precedence over Django settings,
# so the in-memory broker must be forced in the environment, or tests would publish to the real Redis.
os.environ["CELERY_BROKER_URL"] = "memory://"
os.environ["CELERY_RESULT_BACKEND"] = "cache+memory://"

from .base import *  # noqa: E402,F401,F403

DEBUG = False
ALLOWED_HOSTS = ["testserver", "localhost"]
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
FIELD_ENCRYPTION_KEY = Fernet.generate_key().decode()
# Tasks are never run by the broker in tests: the in-memory broker just holds what was queued, and tests
# call the task functions directly (eager mode would ignore countdowns and retry in a tight loop).
CELERY_TASK_ALWAYS_EAGER = False
CELERY_BROKER_URL = "memory://"
CELERY_RESULT_BACKEND = "cache+memory://"
CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
WEBHOOK_ALLOW_PRIVATE_URLS = True
AUTH_THROTTLE_RATE = "10000/min"
REGISTER_THROTTLE_RATE = "10000/min"
ADMIN_URL = "admin/"
ZATCA_SUBMIT_JITTER = 0.0
ZATCA_ORG_RATE_LIMIT_PER_MINUTE = 1000
ZATCA_RETRY_BACKOFF = 0
LOGGING = {"version": 1, "disable_existing_loggers": False}
