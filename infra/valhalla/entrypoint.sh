#!/usr/bin/env bash
# Build Valhalla's boundary database, then hand over to the image's own entrypoint.
#
# Valhalla reads the driving side from country and state boundaries. A regional extract such
# as NorCal cuts those boundaries off, so the image's own admin build finds none and every
# road is treated as left-hand traffic. admin-boundaries.osm.pbf holds just the United States
# and California outlines (OpenStreetMap relations 148838 and 165475,
# © OpenStreetMap contributors, ODbL).
set -euo pipefail

admin_db=/custom_files/admins.sqlite

if [ ! -f "$admin_db" ]; then
  echo "INFO: Building the boundary database"
  building=/tmp/admins.sqlite
  valhalla_build_config --mjolnir-admin "$building" > /tmp/admin-config.json
  # It logs an error for every country that isn't in the file; the check below is what counts.
  valhalla_build_admins -c /tmp/admin-config.json /boundaries/admin-boundaries.osm.pbf \
    > /tmp/admin-build.log 2>&1 || { tail -20 /tmp/admin-build.log; exit 1; }
  python3 - "$building" <<'PY'
import sqlite3, sys
rows = sqlite3.connect(sys.argv[1]).execute("SELECT name, drive_on_right FROM admins").fetchall()
print("INFO: Boundaries (name, drive_on_right):", rows)
sys.exit(0 if len(rows) == 2 and all(right == 1 for _, right in rows) else 1)
PY
  mv "$building" "$admin_db"
fi

exec /valhalla/scripts/docker-entrypoint.sh "$@"
