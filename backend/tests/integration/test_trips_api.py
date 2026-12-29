from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.enums import SimulationLabel, TelemetryEventType, UserRole
from app.db.models import TelemetryEvent
from tests.integration.factories import (
    BASE_LAT,
    BASE_LON,
    make_trip,
    make_user_with_password,
    make_vehicle,
    point,
)
from tests.integration.test_auth_api import login


def _add_events(db: Session, trip_id: object, count: int) -> None:
    start = datetime(2026, 11, 2, 15, 0, tzinfo=UTC)
    # Inserted out of order on purpose: the track must come back sorted by sequence_no.
    for sequence_no in reversed(range(count)):
        db.add(
            TelemetryEvent(
                trip_id=trip_id,
                sequence_no=sequence_no,
                recorded_at=start + timedelta(seconds=5 * sequence_no),
                event_type=TelemetryEventType.GPS_FIX,
                location=point(BASE_LON + 0.0001 * sequence_no, BASE_LAT),
                speed_mps=9.0,
            )
        )
    db.flush()


@pytest.mark.parametrize(
    "role",
    [UserRole.NAVIGATION_ENGINEER, UserRole.QA_ENGINEER, UserRole.ENGINEERING_MANAGER],
)
def test_engineers_and_managers_see_every_trip(
    api: TestClient, db: Session, role: UserRole
) -> None:
    user = make_user_with_password(db, role)
    trip = make_trip(db)
    db.commit()

    response = api.get(f"/api/v1/trips/{trip.id}", headers=login(api, user.email))

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["external_trip_id"] == trip.external_trip_id
    assert body["requested_point"] == {"lon": BASE_LON, "lat": BASE_LAT}
    assert body["planned_endpoint"] is None
    assert body["event_count"] == 0
    assert body["software_version"]


def test_owner_sees_only_trips_of_their_own_vehicles(api: TestClient, db: Session) -> None:
    owner = make_user_with_password(db, UserRole.VEHICLE_OWNER)
    vehicle = make_vehicle(db, owner_id=owner.id, is_simulated=False)
    mine = make_trip(
        db, vehicle_id=vehicle.id, software_version_id=vehicle.software_version_id,
        is_simulated=False,
    )
    other = make_trip(db)
    db.commit()
    headers = login(api, owner.email)

    listed = api.get("/api/v1/trips", headers=headers).json()
    assert [item["id"] for item in listed["items"]] == [str(mine.id)]
    assert api.get(f"/api/v1/trips/{other.id}", headers=headers).status_code == 404
    hidden_track = api.get(f"/api/v1/trips/{other.id}/track", headers=headers)
    assert hidden_track.status_code == 404
    assert hidden_track.json()["error"]["code"] == "TRIP_NOT_FOUND"


def test_list_filters_and_orders_newest_first(api: TestClient, db: Session) -> None:
    engineer = make_user_with_password(db, UserRole.NAVIGATION_ENGINEER)
    vehicle = make_vehicle(db)
    base = datetime(2026, 10, 1, 12, 0, tzinfo=UTC)
    trips = [
        make_trip(
            db,
            vehicle_id=vehicle.id,
            software_version_id=vehicle.software_version_id,
            started_at=base + timedelta(days=offset),
            ended_at=base + timedelta(days=offset, minutes=20),
            simulation_label=label,
        )
        for offset, label in [
            (0, SimulationLabel.SUCCESS),
            (1, SimulationLabel.INCORRECT_ARRIVAL),
            (2, SimulationLabel.SUCCESS),
        ]
    ]
    db.commit()
    headers = login(api, engineer.email)

    page = api.get(
        f"/api/v1/trips?vehicle_id={vehicle.id}&simulation_label=success", headers=headers
    ).json()
    assert page["total"] == 2
    assert [item["id"] for item in page["items"]] == [str(trips[2].id), str(trips[0].id)]

    window = api.get(
        "/api/v1/trips",
        params={
            "vehicle_id": str(vehicle.id),
            "started_from": (base + timedelta(hours=12)).isoformat(),
            "started_to": (base + timedelta(days=1, hours=12)).isoformat(),
        },
        headers=headers,
    ).json()
    assert [item["id"] for item in window["items"]] == [str(trips[1].id)]


def test_track_is_geojson_in_sequence_order(api: TestClient, db: Session) -> None:
    engineer = make_user_with_password(db, UserRole.NAVIGATION_ENGINEER)
    trip = make_trip(db)
    _add_events(db, trip.id, 4)
    db.commit()

    body = api.get(f"/api/v1/trips/{trip.id}/track", headers=login(api, engineer.email)).json()

    assert body["type"] == "FeatureCollection"
    path, *events = body["features"]
    assert path["geometry"]["type"] == "LineString"
    assert path["geometry"]["coordinates"][0] == [BASE_LON, BASE_LAT]
    assert path["properties"]["event_count"] == 4
    assert [feature["properties"]["sequence_no"] for feature in events] == [0, 1, 2, 3]
    assert all(feature["geometry"]["type"] == "Point" for feature in events)


def test_track_with_a_single_point_has_no_linestring(api: TestClient, db: Session) -> None:
    engineer = make_user_with_password(db, UserRole.NAVIGATION_ENGINEER)
    trip = make_trip(db)
    _add_events(db, trip.id, 1)
    db.commit()

    body = api.get(f"/api/v1/trips/{trip.id}/track", headers=login(api, engineer.email)).json()

    assert [feature["geometry"]["type"] for feature in body["features"]] == ["Point"]


def test_trips_require_authentication(api: TestClient) -> None:
    assert api.get("/api/v1/trips").status_code == 401
