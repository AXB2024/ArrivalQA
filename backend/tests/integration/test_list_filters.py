"""Every filter of the list endpoints narrows the result to exactly the matching rows.

Each case builds one row that matches and one that differs only in the filtered field.
"""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.enums import SimulationLabel, TripStatus, UserRole, VehicleModel
from tests.integration.factories import (
    make_destination,
    make_incident,
    make_software_version,
    make_trip,
    make_user_with_password,
    make_vehicle,
)
from tests.integration.site import coord, make_site
from tests.integration.test_auth_api import login
from tests.telemetry_payloads import trip_payload

T0 = datetime(2026, 11, 1, 12, 0, tzinfo=UTC)
LATER = T0 + timedelta(days=1)


@pytest.fixture
def ids(api: TestClient, db: Session) -> Callable[..., list[str]]:
    """ids(path, **filters): what an engineer gets back."""
    headers = login(api, make_user_with_password(db, UserRole.NAVIGATION_ENGINEER).email)

    def fetch(path: str, **filters: Any) -> list[str]:
        response = api.get(f"/api/v1{path}", headers=headers, params=filters)
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["total"] == len(body["items"])
        return [item["id"] for item in body["items"]]

    return fetch


def test_trip_filters(db: Session, ids: Callable[..., list[str]]) -> None:
    version = make_software_version(db, version="2026.50.1")
    vehicle = make_vehicle(db, software_version_id=version.id)
    destination = make_destination(db)
    match = make_trip(
        db,
        vehicle_id=vehicle.id,
        software_version_id=version.id,
        requested_destination_id=destination.id,
        status=TripStatus.ABORTED,
        simulation_label=SimulationLabel.REGRESSION,
        started_at=T0,
        ended_at=T0 + timedelta(minutes=5),
    )
    other = make_trip(db, started_at=LATER, ended_at=LATER, is_simulated=False)
    db.commit()

    for filters in (
        {"vehicle_id": str(vehicle.id)},
        {"software_version": "2026.50.1"},
        {"destination_id": str(destination.id)},
        {"status": "aborted"},
        {"is_simulated": "true"},
        {"simulation_label": "regression"},
        {"started_to": LATER.isoformat()},  # the end of the window is not included
    ):
        assert ids("/trips", **filters) == [str(match.id)], filters
    assert ids("/trips", started_from=LATER.isoformat()) == [str(other.id)]


def test_incident_time_window_is_half_open(db: Session, ids: Callable[..., list[str]]) -> None:
    early = make_incident(db, occurred_at=T0)
    late = make_incident(db, occurred_at=LATER)
    db.commit()

    assert ids("/incidents", occurred_to=LATER.isoformat()) == [str(early.id)]
    assert ids("/incidents", occurred_from=LATER.isoformat()) == [str(late.id)]


def test_vehicle_filters(db: Session, ids: Callable[..., list[str]]) -> None:
    version = make_software_version(db, version="2026.50.1")
    match = make_vehicle(db, model=VehicleModel.CYBERTRUCK, software_version_id=version.id)
    make_vehicle(db, model=VehicleModel.MODEL_3)
    db.commit()

    assert ids("/vehicles", model="cybertruck") == [str(match.id)]
    assert ids("/vehicles", software_version="2026.50.1") == [str(match.id)]


def test_validation_filters(
    api: TestClient, db: Session, ids: Callable[..., list[str]]
) -> None:
    site = make_site(db)
    db.commit()
    verdicts = {}
    for name, stop, label in (
        ("good", (0, 0), "success"),
        ("dock", (-40, 70), "recurring_failure"),
    ):
        payload = trip_payload(
            external_trip_id=f"filter-{name}",
            requested_destination_id=str(site.hospital.id),
            requested_point=coord(0, 40),
            planned_endpoint=coord(*stop),
            actual_arrival=coord(*stop),
            simulation_label=label,
        )
        key = get_settings().telemetry_ingest_key.get_secret_value()
        response = api.post(
            "/api/v1/telemetry/trips", json=payload, headers={"X-Ingest-Key": key}
        )
        assert response.status_code == 201, response.text
        [verdicts[name]] = ids("/validations", simulation_label=label)

    for filters in (
        {"outcome": "incorrect"},
        {"reason_code": "ARRIVED_AT_WRONG_POINT"},
        {"attribution": "routing_endpoint"},
        {"inferred_category": "incorrect_driveway"},
    ):
        assert ids("/validations", **filters) == [verdicts["dock"]], filters
    both = set(verdicts.values())
    assert set(ids("/validations", subject_type="trip", is_simulated="true")) == both
    assert set(ids("/validations", destination_id=str(site.hospital.id))) == both
    assert ids("/validations", is_simulated="false") == []
    assert ids("/validations", subject_type="incident") == []
