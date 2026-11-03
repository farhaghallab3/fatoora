#!/usr/bin/env bash
# One-time server setup for Fatoora Connect (Ubuntu 24.04, works on ARM64 / aarch64 and x86_64).
# Safe to run again: every step checks what is already there.
#
#   sudo bash deploy/scripts/setup_server.sh [DB_PASSWORD]
#
# Optional environment variables:
#   DOMAIN_API / DOMAIN_APP  hostnames for nginx (default: api./app.207-127-103-224.sslip.io)
#   DB_PASSWORD              same as the first argument; if neither is given a password is generated
#                            and printed ONCE at the end (only when the database user is created)
#
# What it does: system packages, Node 20, the `fatoora` user, PostgreSQL 16 database + user, Redis on localhost
# only, the firewall (iptables, persisted with netfilter-persistent), the nginx site and the systemd units.
# It does NOT start the app: that is deploy.sh, after you have filled in /srv/fatoora-connect/.env.
set -euo pipefail

APP_USER=fatoora
APP_DIR=/srv/fatoora-connect
APP_HOME=/var/lib/fatoora
DB_NAME=fatoora
DB_USER=fatoora
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(cd "$SCRIPT_DIR/../.." && pwd)"

export DEBIAN_FRONTEND=noninteractive
# The postgres user must not start inside a folder it cannot read (the repository is private to $APP_USER).
cd /

step() { printf '\n==> %s\n' "$*"; }

if [ "$(id -u)" -ne 0 ]; then
    echo "Run this script with sudo." >&2
    exit 1
fi

DB_PASSWORD="${1:-${DB_PASSWORD:-}}"
if [ -n "$DB_PASSWORD" ] && ! [[ "$DB_PASSWORD" =~ ^[A-Za-z0-9._~-]+$ ]]; then
    echo "The database password may only contain letters, digits and . _ ~ - (it goes into a URL)." >&2
    exit 1
fi
GENERATED_PASSWORD=0
DB_CREATED=0

case "$(uname -m)" in
    aarch64|arm64) echo "CPU: ARM64 (aarch64), fine." ;;
    x86_64) echo "CPU: x86_64, fine." ;;
    *) echo "Warning: untested CPU type $(uname -m)." ;;
esac

# --- 1. Packages -------------------------------------------------------------------------------------
step "System packages"
apt-get update -y
# iptables-persistent would otherwise ask questions; we save the rules ourselves later.
echo "iptables-persistent iptables-persistent/autosave_v4 boolean false" | debconf-set-selections
echo "iptables-persistent iptables-persistent/autosave_v6 boolean false" | debconf-set-selections
apt-get install -y \
    ca-certificates curl gnupg git openssl cron gettext-base \
    python3.12 python3.12-venv python3-dev build-essential libpq-dev libxml2-dev libxslt1-dev libffi-dev libssl-dev \
    postgresql-16 redis-server nginx certbot python3-certbot-nginx \
    iptables iptables-persistent netfilter-persistent

# --- 2. Node 20 LTS (NodeSource builds it for arm64 too) ----------------------------------------------
step "Node.js 20"
if command -v node >/dev/null 2>&1 && [ "$(node -v | cut -d. -f1)" = "v20" ]; then
    echo "Node $(node -v) is already installed."
else
    curl -fsSL https://deb.nodesource.com/setup_20.x | bash -
    apt-get install -y nodejs
fi

# --- 3. Application user and folders -------------------------------------------------------------------
step "User '$APP_USER' and folders"
if id "$APP_USER" >/dev/null 2>&1; then
    echo "User $APP_USER exists."
else
    useradd --system --shell /bin/bash --home-dir "$APP_HOME" --create-home "$APP_USER"
fi
install -d -o "$APP_USER" -g "$APP_USER" -m 750 "$APP_DIR"
install -d -o "$APP_USER" -g "$APP_USER" -m 750 "$APP_DIR/logs"
install -d -o "$APP_USER" -g "$APP_USER" -m 700 "$APP_HOME/.ssh"
# nginx (www-data) reads the built dashboard and talks to gunicorn's socket through this group.
usermod -aG "$APP_USER" www-data
# If the repository was cloned by another user (for example root), hand it over.
if [ -d "$APP_DIR/.git" ] && [ "$(stat -c %U "$APP_DIR")" != "$APP_USER" ]; then
    chown -R "$APP_USER:$APP_USER" "$APP_DIR"
fi

# --- 4. PostgreSQL ----------------------------------------------------------------------------------------
step "PostgreSQL database and user"
systemctl enable --now postgresql
psql_admin() { sudo -u postgres psql -v ON_ERROR_STOP=1 -tA "$@"; }

