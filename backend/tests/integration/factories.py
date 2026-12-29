"""Minimal row builders for integration tests. Each adds the row and flushes, so the
caller gets database-assigned values and constraint errors surface immediately."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy.orm import Session

from app.core.enums import (
    ArrivalPointKind,
    DataSource,
    DestinationCategory,
    FailureCategory,
    IncidentSource,
    TripStatus,
    UserRole,
    VehicleModel,
)
from app.core.security import hash_password
from app.db.models import (
    Destination,
    DestinationArrivalPoint,
    Incident,
    SoftwareVersion,
    Trip,
    User,
    Vehicle,
)

# A point near San Francisco's Civic Center; tests offset from it in degrees.
BASE_LON, BASE_LAT = -122.4194, 37.7793


def point(lon: float = BASE_LON, lat: float = BASE_LAT) -> str:
    return f"SRID=4326;POINT({lon} {lat})"


def _unique(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:10]}"


def _save[T](db: Session, row: T) -> T:
    db.add(row)
    db.flush()
    return row


def make_user(db: Session, **overrides: Any) -> User:
    values: dict[str, Any] = {
        "email": f"{_unique('user')}@example.com",
        "password_hash": "not-a-real-hash",
        "full_name": "Test User",
        "role": UserRole.VEHICLE_OWNER,
    }
    return _save(db, User(**(values | overrides)))


DEFAULT_PASSWORD = "correct horse battery"


def make_user_with_password(
    db: Session, role: UserRole, password: str = DEFAULT_PASSWORD, **overrides: Any
) -> User:
    """A user that can actually log in. Committed so API calls can't roll it back."""
    user = make_user(db, role=role, password_hash=hash_password(password), **overrides)
    db.commit()
    return user


def make_software_version(db: Session, **overrides: Any) -> SoftwareVersion:
    values: dict[str, Any] = {"version": _unique("2026.1"), "is_simulated": True}
    return _save(db, SoftwareVersion(**(values | overrides)))


def make_vehicle(db: Session, **overrides: Any) -> Vehicle:
    values: dict[str, Any] = {
        "anonymized_vehicle_id": _unique("veh"),
        "model": VehicleModel.MODEL_Y,
        "is_simulated": True,
    }
    values |= overrides
    if "software_version_id" not in values:
        values["software_version_id"] = make_software_version(db).id
    return _save(db, Vehicle(**values))


def make_destination(db: Session, **overrides: Any) -> Destination:
    values: dict[str, Any] = {
        "name": _unique("Test Hospital"),
        "category": DestinationCategory.HOSPITAL,
        "address": "1 Test Street, San Francisco, CA",
        "location": point(),
        "data_source": DataSource.MANUALLY_CURATED,
        "source_attribution": "test fixture",
    }
    return _save(db, Destination(**(values | overrides)))


def make_arrival_point(
    db: Session, destination: Destination, **overrides: Any
) -> DestinationArrivalPoint:
    values: dict[str, Any] = {
        "destination_id": destination.id,
        "label": _unique("Entrance"),
        "kind": ArrivalPointKind.MAIN_ENTRANCE,
        "location": point(),
        "data_source": DataSource.MANUALLY_CURATED,
    }
    return _save(db, DestinationArrivalPoint(**(values | overrides)))


def make_trip(db: Session, **overrides: Any) -> Trip:
    started = datetime.now(UTC) - timedelta(hours=1)
    values: dict[str, Any] = {
        "external_trip_id": _unique("trip"),
        "payload_hash": "0" * 64,
        "origin": point(BASE_LON - 0.02, BASE_LAT - 0.02),
        "requested_destination_text": "Test Hospital",
        "requested_point": point(),
        "actual_arrival": point(),
        "started_at": started,
        "ended_at": started + timedelta(minutes=20),
        "status": TripStatus.COMPLETED,
        "is_simulated": True,
    }
    values |= overrides
    if "vehicle_id" not in values:
        vehicle = make_vehicle(db)
        values["vehicle_id"] = vehicle.id
        values.setdefault("software_version_id", vehicle.software_version_id)
    return _save(db, Trip(**values))


def make_incident(db: Session, **overrides: Any) -> Incident:
    values: dict[str, Any] = {
        "source": IncidentSource.AUTO_DETECTED,
        "intended_destination_text": "Test Hospital",
        "intended_arrival": point(),
        "actual_arrival": point(BASE_LON + 0.001, BASE_LAT),
        "vehicle_model": VehicleModel.MODEL_Y,
        "occurred_at": datetime.now(UTC) - timedelta(minutes=30),
        "description": "Routed to the loading dock instead of the main entrance.",
        "category": FailureCategory.INCORRECT_ENTRANCE,
        "is_simulated": True,
    }
    values |= overrides
    if "vehicle_id" not in values:
        vehicle = make_vehicle(db)
        values["vehicle_id"] = vehicle.id
        values.setdefault("software_version_id", vehicle.software_version_id)
    return _save(db, Incident(**values))
