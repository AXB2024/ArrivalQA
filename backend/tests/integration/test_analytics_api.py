"""Dashboard metrics: which trips count, the failure rate's denominator, and who may read."""

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.enums import (
    IncidentStatus,
    ResolutionReason,
    TripStatus,
    UserRole,
    ValidationOutcome,
    ValidationSubject,
)
from app.db.models import ArrivalValidation, SoftwareVersion, Trip
from app.modules.validation.thresholds import DEFAULT_THRESHOLDS, ENGINE_VERSION
from tests.integration.factories import (
    make_incident,
    make_software_version,
    make_trip,
    make_user_with_password,
    make_vehicle,
)
from tests.integration.test_auth_api import login

URL = "/api/v1/analytics/overview"
T0 = datetime(2026, 11, 1, 12, 0, tzinfo=UTC)
SUCCESS, ALTERNATE = ValidationOutcome.SUCCESS, ValidationOutcome.ACCEPTABLE_ALTERNATE
INCORRECT, UNKNOWN = ValidationOutcome.INCORRECT, ValidationOutcome.UNKNOWN


def _headers(api: TestClient, db: Session, role: UserRole) -> dict[str, str]:
    return login(api, make_user_with_password(db, role).email)


def _verdict(db: Session, trip: Trip, outcome: ValidationOutcome, **overrides: Any) -> None:
    values: dict[str, Any] = {
        "subject_type": ValidationSubject.TRIP,
        "trip_id": trip.id,
        "outcome": outcome,
        "reason_code": "TEST",
        "explanation": "test",
        "metrics": {},
        "thresholds": {},
        "engine_version": ENGINE_VERSION,
        "thresholds_hash": DEFAULT_THRESHOLDS.digest(),
        "is_current": True,
    }
    db.add(ArrivalValidation(**(values | overrides)))
    db.flush()


def _trip(
    db: Session,
    version: SoftwareVersion,
    outcome: ValidationOutcome | None,
    *,
    days: int = 0,
    **overrides: Any,
) -> Trip:
    started = T0 + timedelta(days=days)
    vehicle = make_vehicle(db, software_version_id=version.id)
    trip = make_trip(
        db,
        vehicle_id=vehicle.id,
        software_version_id=version.id,
        started_at=started,
        ended_at=started + timedelta(minutes=15),
        **overrides,
    )
    if outcome is not None:
        _verdict(db, trip, outcome)
    return trip


@pytest.fixture
def versions(db: Session) -> tuple[SoftwareVersion, SoftwareVersion]:
    """Two builds with a known mix; 2026.9 is older than 2026.10 but sorts after it as text."""
    old = make_software_version(db, version="2026.9.1")
    new = make_software_version(db, version="2026.10.0")
    for outcome in (SUCCESS, SUCCESS, ALTERNATE, INCORRECT, UNKNOWN):
        _trip(db, old, outcome)
    for outcome in (SUCCESS, INCORRECT, INCORRECT, None):
        _trip(db, new, outcome, days=10)
    # Not completed: never counted, whatever its verdict.
    _trip(db, new, UNKNOWN, status=TripStatus.CANCELLED)
    db.commit()
    return old, new


def test_counts_and_failure_rate_use_judged_completed_trips(
    api: TestClient, db: Session, versions: tuple[SoftwareVersion, SoftwareVersion]
) -> None:
    response = api.get(URL, headers=_headers(api, db, UserRole.ENGINEERING_MANAGER))

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["arrivals"] == {
        "completed_trips": 9,
        "successful": 3,
        "acceptable_alternate": 1,
        "failed": 3,
        "unknown": 1,
        "not_validated": 1,
        "confirmed_arrivals": 4,
        "judged_trips": 7,
        "failure_rate": round(3 / 7, 4),
    }
    assert "denominator" in body["failure_rate_definition"]


def test_versions_are_in_numeric_order_and_add_up(
    api: TestClient, db: Session, versions: tuple[SoftwareVersion, SoftwareVersion]
) -> None:
    body = api.get(URL, headers=_headers(api, db, UserRole.QA_ENGINEER)).json()

    old, new = body["by_software_version"]
    assert (old["software_version"], new["software_version"]) == ("2026.9.1", "2026.10.0")
    assert (old["judged_trips"], old["failure_rate"]) == (4, 0.25)
    assert (new["judged_trips"], new["failure_rate"]) == (3, round(2 / 3, 4))
    for key in ("completed_trips", "failed", "unknown", "not_validated", "judged_trips"):
        assert old[key] + new[key] == body["arrivals"][key]