if [ "$(psql_admin -c "SELECT 1 FROM pg_roles WHERE rolname='$DB_USER'")" = "1" ]; then
    echo "Database user $DB_USER exists."
    if [ -n "$DB_PASSWORD" ]; then
        psql_admin -c "ALTER ROLE $DB_USER WITH PASSWORD '$DB_PASSWORD'" >/dev/null
        echo "Password of $DB_USER set to the one you gave."
    fi
else
    if [ -z "$DB_PASSWORD" ]; then
        DB_PASSWORD="$(openssl rand -hex 24)"
        GENERATED_PASSWORD=1
    fi
    psql_admin -c "CREATE ROLE $DB_USER WITH LOGIN PASSWORD '$DB_PASSWORD'" >/dev/null
    DB_CREATED=1
fi
if [ "$(psql_admin -c "SELECT 1 FROM pg_database WHERE datname='$DB_NAME'")" != "1" ]; then
    psql_admin -c "CREATE DATABASE $DB_NAME OWNER $DB_USER ENCODING 'UTF8'" >/dev/null
else
    echo "Database $DB_NAME exists."
fi

# --- 5. Redis: localhost only -------------------------------------------------------------------------------
step "Redis (localhost only)"
REDIS_CONF=/etc/redis/redis.conf
if grep -Eq '^bind 127\.0\.0\.1 -::1$' "$REDIS_CONF" && grep -Eq '^protected-mode yes' "$REDIS_CONF"; then
    echo "Redis already bound to localhost."
else
    # Replace the active setting, or add it when the file has none.
    if grep -Eq '^bind ' "$REDIS_CONF"; then sed -i -E 's/^bind .*/bind 127.0.0.1 -::1/' "$REDIS_CONF"; else echo 'bind 127.0.0.1 -::1' >> "$REDIS_CONF"; fi
    if grep -Eq '^protected-mode ' "$REDIS_CONF"; then sed -i -E 's/^protected-mode .*/protected-mode yes/' "$REDIS_CONF"; else echo 'protected-mode yes' >> "$REDIS_CONF"; fi
    systemctl restart redis-server
fi
systemctl enable --now redis-server

# --- 6. Firewall --------------------------------------------------------------------------------------------
step "Firewall"
# Oracle Cloud images ship iptables rules that end with a REJECT rule: ACCEPT rules must go BEFORE it.
open_port() {
    local port="$1" reject_line
    if iptables -C INPUT -p tcp -m state --state NEW --dport "$port" -j ACCEPT 2>/dev/null; then
        echo "iptables: port $port already open."
        return
    fi
    reject_line="$(iptables -L INPUT --line-numbers -n | awk '$2=="REJECT"{print $1; exit}')"
    if [ -n "$reject_line" ]; then
        iptables -I INPUT "$reject_line" -p tcp -m state --state NEW --dport "$port" -j ACCEPT
    else
        iptables -A INPUT -p tcp -m state --state NEW --dport "$port" -j ACCEPT
    fi
    echo "iptables: opened port $port."
}
# Only iptables is used (no ufw: it conflicts with the iptables-persistent / netfilter-persistent that Oracle images ship).
# SSH first, so a mistake here can never lock you out.
open_port 22
open_port 80
open_port 443
netfilter-persistent save

# --- 7. nginx and systemd units -------------------------------------------------------------------------------
step "nginx site"
bash "$SCRIPT_DIR/render_nginx.sh"

step "systemd units"
for unit in gunicorn celery-worker celery-beat; do
    install -m 644 "$REPO_DIR/deploy/systemd/$unit.service" "/etc/systemd/system/fatoora-$unit.service"
done
systemctl daemon-reload
systemctl enable fatoora-gunicorn fatoora-celery-worker fatoora-celery-beat
# Group membership of www-data only applies to a freshly started nginx.
systemctl restart nginx

# --- 8. Cron: nightly database backup --------------------------------------------------------------------------
step "Nightly database backup"
install -m 644 "$REPO_DIR/deploy/cron/fatoora-backup" /etc/cron.d/fatoora-backup

# --- Summary ----------------------------------------------------------------------------------------------------
printf '\n============================================================\n'
echo "Server setup finished."
if [ "$DB_CREATED" = "1" ]; then
    echo
    echo "Database user '$DB_USER' was created."
    if [ "$GENERATED_PASSWORD" = "1" ]; then
        echo "Its password was generated. It is shown HERE ONLY, copy it now:"
        echo
        echo "    $DB_PASSWORD"
        echo
    fi
    echo "Put this line in $APP_DIR/.env:"
    echo
    echo "    DATABASE_URL=postgres://$DB_USER:$DB_PASSWORD@127.0.0.1:5432/$DB_NAME"
    echo
else
    echo "The database user already existed, so no password is shown (use the one in your .env)."
fi
echo "Next: fill in $APP_DIR/.env (template: deploy/env.production.example), then run deploy/scripts/deploy.sh"
printf '============================================================\n'
