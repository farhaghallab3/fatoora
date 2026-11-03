"""GET /api/health/ - for uptime monitors and deploy.sh. No authentication, no secrets, no version or host details."""
import logging

import redis
from django.conf import settings
from django.db import connection
from django.http import JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

logger = logging.getLogger(__name__)


def _check_database() -> bool:
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
        return True
    except Exception:  # noqa: BLE001
        logger.exception("Health check: database is down")
        return False


def _check_redis() -> bool:
    try:
        return bool(redis.Redis.from_url(settings.REDIS_URL, socket_connect_timeout=2, socket_timeout=2).ping())
    except Exception:  # noqa: BLE001
        logger.exception("Health check: Redis is down")
        return False


@never_cache
@require_GET
def health(request):
    checks = {"database": _check_database(), "redis": _check_redis()}
    healthy = all(checks.values())
    body = {"status": "ok" if healthy else "degraded", "checks": {name: "ok" if ok else "down" for name, ok in checks.items()}}
    return JsonResponse(body, status=200 if healthy else 503)
