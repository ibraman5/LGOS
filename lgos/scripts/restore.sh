#!/bin/sh
# Restore a dump into the running database (DESTROYS current data). Usage: ./scripts/restore.sh backups/lgos-YYYYmmdd-HHMMSS.dump
set -eu
FILE=${1:?dump file}
echo "This replaces ALL data in the lgos database with $FILE. Type RESTORE to continue:"; read -r ok; [ "$ok" = "RESTORE" ] || exit 1
docker compose stop api
docker compose exec -T db psql -U lgos -d postgres -c "DROP DATABASE IF EXISTS lgos WITH (FORCE);" -c "CREATE DATABASE lgos;"
docker compose exec -T db pg_restore -U lgos -d lgos "/backups/$(basename "$FILE")"
docker compose start api
docker compose exec -T api python -m app.cli verify-audit
