#!/usr/bin/env bash
# Daily PostgreSQL backup: a compressed pg_dump in /var/backups/fatoora, the newest 14 days kept.
# Run by cron (deploy/cron/fatoora-backup, installed by setup_server.sh). You can also run it by hand:
#
#   sudo bash /srv/fatoora-connect/deploy/scripts/backup_db.sh
#
# IMPORTANT: a backup holds customers' ZATCA private keys in ENCRYPTED form. It is useless without
# FIELD_ENCRYPTION_KEY, and that key is NOT in the backup. Keep a copy of the key off the server (DEPLOY.md, section 7),
# and copy these backup files off the server too (a server that dies takes its own backups with it).
set -euo pipefail

BACKUP_DIR="${BACKUP_DIR:-/var/backups/fatoora}"
KEEP_DAYS="${KEEP_DAYS:-14}"
DB_NAME="${DB_NAME:-fatoora}"

if [ "$(id -u)" -ne 0 ]; then
    echo "Run this script as root (sudo)." >&2
    exit 1
fi

umask 077
cd /   # the postgres user must not start inside a folder it cannot read
install -d -m 700 "$BACKUP_DIR"

stamp="$(date +%Y-%m-%d_%H%M%S)"
final="$BACKUP_DIR/${DB_NAME}_${stamp}.sql.gz"
partial="$final.partial"
trap 'rm -f "$partial"' EXIT

# Dump as the postgres OS user (peer authentication, no password needed).
sudo -u postgres pg_dump --no-owner --dbname="$DB_NAME" | gzip -9 > "$partial"
gzip -t "$partial"                                   # the archive must be readable
[ "$(stat -c %s "$partial")" -gt 200 ] || { echo "Backup is suspiciously small, refusing to keep it." >&2; exit 1; }
mv "$partial" "$final"
echo "$(date -Is) backup written: $final ($(du -h "$final" | cut -f1))"

# Remove backups older than KEEP_DAYS days.
find "$BACKUP_DIR" -maxdepth 1 -type f -name "${DB_NAME}_*.sql.gz" -mtime "+$KEEP_DAYS" -print -delete
