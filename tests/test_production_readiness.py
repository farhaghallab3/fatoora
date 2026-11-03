"""Health endpoint, auth throttling, and the production settings module (`check --deploy` clean, env-driven hosts)."""
import os
import subprocess
import sys
from pathlib import Path

import pytest
from django.core.cache import cache
from rest_framework.test import APIClient

from core import health as health_module

ROOT = Path(__file__).resolve().parent.parent

PROD_ENV = {
    "DJANGO_READ_DOTENV": "0",
    "LOG_DIR": "",
    "DJANGO_SETTINGS_MODULE": "config.settings.prod",
    "DJANGO_SECRET_KEY": "x" * 60 + "!a9$Zq#7",
    "DATABASE_URL": "postgres://u:p@localhost:5432/db",
    "FIELD_ENCRYPTION_KEY": "cFFoQ3pwQXhDdGE5S0pmN2ZEY3lJb3dXQmpMN1Z4X1E9",
    "DOMAIN_API": "api.example.com",
    "DOMAIN_APP": "app.example.com",
    "DJANGO_ADMIN_URL": "ops-7f3k29x/",
}


def run_django(args, log_dir=None, **env_overrides):
    import tempfile

    from cryptography.fernet import Fernet

    log_dir = log_dir or tempfile.mkdtemp(prefix="fatoora-logs-")
    # A clean environment: nothing from the developer's shell or .env may leak into the production settings under test.
    env = {k: v for k, v in os.environ.items() if k in ("PATH", "SYSTEMROOT", "SYSTEMDRIVE", "TEMP", "TMP", "HOME", "USERPROFILE", "LOCALAPPDATA", "APPDATA")}
    env.update(PROD_ENV | {"FIELD_ENCRYPTION_KEY": Fernet.generate_key().decode(), "LOG_DIR": str(log_dir)} | env_overrides)
    command = [sys.executable, *args] if args[0].endswith(".py") else [sys.executable, "manage.py", *args]
    return subprocess.run(command, cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)


# --- /api/health/ -----------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_health_ok_without_auth_and_without_secrets(monkeypatch):
    monkeypatch.setattr(health_module, "_check_redis", lambda: True)
    response = APIClient().get("/api/health/")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "checks": {"database": "ok", "redis": "ok"}}
    assert response["Cache-Control"].startswith("max-age=0") or "no-cache" in response["Cache-Control"]


@pytest.mark.django_db
def test_health_reports_503_when_redis_or_database_is_down(monkeypatch):
    monkeypatch.setattr(health_module, "_check_redis", lambda: False)
    response = APIClient().get("/api/health/")
    assert response.status_code == 503
    assert response.json() == {"status": "degraded", "checks": {"database": "ok", "redis": "down"}}
    monkeypatch.setattr(health_module, "_check_redis", lambda: True)
    monkeypatch.setattr(health_module, "_check_database", lambda: False)
    assert APIClient().get("/api/health/").json()["checks"] == {"database": "down", "redis": "ok"}


def test_health_only_allows_get():
    assert APIClient().post("/api/health/").status_code == 405


# --- Throttling ---------------------------------------------------------------------------------------------


@pytest.fixture
def tight_throttles(settings):
    cache.clear()
    settings.AUTH_THROTTLE_RATE = "3/min"
    settings.REGISTER_THROTTLE_RATE = "2/hour"
    yield
    cache.clear()


@pytest.mark.django_db
def test_login_is_throttled_after_too_many_attempts(tight_throttles):
    client = APIClient()
    for _ in range(3):
        assert client.post("/api/v1/auth/login/", {"email": "a@b.co", "password": "wrong"}, format="json").status_code == 401
    blocked = client.post("/api/v1/auth/login/", {"email": "a@b.co", "password": "wrong"}, format="json")
    assert blocked.status_code == 429
    assert blocked.json()["code"] == "throttled" and blocked.json()["message_ar"]
    assert blocked["Retry-After"]


@pytest.mark.django_db
def test_refresh_shares_the_auth_throttle_but_other_endpoints_are_untouched(tight_throttles, org, make_user):
    client = APIClient()
    for _ in range(3):
        client.post("/api/v1/auth/refresh/", {"refresh": "nope"}, format="json")
    assert client.post("/api/v1/auth/refresh/", {"refresh": "nope"}, format="json").status_code == 429
    client.force_authenticate(user=make_user(org))
    assert client.get("/api/v1/auth/me/").status_code == 200


@pytest.mark.django_db
def test_registration_is_throttled(tight_throttles):
    client = APIClient()
    statuses = [client.post("/api/v1/auth/register/", {}, format="json").status_code for _ in range(3)]
    assert statuses[:2] == [400, 400] and statuses[2] == 429


# --- Production settings ------------------------------------------------------------------------------------


def test_check_deploy_passes_with_production_settings():
    result = run_django(["check", "--deploy", "--fail-level", "WARNING"])
    assert result.returncode == 0, result.stdout + result.stderr
    assert "no issues" in result.stdout.lower() + result.stderr.lower()


def test_production_settings_are_derived_from_the_domains():
    code = (
        "from django.conf import settings as s; "
        "print(s.ALLOWED_HOSTS, s.CSRF_TRUSTED_ORIGINS, s.CORS_ALLOWED_ORIGINS, s.ADMIN_URL, s.SECURE_SSL_REDIRECT, "
        "s.SESSION_COOKIE_SECURE, s.CSRF_COOKIE_SECURE, s.SECURE_PROXY_SSL_HEADER, s.REST_FRAMEWORK['NUM_PROXIES'], s.DEBUG)"
    )
    result = run_django(["shell", "-c", code])
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip().splitlines()[-1] == (
        "['api.example.com'] ['https://api.example.com', 'https://app.example.com'] ['https://app.example.com'] "
        "ops-7f3k29x/ True True True ('HTTP_X_FORWARDED_PROTO', 'https') 1 False"
    )


@pytest.mark.parametrize("admin_url", ["", "admin", "/admin/"])
def test_production_refuses_the_default_admin_path(admin_url):
    result = run_django(["check"], DJANGO_ADMIN_URL=admin_url)
    assert result.returncode != 0 and "DJANGO_ADMIN_URL" in result.stderr


def test_production_refuses_to_start_without_hostnames():
    result = run_django(["check"], DOMAIN_API="")
    assert result.returncode != 0 and "DOMAIN_API" in result.stderr


def test_runtime_imports_script_passes():
    """deploy/scripts/check_imports.py is what deploy.sh runs after pip install; it must work and import everything."""
    result = run_django([str(ROOT / "deploy" / "scripts" / "check_imports.py")])
    assert result.returncode == 0, result.stdout + result.stderr
    assert "runtime imports OK" in result.stdout
