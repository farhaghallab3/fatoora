#!/usr/bin/env bash
# Deploy (or update) Fatoora Connect on the server. Run it after every code change:
#
#   sudo bash /srv/fatoora-connect/deploy/scripts/deploy.sh          # code is already in place
#   sudo bash /srv/fatoora-connect/deploy/scripts/deploy.sh --pull   # git pull first
#
# Steps: (git pull) -> venv + pip install -> migrate -> collectstatic -> build the dashboard -> restart the
# services -> check /api/health/. If the final check fails the script stops with a non-zero exit code and
# prints the last log lines, so a broken deploy is never silent.
set -euo pipefail

APP_USER=fatoora
APP_DIR=/srv/fatoora-connect
SOCKET=/run/fatoora/gunicorn.sock
SERVICES=(fatoora-gunicorn fatoora-celery-worker fatoora-celery-beat)

step() { printf '\n==> %s\n' "$*"; }
fail() { printf '\nDEPLOY FAILED: %s\n' "$*" >&2; exit 1; }
# Run a command as the application user (with its own HOME, so npm and pip caches work).
as_app() { sudo -H -u "$APP_USER" -- "$@"; }

[ "$(id -u)" -eq 0 ] || fail "run this script with sudo."
[ -d "$APP_DIR" ] || fail "$APP_DIR does not exist. Run setup_server.sh and clone the repository first."
[ -f "$APP_DIR/.env" ] || fail "$APP_DIR/.env is missing. Copy deploy/env.production.example to $APP_DIR/.env and fill it in."
cd "$APP_DIR"

# Read one value from .env without sourcing the file (values may contain $ or spaces).
env_value() { grep -E "^$1=" "$APP_DIR/.env" | tail -n 1 | cut -d= -f2- | sed -e 's/^["'\'']//' -e 's/["'\'']$//' || true; }

DOMAIN_API="$(env_value DOMAIN_API)"
[ -n "$DOMAIN_API" ] || fail "DOMAIN_API is not set in .env."
export DJANGO_SETTINGS_MODULE=config.settings.prod
manage() { as_app env "DJANGO_SETTINGS_MODULE=$DJANGO_SETTINGS_MODULE" "$APP_DIR/.venv/bin/python" "$APP_DIR/manage.py" "$@"; }

if [ "${1:-}" = "--pull" ]; then
    step "git pull"
    as_app git -C "$APP_DIR" pull --ff-only
fi

step "Python environment"
[ -x "$APP_DIR/.venv/bin/python" ] || as_app python3.12 -m venv "$APP_DIR/.venv"
as_app "$APP_DIR/.venv/bin/pip" install --quiet --upgrade pip
as_app "$APP_DIR/.venv/bin/pip" install --quiet -r "$APP_DIR/requirements.txt"

step "Runtime imports (fails early if a dependency is missing from requirements.txt)"
# Imports what the services load lazily, e.g. kombu.transport.redis. Catches modules that only a dev tool installed.
as_app env "DJANGO_SETTINGS_MODULE=config.settings.prod" "$APP_DIR/.venv/bin/python" -c "import kombu.transport.redis"
as_app env "DJANGO_SETTINGS_MODULE=config.settings.prod" "$APP_DIR/.venv/bin/python" "$APP_DIR/deploy/scripts/check_imports.py"

step "Database migrations"
manage migrate --noinput

step "Static files (Django admin)"
manage collectstatic --noinput

step "Deployment checks"
manage check --deploy

step "Dashboard build (API: https://$DOMAIN_API)"
(
    cd "$APP_DIR/frontend"
    as_app env "VITE_API_BASE_URL=https://$DOMAIN_API" npm ci --no-audit --no-fund
    as_app env "VITE_API_BASE_URL=https://$DOMAIN_API" npm run build
)
[ -f "$APP_DIR/frontend/dist/index.html" ] || fail "the dashboard build did not produce frontend/dist/index.html."

step "Restarting services"
systemctl daemon-reload
systemctl restart "${SERVICES[@]}"
nginx -t
systemctl reload nginx

step "Health check"
healthy=0
for attempt in $(seq 1 30); do
    # Talk to gunicorn directly over its socket. X-Forwarded-Proto skips Django's HTTPS redirect.
    if body="$(curl -fsS --max-time 5 --unix-socket "$SOCKET" \
        -H "Host: $DOMAIN_API" -H "X-Forwarded-Proto: https" http://localhost/api/health/ 2>/dev/null)"; then
        echo "attempt $attempt: $body"
        healthy=1
        break
    fi
    echo "attempt $attempt: not ready yet..."
    sleep 2
done

if [ "$healthy" -ne 1 ]; then
    echo "--- last gunicorn log lines ---" >&2
    journalctl -u fatoora-gunicorn -n 40 --no-pager >&2 || true
    fail "/api/health/ did not answer 200 OK."
fi

for service in "${SERVICES[@]}"; do
    systemctl is-active --quiet "$service" || {
        journalctl -u "$service" -n 40 --no-pager >&2 || true
        fail "$service is not running."
    }
done

printf '\nDeploy finished. All three services are running and /api/health/ is OK.\n'
