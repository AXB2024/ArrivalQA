import pytest
from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.enums import UserRole
from app.modules.vehicles.models import SoftwareVersion, Vehicle
from tests.integration.factories import make_user_with_password, make_vehicle
from tests.integration.test_auth_api import login

VIN = "5YJ3E1EA7KF000123"


def _register(
    api: TestClient, headers: dict[str, str], vin: str = VIN, version: str = "2026.40.3"
) -> Response:
    return api.post(
        "/api/v1/vehicles",
        json={"vehicle_identifier": vin, "model": "model_3", "software_version": version},
        headers=headers,
    )


def test_owner_registers_a_vehicle_and_only_the_hmac_is_stored(
    api: TestClient, db: Session
) -> None:
    owner = make_user_with_password(db, UserRole.VEHICLE_OWNER)

    response = _register(api, login(api, owner.email))

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["owner_id"] == str(owner.id)
    assert body["software_version"] == "2026.40.3"
    assert body["is_simulated"] is False
    assert VIN not in body["anonymized_vehicle_id"]
    stored = db.scalar(select(Vehicle).where(Vehicle.id == body["id"]))
    assert stored is not None and stored.anonymized_vehicle_id == body["anonymized_vehicle_id"]


def test_registering_the_same_vin_twice_is_a_conflict(api: TestClient, db: Session) -> None:
    owner = make_user_with_password(db, UserRole.VEHICLE_OWNER)
    other = make_user_with_password(db, UserRole.VEHICLE_OWNER)
    assert _register(api, login(api, owner.email)).status_code == 201

    # Different spelling of the same VIN still maps to the same anonymized id.
    response = _register(api, login(api, other.email), vin=VIN.lower())

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "VEHICLE_ALREADY_REGISTERED"


def test_software_versions_are_reused_not_duplicated(api: TestClient, db: Session) -> None:
    owner = make_user_with_password(db, UserRole.VEHICLE_OWNER)
    headers = login(api, owner.email)
    _register(api, headers, vin="VIN-AAA-0001", version="2026.99.1")
    _register(api, headers, vin="VIN-AAA-0002", version="2026.99.1")

    versions = db.scalars(select(SoftwareVersion).where(SoftwareVersion.version == "2026.99.1"))
    assert len(versions.all()) == 1


@pytest.mark.parametrize(
    "role",
    [UserRole.NAVIGATION_ENGINEER, UserRole.QA_ENGINEER, UserRole.ENGINEERING_MANAGER],
)
def test_only_owners_can_register_or_edit_vehicles(
    api: TestClient, db: Session, role: UserRole
) -> None:
    user = make_user_with_password(db, role)
    vehicle = make_vehicle(db)
    db.commit()
    headers = login(api, user.email)

    assert _register(api, headers).status_code == 403
    patch = api.patch(f"/api/v1/vehicles/{vehicle.id}", json={"model": "model_s"}, headers=headers)
    assert patch.status_code == 403


def test_owner_sees_only_their_own_vehicles(api: TestClient, db: Session) -> None:
    owner = make_user_with_password(db, UserRole.VEHICLE_OWNER)
    mine = make_vehicle(db, owner_id=owner.id, is_simulated=False)
    someone_elses = make_vehicle(db)
    db.commit()
    headers = login(api, owner.email)

    listed = api.get("/api/v1/vehicles", headers=headers).json()
    assert [item["id"] for item in listed["items"]] == [str(mine.id)]
    assert api.get(f"/api/v1/vehicles/{mine.id}", headers=headers).status_code == 200

    hidden = api.get(f"/api/v1/vehicles/{someone_elses.id}", headers=headers)
    assert hidden.status_code == 404
    assert hidden.json()["error"]["code"] == "VEHICLE_NOT_FOUND"


def test_engineers_see_the_whole_fleet_and_can_filter(api: TestClient, db: Session) -> None:
    engineer = make_user_with_password(db, UserRole.NAVIGATION_ENGINEER)
    simulated = make_vehicle(db, is_simulated=True)
    real = make_vehicle(db, is_simulated=False)
    db.commit()
    headers = login(api, engineer.email)

    assert api.get(f"/api/v1/vehicles/{real.id}", headers=headers).status_code == 200
    page = api.get("/api/v1/vehicles?is_simulated=true&page_size=100", headers=headers).json()
    ids = {item["id"] for item in page["items"]}
    assert str(simulated.id) in ids
    assert str(real.id) not in ids


def test_owner_updates_model_and_software_version(api: TestClient, db: Session) -> None:
    owner = make_user_with_password(db, UserRole.VEHICLE_OWNER)
    headers = login(api, owner.email)
    vehicle_id = _register(api, headers).json()["id"]

    response = api.patch(
        f"/api/v1/vehicles/{vehicle_id}",
        json={"model": "model_y", "software_version": "2026.44.0"},
        headers=headers,
    )

    assert response.status_code == 200, response.text
    assert response.json()["model"] == "model_y"
    assert response.json()["software_version"] == "2026.44.0"


def test_owner_cannot_edit_someone_elses_vehicle(api: TestClient, db: Session) -> None:
    owner = make_user_with_password(db, UserRole.VEHICLE_OWNER)
    other_vehicle = make_vehicle(db)
    db.commit()

    response = api.patch(
        f"/api/v1/vehicles/{other_vehicle.id}",
        json={"model": "model_s"},
        headers=login(api, owner.email),
    )

    assert response.status_code == 404


def test_register_rejects_unknown_fields(api: TestClient, db: Session) -> None:
    owner = make_user_with_password(db, UserRole.VEHICLE_OWNER)

    response = api.post(
        "/api/v1/vehicles",
        json={"vehicle_identifier": VIN, "model": "model_3", "software_version": "1",
              "is_simulated": True},
        headers=login(api, owner.email),
    )

    assert response.status_code == 422
