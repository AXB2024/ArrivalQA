.PHONY: help env up up-routing down logs migrate revision seed-users seed-destinations simulate validate cluster seed-regression test test-unit test-frontend test-e2e coverage lint lock-backend psql

COMPOSE := docker compose

help:
	@echo "make env         - create .env from .env.example (if missing)"
	@echo "make up          - build and start db, backend, frontend"
	@echo "make up-routing  - same, plus the Valhalla routing engine"
	@echo "make down        - stop all services"
	@echo "make migrate     - apply database migrations"
	@echo "make revision m='message' - autogenerate a migration"
	@echo "make seed-users  - create/refresh one demo account per role (SEED_USER_PASSWORD)"
	@echo "make seed-destinations - load SF hospitals and entrances from seed/data"
	@echo "make simulate    - generate and ingest simulated trips (trips=300 seed=42)"
	@echo "make validate    - validate stored trips not yet validated; compare with sim labels"
	@echo "make seed-regression - routing configurations + 30+ regression tests (after simulate, seed-users)"
	@echo "make cluster     - cluster open incidents by location (eps=25 min_points=3)"
	@echo "make test        - run the backend test suite in the backend container"
	@echo "make coverage    - the same, with a coverage report (fails under 95%)"
	@echo "make test-e2e    - browser tests in a separate, temporary stack"
	@echo "make test-frontend - run the frontend unit tests"
	@echo "make lint        - ruff + mypy (backend), tsc (frontend)"

env:
	@test -f .env || (cp .env.example .env && echo "Created .env - review the secrets in it.")

# -V recreates the frontend's node_modules volume, which would otherwise keep the packages
# from before a package.json change. Named volumes (the database, map tiles) are not touched.
up: env
	$(COMPOSE) up --build -V -d
	@echo "API docs: http://localhost:8000/docs   Frontend: http://localhost:5173"

up-routing: env
	$(COMPOSE) --profile routing up --build -V -d

down:
	$(COMPOSE) --profile routing down

logs:
	$(COMPOSE) logs -f backend

migrate:
	$(COMPOSE) exec backend alembic upgrade head

revision:
	$(COMPOSE) exec backend alembic revision --autogenerate -m "$(m)"

seed-users:
	$(COMPOSE) exec backend python -m seed.users

seed-destinations:
	$(COMPOSE) exec backend python -m seed.destinations

trips ?= 300
seed ?= 42
simulate:
	$(COMPOSE) exec backend python -m simulator --trips $(trips) --seed $(seed)

validate:
	$(COMPOSE) exec backend python -m app.modules.validation.backfill

eps ?= 25
min_points ?= 3
cluster:
	$(COMPOSE) exec backend python -m app.modules.clustering.cli --eps $(eps) --min-points $(min_points)

seed-regression:
	$(COMPOSE) exec backend python -m seed.regression

test:
	$(COMPOSE) exec backend sh -c 'DATABASE_URL="$$TEST_DATABASE_URL" pytest -q'

coverage:
	$(COMPOSE) exec backend sh -c 'DATABASE_URL="$$TEST_DATABASE_URL" pytest -q --cov'

# Its own Compose project and database, removed afterwards; the dev stack is not touched.
test-e2e: env
	sh e2e/run.sh

test-unit:
	$(COMPOSE) exec backend pytest -q tests/unit

test-frontend:
	$(COMPOSE) exec frontend npm test

lint:
	$(COMPOSE) exec backend ruff check .
	$(COMPOSE) exec backend mypy app seed simulator
	$(COMPOSE) exec frontend npm run typecheck

# After changing pyproject.toml: rebuild without the old pins, then record what was installed.
lock-backend:
	docker run --rm -v "$(CURDIR)/backend/pyproject.toml:/lock/pyproject.toml:ro" python:3.12-slim sh -c '\
	  mkdir /tmp/lock /tmp/lock/app && cp /lock/pyproject.toml /tmp/lock && cd /tmp/lock && touch app/__init__.py && \
	  pip install -q --root-user-action=ignore -e ".[dev]" >&2 && pip freeze --exclude-editable' > backend/constraints.new
	@{ sed -n '/^#/p' backend/constraints.txt; cat backend/constraints.new; } > backend/constraints.tmp
	@mv backend/constraints.tmp backend/constraints.txt && rm backend/constraints.new

psql:
	$(COMPOSE) exec db sh -c 'psql -U $$POSTGRES_USER -d $$POSTGRES_DB'
