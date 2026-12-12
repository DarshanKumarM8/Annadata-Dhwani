#!/usr/bin/env bash
# Put a backup back (D6.3): REPLACES the database and adds the photos.
#   ./deploy/restore.sh latest --yes            or   ./deploy/restore.sh 20261213T020000Z --yes
# On a new server: clone the repo, restore .env, then run this; it fetches from BACKUP_REMOTE if the files are not here.
set -euo pipefail
cd "$(dirname "$0")/.."

COMPOSE="${COMPOSE:-docker compose -f docker-compose.prod.yml --env-file .env}"
setting() { [ -f .env ] && sed -n "s/^$1=//p" .env | tail -1 | tr -d '\r"' || true; }
DIR="${BACKUP_DIR:-$(setting BACKUP_DIR)}"; DIR="${DIR:-backups}"
REMOTE="${BACKUP_REMOTE:-$(setting BACKUP_REMOTE)}"
stamp="${1:-}"
[ -n "$stamp" ] && [ "${2:-}" = "--yes" ] || { echo "usage: $0 <latest|stamp> --yes   (this overwrites the database)"; exit 2; }

mkdir -p "$DIR"
if [ -n "$REMOTE" ] && { [ "$stamp" = latest ] || [ ! -f "$DIR/db-$stamp.dump" ]; }; then
  rclone copy "$REMOTE" "$DIR" --include 'db-*.dump' --include 'media-*.tar.gz'
fi
if [ "$stamp" = latest ]; then
  newest="$(ls "$DIR"/db-*.dump 2>/dev/null | sort | tail -1)"
  [ -n "$newest" ] || { echo "no backups in $DIR"; exit 1; }
  stamp="${newest##*/db-}"; stamp="${stamp%.dump}"
fi
db="$DIR/db-$stamp.dump"; media="$DIR/media-$stamp.tar.gz"
[ -f "$db" ] && [ -f "$media" ] || { echo "missing $db or $media"; exit 1; }

echo "== restoring $stamp"
$COMPOSE up -d --wait db cache
$COMPOSE stop api
$COMPOSE exec -T db dropdb -U postgres --if-exists --force annadata
$COMPOSE exec -T db createdb -U postgres -T template0 annadata
$COMPOSE exec -T db pg_restore -U postgres -d annadata --no-owner --exit-on-error < "$db"
$COMPOSE run --rm --no-deps -T api tar -C /srv -xzf - < "$media"
$COMPOSE exec -T cache valkey-cli flushall > /dev/null            # sessions and counters from before the restore are wrong now
# shellcheck disable=SC2086
$COMPOSE up -d --wait ${SERVICES:-}
echo "restored $stamp"
