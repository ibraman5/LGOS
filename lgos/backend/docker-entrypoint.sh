#!/bin/sh
# Apply database migrations before the API starts (idempotent). Set LGOS_SKIP_MIGRATIONS=1 to disable.
set -e
if [ "${LGOS_SKIP_MIGRATIONS:-0}" != "1" ]; then
  alembic upgrade head
fi
exec "$@"
