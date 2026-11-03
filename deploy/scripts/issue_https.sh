#!/usr/bin/env bash
# Get a free Let's Encrypt certificate for both hostnames and turn on HTTPS in nginx.
#
#   sudo bash deploy/scripts/issue_https.sh you@example.com
#
# Reads DOMAIN_API and DOMAIN_APP from the environment or from /srv/fatoora-connect/.env.
# Before running it: the two hostnames must already point to this server and ports 80 and 443 must be open
# (Oracle security list, see DEPLOY.md). Certbot renews the certificate by itself (systemd timer).
set -euo pipefail

APP_DIR=/srv/fatoora-connect
EMAIL="${1:-${CERTBOT_EMAIL:-}}"

if [ "$(id -u)" -ne 0 ]; then
    echo "Run this script with sudo." >&2
    exit 1
fi
if [ -z "$EMAIL" ]; then
    echo "Usage: sudo bash deploy/scripts/issue_https.sh you@example.com" >&2
    exit 1
fi

env_value() { grep -E "^$1=" "$APP_DIR/.env" 2>/dev/null | tail -n 1 | cut -d= -f2- | sed -e 's/^["'\'']//' -e 's/["'\'']$//' || true; }
DOMAIN_API="${DOMAIN_API:-$(env_value DOMAIN_API)}"
DOMAIN_APP="${DOMAIN_APP:-$(env_value DOMAIN_APP)}"
if [ -z "$DOMAIN_API" ] || [ -z "$DOMAIN_APP" ]; then
    echo "DOMAIN_API and DOMAIN_APP must be set (in $APP_DIR/.env or in the environment)." >&2
    exit 1
fi

nginx -t

# One certificate for both names. --redirect sends all HTTP traffic to HTTPS. --keep-until-expiring makes
# running the script again harmless (nothing is requested while the certificate is still valid).
certbot --nginx \
    --non-interactive --agree-tos --no-eff-email \
    --email "$EMAIL" \
    --redirect --keep-until-expiring \
    -d "$DOMAIN_API" -d "$DOMAIN_APP"

nginx -t
systemctl reload nginx

echo
echo "HTTPS is on. Renewal is automatic. Check the timer with:  systemctl list-timers certbot.timer"
echo "Test the renewal without changing anything with:          sudo certbot renew --dry-run"
echo "Dashboard: https://$DOMAIN_APP    API health: https://$DOMAIN_API/api/health/"
