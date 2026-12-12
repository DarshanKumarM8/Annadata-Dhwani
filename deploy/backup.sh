#!/usr/bin/env bash
# Nightly backup of the database and the photos (D6.3). Run from anywhere; cron line in docs/RUNBOOK.md.
# Keeps BACKUP_KEEP_DAYS (14) days in BACKUP_DIR (./backups). Set BACKUP_REMOTE in .env to an rclone target
# (for example oci:annadata-backups) to also copy them off the server. The files hold personal data: keep them private.
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077

COMPOSE="${COMPOSE:-docker compose -f docker-compose.prod.yml --env-file .env}"
setting() { [ -f .env ] && sed -n "s/^$1=//p" .env | tail -1 | tr -d '\r"' || true; }
DIR="${BACKUP_DIR:-$(setting BACKUP_DIR)}"; DIR="${DIR:-backups}"
KEEP="${BACKUP_KEEP_DAYS:-$(setting BACKUP_KEEP_DAYS)}"; KEEP="${KEEP:-14}"
REMOTE="${BACKUP_REMOTE:-$(setting BACKUP_REMOTE)}"
stamp="$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -p "$DIR"
trap 'rm -f "$DIR"/*.part' EXIT

$COMPOSE exec -T db pg_dump -U postgres -Fc annadata > "$DIR/db-$stamp.dump.part"
$COMPOSE exec -T db pg_restore --list < "$DIR/db-$stamp.dump.part" > /dev/null     # unreadable dump: fail now, not on the day it is needed
$COMPOSE exec -T api tar -C /srv -czf - media > "$DIR/media-$stamp.tar.gz.part"
tar -tzf "$DIR/media-$stamp.tar.gz.part" > /dev/null
mv "$DIR/db-$stamp.dump.part" "$DIR/db-$stamp.dump"
mv "$DIR/media-$stamp.tar.gz.part" "$DIR/media-$stamp.tar.gz"

find "$DIR" -maxdepth 1 \( -name 'db-*.dump' -o -name 'media-*.tar.gz' \) -mtime "+$KEEP" -delete
echo "backup $stamp: $(du -h "$DIR/db-$stamp.dump" | cut -f1) database, $(du -h "$DIR/media-$stamp.tar.gz" | cut -f1) photos"

if [ -n "$REMOTE" ]; then
  rclone copy "$DIR" "$REMOTE" --include 'db-*.dump' --include 'media-*.tar.gz'
  rclone delete "$REMOTE" --min-age "${KEEP}d" --include 'db-*.dump' --include 'media-*.tar.gz'
  echo "copied to $REMOTE"
else
  echo "WARNING: BACKUP_REMOTE is not set, so this backup exists only on this server"
fi
