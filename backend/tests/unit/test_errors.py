from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel, Field

from app.core.errors import ConflictError


def test_unknown_route_uses_error_envelope(client: TestClient) -> None:
    response = client.get("/api/v1/does-not-exist", headers={"X-Request-ID": "abc123"})

    assert response.status_code == 404
    body = response.json()
    assert body["error"]["code"] == "NOT_FOUND"
    assert body["error"]["request_id"] == "abc123"


def test_app_error_maps_to_status_and_code(app: FastAPI) -> None:
    @app.get("/boom")
    def boom() -> None:
        raise ConflictError("Already exists", code="DUPLICATE_THING", details={"id": "x"})

    response = TestClient(app).get("/boom")

    assert response.status_code == 409
    assert response.json()["error"] == {
        "code": "DUPLICATE_THING",
        "message": "Already exists",
        "details": {"id": "x"},
        "request_id": response.headers["X-Request-ID"],
    }


def test_validation_error_does_not_echo_input(app: FastAPI) -> None:
    class Payload(BaseModel):
        password: str = Field(min_length=12)

    @app.post("/echo")
    def echo(payload: Payload) -> None:
        return None

    response = TestClient(app).post("/echo", json={"password": "tooshort"})

    assert response.status_code == 422
    body = response.json()
    assert body["error"]["code"] == "VALIDATION_ERROR"
    assert body["error"]["details"]["errors"][0]["loc"] == ["body", "password"]
    assert "tooshort" not in response.text


def test_unhandled_exception_returns_generic_500(app: FastAPI) -> None:
    @app.get("/crash")
    def crash() -> None:
        raise RuntimeError("internal detail that must not leak")

    response = TestClient(app, raise_server_exceptions=False).get("/crash")

    assert response.status_code == 500
    assert response.json()["error"]["code"] == "INTERNAL_ERROR"
    assert "internal detail" not in response.text
