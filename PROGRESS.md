# Arrival QA — Progress

Last verified 2026-12-29: stack healthy (Valhalla included), `make test` 383 passed, `make test-frontend` 17 passed, `make test-e2e` 19 passed, `make lint` clean, migrations at
`0003`. Dev DB holds 12 seeded destinations, 300 simulated trips (seed 42) with a verdict each (298 agree with the simulator's
labels), 89 auto-detected incidents, 1 clustering run, 5 routing configurations, 34 regression tests, 12 regression runs and
3 replays. Decisions and their reasons live in `docs/decisions.md`; scope in `docs/requirements.md`.

## Step status
| Step | Status |
|---|---|
| 1 Scaffolding + Docker | Done |
| 2 Models + migrations | Done |
| 3 Auth + authorization | Done |
| 4 Trips + telemetry simulator | Done |
| 5 Incidents + arrival validation | Done |
| 6 Geographic clustering | Done |
| 7 Routing + regression testing | Done |
| 8 Frontend dashboard + maps | Done |
| 9 Automated testing + CI | Done locally; the workflow hasn't run on GitHub yet |
| 10 End-to-end verification + documentation | Done |

## What exists (steps 1–10)
- App entry and wiring: `backend/app/main.py`, `backend/app/api/v1/router.py`, shared dependencies `backend/app/api/deps.py`.
- Shared core: `backend/app/core/` (config, database, errors, logging, middleware, enums, security, pagination).
- Schema: all 19 tables as models in `backend/app/modules/*/models.py` (registered in `backend/app/db/models.py`); migrations in `backend/alembic/versions/` (`0001` extensions, `0002` schema, `0003` Step 7 columns).
- Endpoints so far: `/api/v1/health`, `/health/ready`, `/auth/register`, `/auth/login`, `/auth/me`, `/users`, `/users/{id}`,
  `/vehicles` (POST, GET), `/vehicles/{id}` (GET, PATCH), `/trips`, `/trips/{id}`, `/trips/{id}/track`, `/telemetry/trips` (POST, `X-Ingest-Key`),
  `/destinations`, `/destinations/{id}`, `/incidents` (POST owners, GET), `/incidents/{id}` (GET, PATCH engineers),
  `/trips/{id}/validation` (GET, POST engineers), `/validations`, `/validations/{id}`, `/validations/thresholds`, `/validations/simulation-agreement`,
  `/clustering/runs` (POST engineers, GET), `/clustering/runs/latest`, `/clustering/runs/{id}`, `/clusters`, `/clusters/{id}`,
  `/routing/configurations` (POST QA, GET), `/routing/configurations/{id}`, `/trips/{id}/replays` (POST engineers, GET), `/route-computations/{id}`,
  `/regression/tests` (POST QA, GET), `/regression/tests/{id}` (GET, PATCH QA), `/regression/runs` (POST QA, GET), `/regression/runs/{id}`, `/regression/runs/{id}/comparisons`,
  `/analytics/overview`, `/users/engineers` (both engineers and managers).
- Step 4 code: `backend/app/modules/{vehicles,trips,telemetry}/` (schemas, repository, service, router), `app/core/geo.py`
  (points ↔ PostGIS), `app/modules/destinations/repository.py` (existence check only), `require_ingest_key` in `app/api/deps.py`.
- Seed data: `backend/seed/fetch_osm.py` (one-time Overpass fetch → `seed/data/osm_hospitals_raw.json`),
  `seed/build_destinations.py` (curation table → `seed/data/destinations.geojson`), `seed/destinations.py` (loader), `seed/ids.py` (uuid5 ids).
- Simulator: `backend/simulator/` (`fleet.py` versions and vehicles, `scenarios.py` ground-truth labels, `track.py` GPS tracks, `client.py`, `__main__.py`).
- Step 5 code: `app/modules/destinations/` (read API), `app/modules/validation/` (`thresholds.py` engine version and defaults,
  `facts.py` PostGIS measurements, `engine.py` pure rules, `service.py` storing verdicts, `detection.py` verdict + auto incident,
  `backfill.py` for `make validate`), `app/modules/incidents/` (reports, idempotency, lifecycle, history), `app/core/geojson.py`.
  Ingest (`telemetry/service.py`) now validates each new trip in the same transaction.
- Step 6 code: `app/modules/clustering/` (`repository.py` PostGIS DBSCAN SQL, `service.py` runs and snapshots, `router.py`, `cli.py` for `make cluster`).
- Step 7 code: `app/modules/routing/` (`engines.py` Valhalla + fixture clients, `stops.py` curb-stop model, `fixtures/*.json` three simulated builds,
  `service.py` route cache, replay and configurations), `app/modules/regression/` (tests, runs, comparisons), `PointSource` in `validation/facts.py`,
  `seed/build_routing_fixtures.py` (rebuilds the fixtures), `seed/regression.py` (`make seed-regression`).
