"""Shared test configuration.

Test-only settings are injected before the app is imported. Values here are throwaway
test fixtures, not real credentials; DATABASE_URL may be overridden by the environment
(CI and docker compose point it at a real PostGIS instance for integration tests).
"""

import os

os.environ.setdefault("APP_ENV", "test")
os.environ.setdefault(
    "DATABASE_URL", "postgresql+psycopg://arrival_qa:arrival_qa@localhost:5432/arrival_qa_test"
)
os.environ.setdefault("JWT_SECRET_KEY", "test-only-jwt-secret-not-for-production-use")
os.environ.setdefault("TELEMETRY_INGEST_KEY", "test-only-ingest-key")
os.environ.setdefault("VEHICLE_ID_HMAC_SECRET", "test-only-hmac-secret")
os.environ.setdefault("VALHALLA_URL", "")
# Minimum bcrypt cost: the suite hashes many passwords and production cost (12) is ~250 ms each.
os.environ["PASSWORD_BCRYPT_ROUNDS"] = "4"

from collections.abc import Iterator  # noqa: E402

import pytest  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.main import create_app  # noqa: E402


@pytest.fixture
def app() -> FastAPI:
    return create_app()


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client
