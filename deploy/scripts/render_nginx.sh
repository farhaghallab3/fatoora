#!/usr/bin/env bash
# Installs the nginx site for Fatoora Connect from deploy/nginx/fatoora.conf.
#
#   sudo DOMAIN_API=api.example.com DOMAIN_APP=app.example.com bash deploy/scripts/render_nginx.sh
#
# Without DOMAIN_API / DOMAIN_APP the sslip.io names for this server's IP are used.
# The installed file is left alone if it already exists (certbot edits it to add HTTPS). To overwrite it
# on purpose, for example after changing the domain, run with FORCE_NGINX=1.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
NGINX_SRC="$SCRIPT_DIR/../nginx"
TARGET=/etc/nginx/sites-available/fatoora.conf

DOMAIN_API="${DOMAIN_API:-api.207-127-103-224.sslip.io}"
DOMAIN_APP="${DOMAIN_APP:-app.207-127-103-224.sslip.io}"
export DOMAIN_API DOMAIN_APP

if [ "$(id -u)" -ne 0 ]; then
    echo "Run this script with sudo." >&2
    exit 1
fi

# The security headers are shared and carry no per-server values: always refresh them.
install -d /etc/nginx/snippets
install -m 644 "$NGINX_SRC/fatoora-security.conf" /etc/nginx/snippets/fatoora-security.conf

if [ -f "$TARGET" ] && [ "${FORCE_NGINX:-0}" != "1" ]; then
    echo "nginx: $TARGET already exists, keeping it (certbot may have edited it). Use FORCE_NGINX=1 to overwrite."
else
    # shellcheck disable=SC2016  # the single quotes are intended: envsubst must see the literal ${...} names
    envsubst '${DOMAIN_API} ${DOMAIN_APP}' < "$NGINX_SRC/fatoora.conf" > "$TARGET"
    chmod 644 "$TARGET"
    echo "nginx: wrote $TARGET for $DOMAIN_API and $DOMAIN_APP"
fi

ln -sf "$TARGET" /etc/nginx/sites-enabled/fatoora.conf
rm -f /etc/nginx/sites-enabled/default

nginx -t
systemctl reload nginx 2>/dev/null || systemctl restart nginx
echo "nginx: configuration is valid and loaded."
