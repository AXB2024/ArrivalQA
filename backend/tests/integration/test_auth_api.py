from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.enums import UserRole
from app.core.security import create_access_token, verify_password
from app.modules.users.models import User
from tests.integration.factories import DEFAULT_PASSWORD, make_user_with_password


def login(api: TestClient, email: str, password: str = DEFAULT_PASSWORD) -> dict[str, str]:
    response = api.post("/api/v1/auth/login", data={"username": email, "password": password})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


# --- registration ----------------------------------------------------------------------


def test_register_creates_a_vehicle_owner_with_hashed_password(
    api: TestClient, db: Session
) -> None:
    response = api.post(
        "/api/v1/auth/register",
        json={"email": "New.Owner@Example.com", "password": DEFAULT_PASSWORD,
              "full_name": "  New Owner  "},
    )

    assert response.status_code == 201
    body = response.json()
    assert body["role"] == "vehicle_owner"
    assert body["full_name"] == "New Owner"
    assert "password" not in response.text

    stored = db.scalar(select(User).where(User.email == "new.owner@example.com"))
    assert stored is not None
    assert stored.password_hash != DEFAULT_PASSWORD
    assert verify_password(DEFAULT_PASSWORD, stored.password_hash)


def test_register_rejects_attempt_to_choose_a_role(api: TestClient) -> None:
    response = api.post(
        "/api/v1/auth/register",
        json={"email": "sneaky@example.com", "password": DEFAULT_PASSWORD,
              "full_name": "Sneaky", "role": "engineering_manager"},
    )

    assert response.status_code == 422


def test_register_duplicate_email_is_409_regardless_of_case(api: TestClient, db: Session) -> None:
    make_user_with_password(db, UserRole.VEHICLE_OWNER, email="taken@example.com")

    response = api.post(
        "/api/v1/auth/register",
        json={"email": "TAKEN@example.com", "password": DEFAULT_PASSWORD, "full_name": "X"},
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "EMAIL_ALREADY_REGISTERED"


@pytest.mark.parametrize(
    "payload",
    [
        {"email": "a@example.com", "password": "short", "full_name": "A"},
        {"email": "not-an-email", "password": DEFAULT_PASSWORD, "full_name": "A"},
        {"email": "a@example.com", "password": DEFAULT_PASSWORD, "full_name": "   "},
    ],
)
def test_register_validates_input(api: TestClient, payload: dict[str, str]) -> None:
    response = api.post("/api/v1/auth/register", json=payload)

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


# --- login -----------------------------------------------------------------------------


def test_login_returns_bearer_token_and_user(api: TestClient, db: Session) -> None:
    user = make_user_with_password(db, UserRole.NAVIGATION_ENGINEER)

    response = api.post(
        "/api/v1/auth/login", data={"username": user.email, "password": DEFAULT_PASSWORD}
    )

    assert response.status_code == 200
    body = response.json()
    assert body["token_type"] == "bearer"
    assert body["expires_in"] == 1800
    assert body["user"]["role"] == "navigation_engineer"


def test_login_email_is_case_insensitive(api: TestClient, db: Session) -> None:
    make_user_with_password(db, UserRole.QA_ENGINEER, email="qa.person@example.com")

    login(api, "QA.Person@EXAMPLE.com")


@pytest.mark.parametrize(
    ("email", "password"),
    [("known@example.com", "wrong password!"), ("nobody@example.com", DEFAULT_PASSWORD)],
)
def test_login_failures_are_indistinguishable(
    api: TestClient, db: Session, email: str, password: str
) -> None:
    make_user_with_password(db, UserRole.VEHICLE_OWNER, email="known@example.com")

    response = api.post("/api/v1/auth/login", data={"username": email, "password": password})

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "INVALID_CREDENTIALS"
    assert response.json()["error"]["message"] == "Incorrect email or password."
    assert response.headers["WWW-Authenticate"] == "Bearer"


def test_deactivated_user_cannot_log_in(api: TestClient, db: Session) -> None:
    user = make_user_with_password(db, UserRole.VEHICLE_OWNER, is_active=False)

    response = api.post(
        "/api/v1/auth/login", data={"username": user.email, "password": DEFAULT_PASSWORD}
    )

    assert response.status_code == 401


# --- /auth/me and token checks ---------------------------------------------------------


def test_me_returns_the_token_owner(api: TestClient, db: Session) -> None:
    user = make_user_with_password(db, UserRole.ENGINEERING_MANAGER)

    response = api.get("/api/v1/auth/me", headers=login(api, user.email))

    assert response.status_code == 200
    assert response.json()["id"] == str(user.id)


def test_me_without_token_is_401(api: TestClient) -> None:
    response = api.get("/api/v1/auth/me")

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "NOT_AUTHENTICATED"


def test_expired_token_is_401(api: TestClient, db: Session) -> None:
    user = make_user_with_password(db, UserRole.VEHICLE_OWNER)
    token, _ = create_access_token(user.id, user.role, now=datetime.now(UTC) - timedelta(hours=1))

    response = api.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "INVALID_TOKEN"


def test_token_stops_working_when_user_is_deactivated(api: TestClient, db: Session) -> None:
    user = make_user_with_password(db, UserRole.QA_ENGINEER)
    headers = login(api, user.email)

    user.is_active = False
    db.commit()

    assert api.get("/api/v1/auth/me", headers=headers).status_code == 401


def test_token_stops_working_when_role_changes(api: TestClient, db: Session) -> None:
    user = make_user_with_password(db, UserRole.ENGINEERING_MANAGER)
    headers = login(api, user.email)

    user.role = UserRole.VEHICLE_OWNER
    db.commit()

    assert api.get("/api/v1/auth/me", headers=headers).status_code == 401


def test_token_for_deleted_user_is_401(api: TestClient, db: Session) -> None:
    user = make_user_with_password(db, UserRole.VEHICLE_OWNER)
    headers = login(api, user.email)

    db.delete(user)
    db.commit()

    assert api.get("/api/v1/auth/me", headers=headers).status_code == 401
