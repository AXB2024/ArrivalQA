from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.modules.telemetry.models import TelemetryEvent
from app.modules.telemetry.repository import insert_events
from app.modules.telemetry.schemas import TelemetryEventIn, TripIngest
from app.modules.trips import repository as trips_repository
from app.modules.trips.models import Trip
from app.modules.vehicles.anonymization import anonymize_vehicle_identifier
from app.modules.vehicles.models import Vehicle
from tests.integration.factories import make_destination, make_trip, make_vehicle
from tests.telemetry_payloads import event, trip_payload

URL = "/api/v1/telemetry/trips"


def _headers() -> dict[str, str]:
    return {"X-Ingest-Key": get_settings().telemetry_ingest_key.get_secret_value()}


def _ingest(api: TestClient, payload: dict[str, Any]) -> Any:
    return api.post(URL, json=payload, headers=_headers())


def _event_count(db: Session, trip_id: str) -> int:
    return db.scalar(
        select(func.count()).select_from(TelemetryEvent).where(TelemetryEvent.trip_id == trip_id)
    ) or 0


def test_ingest_creates_trip_vehicle_version_and_events(api: TestClient, db: Session) -> None:
    payload = trip_payload(event_count=7)

    response = _ingest(api, payload)

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["created"] is True
    assert body["events_received"] == body["events_inserted"] == 7
    trip = db.get(Trip, body["trip_id"])
    assert trip is not None and trip.is_simulated and trip.simulation_label == "success"
    assert _event_count(db, body["trip_id"]) == 7

    vehicle = db.get(Vehicle, trip.vehicle_id)
    raw_id = payload["vehicle"]["vehicle_identifier"]
    assert vehicle is not None
    assert vehicle.anonymized_vehicle_id == anonymize_vehicle_identifier(raw_id)
    assert vehicle.owner_id is None and vehicle.is_simulated


def test_resending_the_same_trip_is_a_harmless_replay(api: TestClient, db: Session) -> None:
    payload = trip_payload(event_count=4)
    first = _ingest(api, payload).json()

    second = _ingest(api, payload)

    assert second.status_code == 200
    assert second.json() == first | {"created": False, "events_inserted": 0}
    assert _event_count(db, first["trip_id"]) == 4
    count = db.scalar(
        select(func.count())
        .select_from(Trip)
        .where(Trip.external_trip_id == payload["external_trip_id"])
    )
    assert count == 1


def test_same_trip_id_with_different_content_is_a_conflict(api: TestClient, db: Session) -> None:
    payload = trip_payload()
    first = _ingest(api, payload).json()

    changed = payload | {"actual_arrival": {"lon": -122.40, "lat": 37.78}}
    response = _ingest(api, changed)

    assert response.status_code == 409
    error = response.json()["error"]
    assert error["code"] == "TRIP_PAYLOAD_CONFLICT"
    assert error["details"]["trip_id"] == first["trip_id"]
    trip = db.get(Trip, first["trip_id"])
    assert trip is not None
    db.refresh(trip)
    assert trip.payload_hash == TripIngest.model_validate(payload).payload_hash()


def test_events_already_stored_are_skipped_and_counted_from_returning(db: Session) -> None:
    """Covers overlapping event batches, e.g. two copies of a trip racing each other."""
    trip = make_trip(db)
    first_batch = [TelemetryEventIn.model_validate(event(i)) for i in range(3)]
    overlapping = [TelemetryEventIn.model_validate(event(i)) for i in range(1, 5)]

    assert insert_events(db, trip.id, first_batch) == 3
    assert insert_events(db, trip.id, overlapping) == 2
    assert _event_count(db, str(trip.id)) == 5


@pytest.mark.parametrize("key", [None, "wrong-key"])
def test_missing_or_wrong_ingest_key_is_refused(api: TestClient, key: str | None) -> None:
    headers = {} if key is None else {"X-Ingest-Key": key}

    response = api.post(URL, json=trip_payload(), headers=headers)

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "INVALID_INGEST_KEY"
    assert "WWW-Authenticate" in response.headers


def test_a_user_jwt_is_not_an_ingest_key(api: TestClient) -> None:
    response = api.post(URL, json=trip_payload(), headers={"Authorization": "Bearer x"})
    assert response.status_code == 401


def test_unknown_destination_is_rejected(api: TestClient) -> None:
    payload = trip_payload(requested_destination_id="00000000-0000-4000-8000-000000000000")

    response = _ingest(api, payload)

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "UNKNOWN_DESTINATION"


def test_known_destination_is_linked(api: TestClient, db: Session) -> None:
    destination = make_destination(db)
    db.commit()

    body = _ingest(api, trip_payload(requested_destination_id=str(destination.id))).json()

    trip = db.get(Trip, body["trip_id"])
    assert trip is not None and trip.requested_destination_id == destination.id


def test_simulated_trip_cannot_attach_to_a_real_vehicle(api: TestClient, db: Session) -> None:
    raw_id = "5YJ3E1EA7KF999999"
    make_vehicle(
        db, anonymized_vehicle_id=anonymize_vehicle_identifier(raw_id), is_simulated=False
    )
    db.commit()

    payload = trip_payload(vehicle={"vehicle_identifier": raw_id, "model": "model_y"})
    response = _ingest(api, payload)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "VEHICLE_MISMATCH"
    stored = db.scalar(select(Trip).where(Trip.external_trip_id == payload["external_trip_id"]))
    assert stored is None


def test_a_later_trip_moves_the_vehicles_current_version(api: TestClient, db: Session) -> None:
    vehicle = {"vehicle_identifier": "SIM-UPGRADE-0001", "model": "model_3"}
    first = _ingest(api, trip_payload(vehicle=vehicle, software_version="2026.40.3")).json()
    second = _ingest(api, trip_payload(vehicle=vehicle, software_version="2026.44.0")).json()

    first_trip, second_trip = db.get(Trip, first["trip_id"]), db.get(Trip, second["trip_id"])
    assert first_trip is not None and second_trip is not None
    assert first_trip.vehicle_id == second_trip.vehicle_id
    # Each trip keeps the version it ran (D-2.36); the vehicle shows the newest one.
    assert first_trip.software_version_id != second_trip.software_version_id
    stored = db.get(Vehicle, first_trip.vehicle_id)
    assert stored is not None
    db.refresh(stored)
    assert stored.software_version_id == second_trip.software_version_id


def test_invalid_payload_does_not_echo_coordinates(api: TestClient) -> None:
    payload = trip_payload(origin={"lon": -222.123456, "lat": 37.7})

    response = _ingest(api, payload)

    assert response.status_code == 422
    assert "222.123456" not in response.text


def test_losing_a_race_to_a_concurrent_copy_answers_as_a_replay(
    api: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The lookup misses (the other copy hadn't committed yet), but the insert then hits the
    unique external_trip_id. The service must roll back and report the stored trip."""
    payload = trip_payload()
    first = _ingest(api, payload).json()

    real_find = trips_repository.find_existing
    calls = {"n": 0}

    def miss_once(session: Session, external_trip_id: str) -> tuple[Any, str] | None:
        calls["n"] += 1
        return None if calls["n"] == 1 else real_find(session, external_trip_id)

    monkeypatch.setattr(trips_repository, "find_existing", miss_once)
    response = _ingest(api, payload)

    assert response.status_code == 200
    assert response.json()["trip_id"] == first["trip_id"]
    assert calls["n"] == 2
    assert _event_count(db, first["trip_id"]) == 5
