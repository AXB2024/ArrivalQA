"""Database-level guarantees the services will rely on: uniqueness, idempotency keys,
lifecycle invariants and spatial behaviour. Raw SQL is used where the point is that the
database itself (not just the ORM) enforces the rule."""

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from app.core.enums import (
    IncidentSource,
    IncidentStatus,
    ResolutionReason,
    SimulationLabel,
    TelemetryEventType,
    ValidationOutcome,
    ValidationSubject,
)
from app.db.models import ArrivalValidation, DestinationArrivalPoint, TelemetryEvent
from tests.integration.factories import (
    BASE_LAT,
    BASE_LON,
    make_arrival_point,
    make_destination,
    make_incident,
    make_trip,
    make_user,
    point,
)

# --- users -----------------------------------------------------------------------------


def test_email_uniqueness_is_case_insensitive(db: Session) -> None:
    make_user(db, email="Engineer@Example.com")

    with pytest.raises(IntegrityError, match="uq_users_email"):
        make_user(db, email="engineer@example.com")


def test_database_rejects_unknown_enum_values(db: Session) -> None:
    with pytest.raises(IntegrityError, match="ck_users_role"):
        db.execute(
            text(
                "INSERT INTO users (email, password_hash, full_name, role) "
                "VALUES ('x@example.com', 'h', 'X', 'superuser')"
            )
        )


# --- destinations & arrival points -----------------------------------------------------


def test_only_one_active_primary_arrival_point_per_destination(db: Session) -> None:
    destination = make_destination(db)
    make_arrival_point(db, destination, is_primary=True)

    with pytest.raises(IntegrityError, match="uq_destination_arrival_points_one_primary"):
        make_arrival_point(db, destination, is_primary=True)


def test_deactivated_primary_does_not_block_a_new_primary(db: Session) -> None:
    destination = make_destination(db)
    make_arrival_point(db, destination, is_primary=True, is_active=False)

    make_arrival_point(db, destination, is_primary=True)  # no error


def test_primary_arrival_point_must_be_acceptable(db: Session) -> None:
    destination = make_destination(db)

    with pytest.raises(IntegrityError, match="ck_destination_arrival_points_primary_is_acceptable"):
        make_arrival_point(db, destination, is_primary=True, is_acceptable=False)


def test_deleting_destination_cascades_to_arrival_points(db: Session) -> None:
    destination = make_destination(db)
    arrival_point = make_arrival_point(db, destination)
    db.expunge(arrival_point)

    db.execute(text("DELETE FROM destinations WHERE id = :id"), {"id": destination.id})

    assert db.get(DestinationArrivalPoint, arrival_point.id) is None


def test_geography_distance_is_in_metres(db: Session) -> None:
    destination = make_destination(db)
    a = make_arrival_point(db, destination, location=point(BASE_LON, BASE_LAT))
    # 0.001 degrees of latitude is roughly 111 metres anywhere on Earth.
    b = make_arrival_point(db, destination, location=point(BASE_LON, BASE_LAT + 0.001))

    distance = db.scalar(
        select(func.ST_Distance(DestinationArrivalPoint.location, b.location)).where(
            DestinationArrivalPoint.id == a.id
        )
    )

    assert distance == pytest.approx(111, abs=1.5)


# --- trips & telemetry -----------------------------------------------------------------


def test_external_trip_id_is_unique(db: Session) -> None:
    trip = make_trip(db)

    with pytest.raises(IntegrityError, match="uq_trips_external_trip_id"):
        make_trip(db, external_trip_id=trip.external_trip_id)


def test_simulation_label_only_allowed_on_simulated_trips(db: Session) -> None:
    with pytest.raises(IntegrityError, match="ck_trips_label_only_on_simulated"):
        make_trip(db, is_simulated=False, simulation_label=SimulationLabel.SUCCESS)


def test_resent_telemetry_events_are_ignored_with_on_conflict(db: Session) -> None:
    trip = make_trip(db)
    events = [
        {
            "trip_id": trip.id,
            "sequence_no": sequence_no,
            "recorded_at": trip.started_at,
            "event_type": TelemetryEventType.GPS_FIX,
            "location": point(BASE_LON, BASE_LAT + sequence_no * 0.0001),
        }
        for sequence_no in range(3)
    ]
    statement = (
        insert(TelemetryEvent)
        .values(events)
        .on_conflict_do_nothing(constraint="uq_telemetry_events_trip_id_sequence_no")
        # rowcount is unreliable for batched multi-row inserts; RETURNING lists what landed.
        .returning(TelemetryEvent.sequence_no)
    )

    first = db.execute(statement).scalars().all()
    resent = db.execute(statement).scalars().all()

    assert sorted(first) == [0, 1, 2]
    assert resent == []
    count = db.scalar(select(func.count()).where(TelemetryEvent.trip_id == trip.id))
    assert count == 3