def test_an_experimental_verdict_does_not_move_the_metrics(api: TestClient, db: Session) -> None:
    trip = _trip(db, make_software_version(db), None)
    _verdict(db, trip, SUCCESS, is_current=False)
    _verdict(db, trip, INCORRECT, thresholds_hash="f" * 64)  # tighter radius, now current
    db.commit()

    arrivals = api.get(URL, headers=_headers(api, db, UserRole.QA_ENGINEER)).json()["arrivals"]

    assert (arrivals["completed_trips"], arrivals["successful"], arrivals["failed"]) == (1, 1, 0)


def test_a_trip_judged_again_after_a_data_change_is_counted_once(
    api: TestClient, db: Session
) -> None:
    trip = _trip(db, make_software_version(db), None)
    _verdict(db, trip, INCORRECT, facts_hash="a" * 64, is_current=False, is_latest_run=False)
    _verdict(db, trip, SUCCESS, facts_hash="b" * 64)
    db.commit()

    arrivals = api.get(URL, headers=_headers(api, db, UserRole.QA_ENGINEER)).json()["arrivals"]

    assert (arrivals["completed_trips"], arrivals["successful"], arrivals["failed"]) == (1, 1, 0)


def test_period_is_half_open_and_filters_trips_and_incidents(
    api: TestClient, db: Session, versions: tuple[SoftwareVersion, SoftwareVersion]
) -> None:
    make_incident(db, occurred_at=T0)
    make_incident(db, occurred_at=T0 + timedelta(days=10))
    db.commit()
    headers = _headers(api, db, UserRole.NAVIGATION_ENGINEER)
    boundary = (T0 + timedelta(days=10)).isoformat()

    before = api.get(URL, headers=headers, params={"period_to": boundary}).json()
    after = api.get(URL, headers=headers, params={"period_from": boundary}).json()

    assert (before["arrivals"]["completed_trips"], before["incidents"]["total"]) == (5, 1)
    assert (after["arrivals"]["completed_trips"], after["incidents"]["total"]) == (4, 1)


def test_real_and_simulated_data_can_be_separated(api: TestClient, db: Session) -> None:
    version = make_software_version(db)
    _trip(db, version, INCORRECT)
    _trip(db, version, SUCCESS, is_simulated=False)
    db.commit()
    headers = _headers(api, db, UserRole.QA_ENGINEER)

    real = api.get(URL, headers=headers, params={"is_simulated": "false"}).json()["arrivals"]

    assert (real["completed_trips"], real["failure_rate"]) == (1, 0.0)


def test_incidents_are_open_until_resolved(api: TestClient, db: Session) -> None:
    make_incident(db)
    make_incident(db, status=IncidentStatus.CONFIRMED)
    make_incident(
        db, status=IncidentStatus.RESOLVED, resolution_reason=ResolutionReason.DUPLICATE
    )
    db.commit()

    incidents = api.get(URL, headers=_headers(api, db, UserRole.QA_ENGINEER)).json()["incidents"]

    assert (incidents["total"], incidents["open"], incidents["resolved"]) == (3, 2, 1)
    assert incidents["by_status"] == {
        "reported": 1,
        "under_investigation": 0,
        "confirmed": 1,
        "pending_validation": 0,
        "resolved": 1,
    }


def test_without_trips_the_failure_rate_is_null_not_zero(api: TestClient, db: Session) -> None:
    body = api.get(URL, headers=_headers(api, db, UserRole.QA_ENGINEER)).json()

    assert body["arrivals"]["completed_trips"] == 0
    assert body["arrivals"]["failure_rate"] is None
    assert body["by_software_version"] == []


def test_owners_cannot_read_metrics(api: TestClient, db: Session) -> None:
    response = api.get(URL, headers=_headers(api, db, UserRole.VEHICLE_OWNER))

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "ROLE_NOT_ALLOWED"


def test_period_needs_a_time_zone(api: TestClient, db: Session) -> None:
    headers = _headers(api, db, UserRole.QA_ENGINEER)

    response = api.get(URL, headers=headers, params={"period_from": "2026-11-01T00:00:00"})

    assert response.status_code == 422
