#!/bin/sh
# Daily backup: compressed custom-format dump into ./backups (mounted in the db container).
# cron example:  15 2 * * *  cd /opt/lgos && ./scripts/backup.sh >> /var/log/lgos-backup.log 2>&1
set -eu
STAMP=$(date +%Y%m%d-%H%M%S)
docker compose exec -T db pg_dump -U lgos -d lgos -Fc -f "/backups/lgos-$STAMP.dump"
docker compose exec -T api python -m app.cli verify-audit > "backups/audit-verify-$STAMP.json"
# attachments and generated reports (uploads volume)
docker compose exec -T api tar czf - -C /data/uploads . > "backups/uploads-$STAMP.tgz"
find backups -name 'lgos-*.dump' -mtime +30 -delete
find backups -name 'uploads-*.tgz' -mtime +30 -delete
echo "backup ok: backups/lgos-$STAMP.dump"
