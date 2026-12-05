#!/usr/bin/env bash
# Deploy the current main branch on the server: pull, build, migrate, restart. Run from the repo folder:  ./deploy/deploy.sh
# Needs a filled-in .env next to docker-compose.prod.yml (see deploy/README.md).
set -euo pipefail
cd "$(dirname "$0")/.."

COMPOSE="docker compose -f docker-compose.prod.yml --env-file .env"
BRANCH="${1:-main}"

[ -f .env ] || { echo "no .env here: copy .env.example to .env and fill it in (deploy/README.md)"; exit 1; }

echo "== pull $BRANCH"
git fetch --quiet origin "$BRANCH"
git checkout --quiet "$BRANCH"
git pull --quiet --ff-only origin "$BRANCH"
git log -1 --oneline

echo "== build"
$COMPOSE build --pull

echo "== database and cache"
$COMPOSE up -d db cache

echo "== migrate"
# the API also migrates when it starts; doing it first means a broken migration stops the deploy with the old API still up
$COMPOSE run --rm --no-deps api python backend/scripts/migrate.py

echo "== restart"
$COMPOSE up -d --remove-orphans

echo "== wait for health"
for _ in $(seq 1 40); do
  if $COMPOSE exec -T api python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4)" 2>/dev/null; then
    $COMPOSE ps
    echo "deployed $(git rev-parse --short HEAD)"
    exit 0
  fi
  sleep 3
done
echo "the API did not become healthy: $COMPOSE logs --tail 80 api"
exit 1
