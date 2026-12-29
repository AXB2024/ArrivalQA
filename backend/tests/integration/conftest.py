"""Integration tests run against a real PostgreSQL + PostGIS database.

Safety: the database name must end in "_test". These tests migrate the schema down to
nothing and back, which would destroy a development database.

Locally (no database) they are skipped; with CI=true an unreachable database is a failure.
Each test runs inside a transaction that is rolled back, so tests don't see each other's rows.
"""

import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.main import create_app
from tests.integration.fake_routing import FakeValhalla, install_fake_valhalla

BACKEND_DIR = Path(__file__).resolve().parents[2]
INTEGRATION_DIR = Path(__file__).resolve().parent


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    for item in items:
        if INTEGRATION_DIR in Path(str(item.fspath)).parents:
            item.add_marker(pytest.mark.integration)


def alembic_config() -> Config:
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    return config


@pytest.fixture(scope="session")
def engine() -> Iterator[Engine]:
    url = make_url(os.environ["DATABASE_URL"])
    if not (url.database or "").endswith("_test"):
        pytest.exit(
            f"Refusing to run integration tests against database {url.database!r}: "
            "its name must end in '_test'. Set DATABASE_URL to the test database.",
            returncode=2,
        )

    test_engine = create_engine(url)
    try:
        with test_engine.connect():
            pass
    except OperationalError as exc:
        if os.environ.get("CI"):
            raise
        pytest.skip(f"Test database not reachable ({exc.__class__.__name__}); skipping.")

    command.upgrade(alembic_config(), "head")
    yield test_engine
    test_engine.dispose()


@pytest.fixture
def api(db: Session) -> Iterator[TestClient]:
    """HTTP client whose requests use the test's rolled-back session.

    Services call db.commit(), which here only releases a savepoint; the outer transaction
    is still rolled back after the test. Setup rows should be committed (db.commit()) before
    calling the API, so a service-level rollback can't remove them.
    """
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    with TestClient(app) as client:
        yield client


@pytest.fixture
def db(engine: Engine) -> Iterator[Session]:
    connection = engine.connect()
    outer_transaction = connection.begin()
    # Session commits/rollbacks become savepoints inside the outer transaction.
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    try:
        yield session
    finally:
        session.close()
        outer_transaction.rollback()
        connection.close()


@pytest.fixture
def valhalla(monkeypatch: pytest.MonkeyPatch) -> FakeValhalla:
    """Route Valhalla configurations through a controllable fake engine."""
    return install_fake_valhalla(monkeypatch)
