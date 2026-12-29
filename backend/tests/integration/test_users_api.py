import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.enums import UserRole
from seed.users import DEMO_USERS, seed_demo_users
from tests.integration.factories import make_user_with_password
from tests.integration.test_auth_api import login


@pytest.mark.parametrize(
    "role",
    [UserRole.VEHICLE_OWNER, UserRole.NAVIGATION_ENGINEER, UserRole.QA_ENGINEER],
)
def test_only_managers_can_list_users(api: TestClient, db: Session, role: UserRole) -> None:
    user = make_user_with_password(db, role)

    response = api.get("/api/v1/users", headers=login(api, user.email))

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "ROLE_NOT_ALLOWED"


def test_manager_lists_users_with_pagination_and_role_filter(api: TestClient, db: Session) -> None:
    manager = make_user_with_password(db, UserRole.ENGINEERING_MANAGER)
    for _ in range(3):
        make_user_with_password(db, UserRole.QA_ENGINEER)
    headers = login(api, manager.email)

    page = api.get("/api/v1/users?role=qa_engineer&page=1&page_size=2", headers=headers).json()

    assert page["page"] == 1
    assert page["page_size"] == 2
    assert len(page["items"]) == 2
    assert page["total"] >= 3
    assert {item["role"] for item in page["items"]} == {"qa_engineer"}
    assert all("password_hash" not in item for item in page["items"])


def test_page_size_above_100_is_rejected(api: TestClient, db: Session) -> None:
    manager = make_user_with_password(db, UserRole.ENGINEERING_MANAGER)

    response = api.get("/api/v1/users?page_size=101", headers=login(api, manager.email))

    assert response.status_code == 422


def test_user_can_fetch_themselves(api: TestClient, db: Session) -> None:
    owner = make_user_with_password(db, UserRole.VEHICLE_OWNER)

    response = api.get(f"/api/v1/users/{owner.id}", headers=login(api, owner.email))

    assert response.status_code == 200
    assert response.json()["email"] == owner.email


def test_non_manager_gets_404_for_someone_else(api: TestClient, db: Session) -> None:
    owner = make_user_with_password(db, UserRole.VEHICLE_OWNER)
    other = make_user_with_password(db, UserRole.VEHICLE_OWNER)

    response = api.get(f"/api/v1/users/{other.id}", headers=login(api, owner.email))

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "USER_NOT_FOUND"


def test_manager_can_fetch_anyone_and_gets_404_for_unknown_ids(
    api: TestClient, db: Session
) -> None:
    manager = make_user_with_password(db, UserRole.ENGINEERING_MANAGER)
    other = make_user_with_password(db, UserRole.VEHICLE_OWNER)
    headers = login(api, manager.email)

    assert api.get(f"/api/v1/users/{other.id}", headers=headers).status_code == 200
    assert api.get(f"/api/v1/users/{uuid.uuid4()}", headers=headers).status_code == 404


# --- demo-user seeding -----------------------------------------------------------------


def test_seeded_demo_users_can_log_in_and_reseeding_resets_password(
    api: TestClient, db: Session
) -> None:
    seed_demo_users(db, "first demo password")
    db.commit()
    seed_demo_users(db, "second demo password")  # idempotent: updates, never duplicates
    db.commit()

    for demo in DEMO_USERS:
        response = api.post(
            "/api/v1/auth/login",
            data={"username": demo.email, "password": "second demo password"},
        )
        assert response.status_code == 200, demo.email
        assert response.json()["user"]["role"] == demo.role.value

    stale = api.post(
        "/api/v1/auth/login",
        data={"username": DEMO_USERS[0].email, "password": "first demo password"},
    )
    assert stale.status_code == 401


def test_seeding_rejects_a_weak_password(db: Session) -> None:
    with pytest.raises(ValueError, match="at least 12"):
        seed_demo_users(db, "weak")


# --- engineer directory ----------------------------------------------------------------


@pytest.mark.parametrize(
    "role",
    [UserRole.NAVIGATION_ENGINEER, UserRole.QA_ENGINEER, UserRole.ENGINEERING_MANAGER],
)
def test_staff_see_engineers_without_emails(api: TestClient, db: Session, role: UserRole) -> None:
    viewer = make_user_with_password(db, role)
    qa = make_user_with_password(db, UserRole.QA_ENGINEER, full_name="Quinn")
    gone = make_user_with_password(
        db, UserRole.NAVIGATION_ENGINEER, full_name="Gone", is_active=False
    )
    owner = make_user_with_password(db, UserRole.VEHICLE_OWNER)

    page = api.get("/api/v1/users/engineers", headers=login(api, viewer.email)).json()

    by_id = {item["id"]: item for item in page["items"]}
    assert by_id[str(qa.id)] == {
        "id": str(qa.id),
        "full_name": "Quinn",
        "role": "qa_engineer",
        "is_active": True,
    }
    assert by_id[str(gone.id)]["is_active"] is False
    assert str(owner.id) not in by_id
    assert {item["role"] for item in page["items"]} <= {"navigation_engineer", "qa_engineer"}


def test_owners_cannot_list_engineers(api: TestClient, db: Session) -> None:
    owner = make_user_with_password(db, UserRole.VEHICLE_OWNER)

    response = api.get("/api/v1/users/engineers", headers=login(api, owner.email))

    assert response.status_code == 403