# --- incidents -------------------------------------------------------------------------


def test_one_auto_detected_incident_per_trip(db: Session) -> None:
    trip = make_trip(db)
    make_incident(db, trip_id=trip.id, vehicle_id=trip.vehicle_id,
                  software_version_id=trip.software_version_id)

    with pytest.raises(IntegrityError, match="uq_incidents_auto_detected_trip"):
        make_incident(db, trip_id=trip.id, vehicle_id=trip.vehicle_id,
                      software_version_id=trip.software_version_id)


def test_owner_report_may_coexist_with_auto_detected_incident(db: Session) -> None:
    trip = make_trip(db)
    owner = make_user(db)
    common = {
        "trip_id": trip.id,
        "vehicle_id": trip.vehicle_id,
        "software_version_id": trip.software_version_id,
    }
    make_incident(db, **common)

    make_incident(db, source=IncidentSource.OWNER_REPORT, reporter_id=owner.id, **common)


def test_owner_idempotency_key_is_unique_per_reporter(db: Session) -> None:
    owner = make_user(db)
    keyed = {
        "source": IncidentSource.OWNER_REPORT,
        "reporter_id": owner.id,
        "client_request_id": "retry-key-1",
        "request_hash": "a" * 64,
    }
    make_incident(db, **keyed)

    with pytest.raises(IntegrityError, match="uq_incidents_reporter_client_request"):
        make_incident(db, **keyed)


def test_owner_report_requires_reporter(db: Session) -> None:
    with pytest.raises(IntegrityError, match="ck_incidents_owner_report_has_reporter"):
        make_incident(db, source=IncidentSource.OWNER_REPORT, reporter_id=None)


def test_resolved_status_requires_resolution_reason(db: Session) -> None:
    with pytest.raises(IntegrityError, match="ck_incidents_resolution_reason_iff_resolved"):
        make_incident(db, status=IncidentStatus.RESOLVED)


def test_resolution_reason_only_on_resolved_incidents(db: Session) -> None:
    with pytest.raises(IntegrityError, match="ck_incidents_resolution_reason_iff_resolved"):
        make_incident(db, resolution_reason=ResolutionReason.FIXED)


def test_concurrent_incident_update_is_rejected(db: Session) -> None:
    incident = make_incident(db)
    assert incident.lock_version == 1

    # Another writer bumps the version behind this session's back.
    db.execute(
        text("UPDATE incidents SET lock_version = lock_version + 1 WHERE id = :id"),
        {"id": incident.id},
    )
    incident.status = IncidentStatus.UNDER_INVESTIGATION

    with pytest.raises(StaleDataError):
        db.flush()


# --- arrival validations ---------------------------------------------------------------


def _validation(trip_id: object, **overrides: object) -> ArrivalValidation:
    values: dict[str, object] = {
        "subject_type": ValidationSubject.TRIP,
        "trip_id": trip_id,
        "outcome": ValidationOutcome.SUCCESS,
        "reason_code": "WITHIN_PRIMARY_RADIUS",
        "explanation": "test",
        "metrics": {},
        "thresholds": {},
        "engine_version": "1.0.0",
        "thresholds_hash": "t" * 64,
        "facts_hash": "f" * 64,
    }
    return ArrivalValidation(**(values | overrides))


def test_validation_must_reference_exactly_one_subject(db: Session) -> None:
    trip = make_trip(db)
    incident = make_incident(db)
    db.add(_validation(trip.id, incident_id=incident.id))

    with pytest.raises(IntegrityError, match="ck_arrival_validations_exactly_one_subject"):
        db.flush()


def test_only_one_current_validation_per_trip(db: Session) -> None:
    trip = make_trip(db)
    db.add(_validation(trip.id))
    db.flush()
    db.add(_validation(trip.id, thresholds_hash="u" * 64))

    with pytest.raises(IntegrityError, match="uq_arrival_validations_current_trip"):
        db.flush()


def test_same_engine_version_thresholds_and_facts_validate_a_trip_once(db: Session) -> None:
    trip = make_trip(db)
    db.add(_validation(trip.id, is_current=False, is_latest_run=False))
    db.add(_validation(trip.id, is_current=False, facts_hash="g" * 64))  # changed facts: fine
    db.flush()
    db.add(_validation(trip.id, is_current=False, is_latest_run=False))

    with pytest.raises(IntegrityError, match="uq_arrival_validations_trip_run"):
        db.flush()


def test_only_one_latest_run_per_trip_engine_version_and_thresholds(db: Session) -> None:
    trip = make_trip(db)
    db.add(_validation(trip.id, is_current=False))
    db.flush()
    db.add(_validation(trip.id, is_current=False, facts_hash="g" * 64))

    with pytest.raises(IntegrityError, match="uq_arrival_validations_latest_trip_run"):
        db.flush()
