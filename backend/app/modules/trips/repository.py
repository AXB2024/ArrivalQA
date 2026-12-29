import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import Select, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.enums import SimulationLabel, TripStatus
from app.modules.telemetry.models import TelemetryEvent
from app.modules.trips.models import Trip
from app.modules.vehicles.models import SoftwareVersion, Vehicle


@dataclass(frozen=True)
class TripRow:
    trip: Trip
    software_version: str
    anonymized_vehicle_id: str
    vehicle_owner_id: uuid.UUID | None


@dataclass(frozen=True)
class TripFilters:
    owner_id: uuid.UUID | None = None
    vehicle_id: uuid.UUID | None = None
    software_version: str | None = None
    destination_id: uuid.UUID | None = None
    status: TripStatus | None = None
    is_simulated: bool | None = None
    simulation_label: SimulationLabel | None = None
    started_from: datetime | None = None
    started_to: datetime | None = None


def find_existing(db: Session, external_trip_id: str) -> tuple[uuid.UUID, str] | None:
    """(trip id, payload hash) of an already-ingested trip, if any."""
    row = db.execute(
        select(Trip.id, Trip.payload_hash).where(Trip.external_trip_id == external_trip_id)
    ).one_or_none()
    return None if row is None else (row[0], row[1])


def insert_if_new(db: Session, values: dict[str, Any]) -> uuid.UUID | None:
    """Insert the trip unless its external_trip_id exists; None means it already did.

    The unique constraint decides, so two simultaneous copies of a trip can't both insert.
    """
    statement = (
        insert(Trip)
        .values(**values)
        .on_conflict_do_nothing(index_elements=[Trip.external_trip_id])
        .returning(Trip.id)
    )
    return db.execute(statement).scalar_one_or_none()


def _trip_rows() -> Select[tuple[Trip, str, str, uuid.UUID | None]]:
    return (
        select(Trip, SoftwareVersion.version, Vehicle.anonymized_vehicle_id, Vehicle.owner_id)
        .join(Vehicle, Vehicle.id == Trip.vehicle_id)
        .join(SoftwareVersion, SoftwareVersion.id == Trip.software_version_id)
    )


def _apply(
    query: Select[tuple[Trip, str, str, uuid.UUID | None]], filters: TripFilters
) -> Select[tuple[Trip, str, str, uuid.UUID | None]]:
    if filters.owner_id is not None:
        query = query.where(Vehicle.owner_id == filters.owner_id)
    if filters.vehicle_id is not None:
        query = query.where(Trip.vehicle_id == filters.vehicle_id)
    if filters.software_version is not None:
        query = query.where(SoftwareVersion.version == filters.software_version)
    if filters.destination_id is not None:
        query = query.where(Trip.requested_destination_id == filters.destination_id)
    if filters.status is not None:
        query = query.where(Trip.status == filters.status)
    if filters.is_simulated is not None:
        query = query.where(Trip.is_simulated == filters.is_simulated)
    if filters.simulation_label is not None:
        query = query.where(Trip.simulation_label == filters.simulation_label)
    if filters.started_from is not None:
        query = query.where(Trip.started_at >= filters.started_from)
    if filters.started_to is not None:
        query = query.where(Trip.started_at < filters.started_to)
    return query


def list_trips(
    db: Session, filters: TripFilters, *, offset: int, limit: int
) -> tuple[list[TripRow], int]:
    query = _apply(_trip_rows(), filters)
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    # Newest first: the trip explorer looks at recent trips most often.
    rows = db.execute(
        query.order_by(Trip.started_at.desc(), Trip.id).offset(offset).limit(limit)
    ).all()
    return [TripRow(row[0], row[1], row[2], row[3]) for row in rows], total


def get_trip(db: Session, trip_id: uuid.UUID) -> TripRow | None:
    row = db.execute(_trip_rows().where(Trip.id == trip_id)).one_or_none()
    return None if row is None else TripRow(row[0], row[1], row[2], row[3])


def count_events(db: Session, trip_id: uuid.UUID) -> int:
    return db.scalar(
        select(func.count()).select_from(TelemetryEvent).where(TelemetryEvent.trip_id == trip_id)
    ) or 0


def list_events(db: Session, trip_id: uuid.UUID) -> list[TelemetryEvent]:
    return list(
        db.scalars(
            select(TelemetryEvent)
            .where(TelemetryEvent.trip_id == trip_id)
            .order_by(TelemetryEvent.sequence_no)
        ).all()
    )
