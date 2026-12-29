#!/bin/sh
# Apply migrations before starting the API so a fresh `docker compose up` is usable immediately.
# Set SKIP_MIGRATIONS=1 for one-off commands (e.g. running tests) that manage the schema themselves.
set -e

if [ "${SKIP_MIGRATIONS:-0}" != "1" ]; then
  alembic upgrade head
fi

exec "$@"