- Step 8 backend: `app/modules/analytics/` (metrics), `app/core/versions.py` (version ordering, shared with clustering), engineer names in `app/modules/users/`.
- Demo accounts: `backend/seed/users.py` (owner@, nav.engineer@, qa.engineer@, manager@example.com).
- Tests: `backend/tests/unit/` (no DB) and `backend/tests/integration/` (PostGIS; factories in `factories.py`, a metre-based test hospital in `site.py`,
  `api` client fixture and a fake-Valhalla `valhalla` fixture in `conftest.py`, the fake itself in `fake_routing.py`).
- Frontend (`frontend/src/`): `App.tsx` (routes and login gate), `api/` (client, `useApi` hook), `auth/` (session, `permissions.ts`), `types/` (mirrors the Pydantic schemas),
  `components/` (`MapView.tsx` is the only MapLibre code), `lib/` (formatting, `mapLayers.ts` map symbols, lifecycle rules), `pages/` (one file per page). Unit tests sit next to the code as `*.test.ts`.
- CI: `.github/workflows/ci.yml` (four jobs). Browser tests: `e2e/` (Playwright), `e2e/run.sh`, `docker-compose.e2e.yml`. Pinned Python versions: `backend/constraints.txt`.

## Commands
- Start: `make up` (needs Docker Desktop running and `.env` from `.env.example`). Stop: `make down`.
- API docs: http://localhost:8000/docs · Frontend: http://localhost:5173
- Tests: `make test` (all, against `arrival_qa_test`) · `make test-unit` · `make test-frontend` · `make coverage` · Lint: `make lint`
- Browser tests: `make test-e2e` (about 90 s; its own temporary stack, the dev stack and data are not touched). One test: `sh e2e/run.sh -g "owner"`.
  The first run downloads a 3.6 GB browser image. Failures leave screenshots and traces in `e2e/test-results/`.
- After changing `backend/pyproject.toml`: `make lock-backend`, `make up`, then `make test` and `make lint`. After changing the Playwright version, change it in `e2e/package.json` and `e2e/Dockerfile` together.
- Seed demo users: put `SEED_USER_PASSWORD` in `.env`, run `docker compose up -d backend`, then `make seed-users`.
- Seed destinations: `make seed-destinations` (safe to re-run). Then simulate: `make simulate` (`trips=300 seed=42`);
  re-running the same seed replays. Without sending: `docker compose exec backend python -m simulator --dry-run /tmp/trips.jsonl`.
- Rebuild the destinations file after editing the curation table: `docker compose exec backend python -m seed.build_destinations`
  (re-fetching OSM, `python -m seed.fetch_osm`, is only needed for new hospitals; it changes the raw file).
- New migration: `make revision m="message"`, review the file, then `make migrate`.
- Validate stored trips that have no verdict yet and print agreement with the simulator: `make validate` (safe to re-run).
- Cluster open incidents: `make cluster` (`eps=25 min_points=3`; same input reuses the stored run).
- Routing engine: `make up-routing` (or `docker compose --profile routing up -d valhalla`); tiles live in the `valhalla_data_v2` volume, so later starts take seconds.
  The dev `.env` has `VALHALLA_URL=http://valhalla:8002`; without Valhalla, Valhalla replays and runs return 503 and fixture configurations still work.
- Seed routing configurations and 34 regression tests: `make seed-regression` (after `make simulate` and `make seed-users`; safe to re-run).
- Rebuild the routing fixtures after changing the simulator's hotspots or regressions: `docker compose exec backend python -m seed.build_routing_fixtures`.
- Database shell: `make psql`.

