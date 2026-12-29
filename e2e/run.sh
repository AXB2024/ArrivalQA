#!/bin/sh
# Start a temporary copy of the application, fill it with the demo data, run the browser
# tests and remove it again. Extra arguments go to Playwright: sh e2e/run.sh -g "owner"
set -eu
cd "$(dirname "$0")/.."

compose() {
  docker compose -p arrival-qa-e2e -f docker-compose.yml -f docker-compose.e2e.yml "$@"
}

finish() {
  status=$?
  if [ "$status" -ne 0 ]; then compose logs --tail 40 backend frontend || true; fi
  compose down --volumes --remove-orphans >/dev/null 2>&1 || true
  exit "$status"
}
trap finish EXIT
trap 'exit 130' INT TERM

compose down --volumes --remove-orphans >/dev/null 2>&1 || true # left over from a killed run
compose build --quiet
compose up -d --wait frontend

seed() { compose exec -T backend python -m "$@"; }
seed seed.users >/dev/null
seed seed.destinations
seed simulator --trips 300 --seed 42
seed app.modules.clustering.cli
seed seed.regression

compose run --rm tests npx playwright test "$@"
