"""Every API route needs a login unless it is listed here, so a new endpoint can't be left
open by accident."""

import re

import pytest
from fastapi.testclient import TestClient

from app.core.database import get_db
from app.main import create_app

PUBLIC = {
    ("GET", "/api/v1/health"),
    ("GET", "/api/v1/health/ready"),
    ("POST", "/api/v1/auth/login"),
    ("POST", "/api/v1/auth/register"),
}
# Machine-to-machine: needs the ingest key instead of a user's token.
INGEST = ("POST", "/api/v1/telemetry/trips")

OPERATIONS = sorted(
    (method.upper(), path)
    for path, methods in create_app().openapi()["paths"].items()
    for method in methods
)


def test_the_public_list_matches_real_routes() -> None:
    assert (PUBLIC | {INGEST}) <= set(OPERATIONS)
    assert len(OPERATIONS) > 40  # the parametrized test below really covers the API


@pytest.mark.parametrize(
    ("method", "path"), [operation for operation in OPERATIONS if operation not in PUBLIC]
)
def test_route_refuses_anonymous_callers(method: str, path: str) -> None:
    app = create_app()
    app.dependency_overrides[get_db] = lambda: None  # refused before any query
    url = re.sub(r"\{\w+\}", "00000000-0000-0000-0000-000000000000", path)

    response = TestClient(app).request(method, url)

    assert response.status_code == 401
    expected = "INVALID_INGEST_KEY" if (method, path) == INGEST else "NOT_AUTHENTICATED"
    assert response.json()["error"]["code"] == expected
