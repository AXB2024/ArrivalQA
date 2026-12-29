from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from app.core.config import get_settings
from app.core.database import get_db


class _HealthyDb:
    def execute(self, *_: Any) -> None:
        return None


class _BrokenDb:
    def execute(self, *_: Any) -> None:
        raise OperationalError("SELECT 1", {}, Exception("connection refused"))


def _routing_at(app: FastAPI, url: str | None) -> None:
    """Readiness reads VALHALLA_URL from settings; pin it so the environment doesn't matter."""
    settings = get_settings().model_copy(update={"valhalla_url": url})
    app.dependency_overrides[get_settings] = lambda: settings


def test_liveness_returns_ok(client: TestClient) -> None:
    response = client.get("/api/v1/health")

    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert response.headers["X-Request-ID"]


def test_readiness_ok_when_database_reachable_and_routing_not_configured(
    app: FastAPI, client: TestClient
) -> None:
    app.dependency_overrides[get_db] = lambda: _HealthyDb()
    _routing_at(app, None)

    response = client.get("/api/v1/health/ready")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "database": "ok",
        "routing_engine": "not_configured",
    }


def test_readiness_unavailable_when_database_down(app: FastAPI, client: TestClient) -> None:
    app.dependency_overrides[get_db] = lambda: _BrokenDb()
    _routing_at(app, None)

    response = client.get("/api/v1/health/ready")

    assert response.status_code == 503
    assert response.json()["database"] == "unavailable"


def test_readiness_degraded_when_routing_engine_unreachable(
    app: FastAPI, client: TestClient
) -> None:
    app.dependency_overrides[get_db] = lambda: _HealthyDb()
    _routing_at(app, "http://127.0.0.1:9")  # nothing listens on the discard port

    response = client.get("/api/v1/health/ready")

    assert response.status_code == 200
    assert response.json() == {
        "status": "degraded",
        "database": "ok",
        "routing_engine": "unavailable",
    }