## Known issues, workarounds, unfinished work
- **After changing `package.json`, use `make up`.** It passes `-V` so the container gets the new packages; plain `docker compose up --build` keeps the old ones.
- **The map background needs internet** (OpenFreeMap). Without it, maps show the data on a plain background. `VITE_MAP_STYLE_URL` changes the source.
- **Harmless map warning.** The browser console shows "Expected value to be of type number, but found null", which appears only when the OpenFreeMap background is loaded.
- **Docker stopped responding once during Step 8** (OrbStack hung, cause unknown). `orbctl stop`, `orbctl start`, then `docker compose --profile routing start` fixed it, with no data lost.
- **Nothing is committed and there is no GitHub remote yet.** `git init` is done (branch `main`). CI first runs after the first push.
- **Demo-account password.** `.env` now has a `SEED_USER_PASSWORD`; if logging in with it fails, run `make seed-users` to apply it to the demo accounts.
- **`make` targets need the stack running.** After a reboot, start Docker Desktop and run `make up` first.
- **Valhalla image pinned by digest** (D-7.14); updating it, or re-downloading the NorCal extract, changes map versions and every cached route is recomputed.
- **Valhalla needs `infra/valhalla/admin-boundaries.osm.pbf`** (D-7.18); without the country outline it treats roads as left-hand traffic. The old, wrong map is still in the unused `arrival-qa_valhalla_data` volume (2.2 GB).
- **DB init script only runs on a fresh volume.** Re-running it means `docker compose down -v`, which wipes dev data.
- **Harmless test warning.** Every run shows Starlette's warning that `httpx` with `TestClient` is deprecated.
- **Kept out of git:** `volume.tar.gz` (a raw database copy with password hashes; delete it if you don't need it), `.claude/settings.local.json`, `.qodo/`.
- **Host-side tests need a virtualenv.** None exists now (the scratch one was cleared), so run tests through Docker.
- **San Francisco General has no frontage line.** Its main entrance is about 95 m from the nearest named street, so the wrong-side-of-the-road check is off there (D-4.22). See Open questions in `docs/decisions.md`.
- **Dev DB recreated 2026-12-29** with the new entrances (300 trips, seed 42, no conflicts). The previous one is kept in the same Postgres server as `arrival_qa_old_entrances`; drop it when it is no longer needed.
- **The real-street baseline is `valhalla-auto-same-side`** (D-7.19), which passes all 34 regression tests. `valhalla-auto` shows 3 new failures against it (two at UCSF Mount Zion, one at CPMC Davies): it may arrive with the entrance across a two-way street.
- **Stop model changes need a new `STOP_MODEL_VERSION`** (`routing/stops.py`, D-7.17), so cached Valhalla routes are computed again.
- **Changing the simulator changes old payloads.** After editing `simulator/` or the destinations file, re-running an already-ingested seed reports 409 conflicts; use a new seed or a fresh DB.
- **Live-check data is in the old DB.** The vehicle `LIVE-CHECK-0001` of `owner@example.com` and its incident report (under investigation) are only in `arrival_qa_old_entrances`.
- **Engine rule changes need a new `ENGINE_VERSION`.** Verdicts are reused per engine version and thresholds; after changing `validation/engine.py` or a default in
  `thresholds.py`, bump the version and run `make validate`.
- **Two expected engine/simulator disagreements.** 2 of 300 dev trips (`incorrect_arrival` landing inside a car park radius) read as alternates; Kaiser Geary's
  two doors 5.6 m apart can do the same to a success trip. Both are explained in D-5.5 and D-5.22 and in Open questions.

## Step 7 summary (routing integration and regression testing) — done
- Verified 2026-12-28: `make lint` clean, `make test` 307 passed (45 new unit tests, 15 new integration tests; no test calls real Valhalla).
- Live check with real Valhalla (3.9.3, NorCal): replays with both Valhalla configs and a fixture 201, repeat 200 `created: false`;
  regression runs on the 34 seeded tests: fixture 44.0→48.2 8 new failures (Kaiser Geary, Van Ness), 48.2→50.0 12 resolved,
  `valhalla-auto`→`valhalla-auto-same-side` 9 new failures; owners 403, managers 403 on replay, navigation engineers 403 on runs.
  With Valhalla stopped: replay and run 503 `ROUTING_ENGINE_UNAVAILABLE` (failed run recorded), fixture replay still 201, readiness "degraded".
- Decisions D-7.1 to D-7.16 in `docs/decisions.md`; five Step 7 open questions there.

## Step 8 summary (frontend dashboard and interactive maps) — done
- Verified 2026-12-28: `make test` 320 passed (13 new), `make test-frontend` 17 passed, `make lint` clean, production build succeeds.
- Checked in Chromium with all four demo roles, on a throwaway copy of the dev DB: every page, map selection, reporting (with an expired session and a lost answer, stored once),
  assigning and moving an incident, a stale-version conflict, replay with a fixture and Valhalla, creating and retiring a test, a regression run (44.0→48.2: 8 new failures),
  updating clusters, the map without its background, and four pages at phone width.
- Not checked in the browser: other browsers, the message shown when Valhalla is down, and registering a first vehicle.
- Decisions D-8.1 to D-8.15 in `docs/decisions.md`; open questions there.

## Step 9 summary (automated testing and CI) — done locally
- 54 new backend tests: the `make validate` and `make cluster` commands, every list filter, and a login check on every API route.
- Each CI job's commands were run on 2026-12-28 from a clean copy of the files git would commit, in fresh containers: all pass. `actionlint` accepts the workflow.
- With the map sizing fix (D-8.10) removed on purpose, the browser suite failed on exactly its two tests for it.
- Not verified: the workflow on GitHub itself (runner, caching, artifact upload), and the images on x86 (checked on an ARM Mac).
- Decisions D-9.1 to D-9.9 in `docs/decisions.md`.

## Step 10 summary (end-to-end verification and documentation) — done
- `README.md` rewritten (how it works per role, running the project, limitations) and `docs/architecture.md` added (diagrams, schema, API, security, trade-offs, metrics).
- Verified 2026-12-29 by following the README's commands on a clean copy in a separate Compose project: setup, all seed commands, login for four roles, report to resolved,
  a stale edit (409), clusters, replay with all five configurations, and regression runs (44.0→48.2: 8 new failures; 48.2→50.0: 12 resolved; Valhalla default→same side: 9 new failures).
- All diagrams were rendered with Mermaid 11, the example requests checked against the Pydantic schemas, and links and decision numbers checked.
- Not verified: how GitHub itself displays the documents, and the first-time Valhalla map build (done in Step 7, not repeated).
- Decisions D-10.1 to D-10.5 in `docs/decisions.md`; open questions there.
- Next: first commit and push, so CI runs on GitHub.
