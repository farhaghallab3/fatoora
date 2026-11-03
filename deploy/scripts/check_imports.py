"""Fails early when a package that production needs at runtime is not installed.

Run it with the venv's python right after `pip install -r requirements.txt` (deploy.sh does):

    DJANGO_SETTINGS_MODULE=config.settings.prod .venv/bin/python deploy/scripts/check_imports.py

Why: a module can be present on a developer machine only because a dev tool (pytest, ...) pulled it in, and then
the first sign of the problem is a crashing service on the server. This imports everything the services import:
the third-party modules that are loaded lazily (Celery's Redis transport and backend, gunicorn, Sentry) and every
module of the project's own apps.
"""
import importlib
import os
import pkgutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.prod")

# Loaded lazily by Celery / gunicorn / Django, so a plain `import config.celery` would not notice them missing.
THIRD_PARTY = [
    "celery",
    "celery.bin.celery",
    "celery.backends.redis",
    "kombu",
    "kombu.transport.redis",
    "redis",
    "gunicorn",
    "psycopg",
    "cryptography.fernet",
    "lxml.etree",
    "httpx",
    "corsheaders",
    "rest_framework_simplejwt",
    "drf_spectacular",
    "environ",
]
if sys.platform != "win32":  # gunicorn needs fcntl (Linux only), so it can only be checked on the server
    THIRD_PARTY += ["gunicorn.app.wsgiapp", "gunicorn.workers.gthread"]
OPTIONAL = ["sentry_sdk", "sentry_sdk.integrations.django", "sentry_sdk.integrations.celery"]  # used when SENTRY_DSN is set
PROJECT_PACKAGES = ["config", "core", "accounts", "tenants", "einvoicing", "api_keys", "billing"]


def main() -> int:
    failures: list[str] = []

    def attempt(name: str) -> None:
        try:
            importlib.import_module(name)
        except Exception as exc:  # noqa: BLE001 - report every failure, not just the first
            failures.append(f"{name}: {type(exc).__name__}: {exc}")

    import django

    try:
        django.setup()
    except Exception as exc:  # noqa: BLE001
        print(f"django.setup() failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1

    for name in THIRD_PARTY + OPTIONAL:
        attempt(name)
    for package_name in PROJECT_PACKAGES:
        package = importlib.import_module(package_name)
        for module in pkgutil.walk_packages(package.__path__, prefix=f"{package_name}."):
            if ".migrations." in module.name or module.name.endswith(".tests"):
                continue
            attempt(module.name)

    # Opening the broker transport is where kombu's Redis module imports its own dependencies (packaging, ...).
    try:
        from config.celery import app

        app.connection_for_read().transport  # noqa: B018 - touching it loads the transport class
        importlib.import_module("celery.backends.redis")
    except Exception as exc:  # noqa: BLE001
        failures.append(f"celery broker transport: {type(exc).__name__}: {exc}")

    if failures:
        print("Missing or broken runtime imports (is a dependency missing from requirements.txt?):", file=sys.stderr)
        for line in failures:
            print(f"  - {line}", file=sys.stderr)
        return 1
    print("runtime imports OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
