#!/usr/bin/env bash
# Start LGOS with the FICTIONAL demo government (local machine or GitHub Codespaces).
# Usage: ./scripts/demo-up.sh
set -euo pipefail
cd "$(dirname "$0")/.."

if [ ! -f .env ]; then
  pw=$(openssl rand -hex 16)
  key=$(openssl rand -hex 32)
  sed -e "s/^POSTGRES_PASSWORD=.*/POSTGRES_PASSWORD=${pw}/" -e "s/^LGOS_SECRET_KEY=.*/LGOS_SECRET_KEY=${key}/" .env.example > .env
  chmod 600 .env
  echo "created .env with a random database password"
fi

docker compose up -d --build

echo "waiting for the API to become ready..."
for _ in $(seq 1 120); do
  if docker compose exec -T api python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/readyz', timeout=3)" >/dev/null 2>&1; then
    ready=1; break
  fi
  sleep 2
done
[ "${ready:-0}" = 1 ] || { echo "API not ready - see: docker compose logs api"; exit 1; }

docker compose exec -T api python -m app.cli seed-demo || echo "(demo data was already loaded - nothing to do)"

port=$(grep -E '^LGOS_HTTP_PORT=' .env | cut -d= -f2 | tr -d ' ' || true)
echo
echo "LGOS is running:  http://localhost:${port:-8080}"
echo "staff:   user governor   password Demo#Valley2026   (fictional demo data)"
echo "portal:  http://localhost:${port:-8080}/portal   citizen1@demo.example / Demo#Valley2026"
