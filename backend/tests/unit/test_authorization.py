"""Role checks and the 401 path, without a database (the current user is stubbed)."""

import uuid
from types import SimpleNamespace
from typing import Annotated

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from app.api.deps import get_current_user, require_roles
from app.core.enums import UserRole
from app.modules.users.models import User


def _app_with_protected_route() -> FastAPI:
    from app.main import create_app

    app = create_app()

    @app.get("/qa-only")
    def qa_only(
        user: Annotated[
            User, Depends(require_roles(UserRole.QA_ENGINEER, UserRole.NAVIGATION_ENGINEER))
        ],
    ) -> dict[str, str]:
        return {"role": user.role.value}

    return app


def _as_role(app: FastAPI, role: UserRole) -> None:
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(
        id=uuid.uuid4(), role=role, is_active=True
    )


@pytest.mark.parametrize("role", [UserRole.QA_ENGINEER, UserRole.NAVIGATION_ENGINEER])
def test_allowed_role_passes(role: UserRole) -> None:
    app = _app_with_protected_route()
    _as_role(app, role)

    response = TestClient(app).get("/qa-only")

    assert response.status_code == 200
    assert response.json() == {"role": role.value}


@pytest.mark.parametrize("role", [UserRole.VEHICLE_OWNER, UserRole.ENGINEERING_MANAGER])
def test_other_roles_get_403_with_allowed_roles_listed(role: UserRole) -> None:
    app = _app_with_protected_route()
    _as_role(app, role)

    response = TestClient(app).get("/qa-only")

    assert response.status_code == 403
    error = response.json()["error"]
    assert error["code"] == "ROLE_NOT_ALLOWED"
    assert error["details"]["allowed_roles"] == ["navigation_engineer", "qa_engineer"]


def test_missing_token_gets_401_with_bearer_challenge() -> None:
    app = _app_with_protected_route()

    response = TestClient(app).get("/qa-only")

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "NOT_AUTHENTICATED"
    assert response.headers["WWW-Authenticate"] == "Bearer"


def test_malformed_token_gets_401() -> None:
    app = _app_with_protected_route()

    response = TestClient(app).get("/qa-only", headers={"Authorization": "Bearer nonsense"})

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "INVALID_TOKEN"
