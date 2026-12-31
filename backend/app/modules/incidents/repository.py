import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import ColumnElement, Select, and_, func, or_, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.enums import FailureCategory, IncidentSource, IncidentStatus
from app.modules.incidents.models import Incident, IncidentHistory
from app.modules.vehicles.models import SoftwareVersion, Vehicle


@dataclass(frozen=True)
class IncidentRow:
    incident: Incident
    software_version: str


@dataclass(frozen=True)
class IncidentFilters:
    visible_to_owner: uuid.UUID | None = None
    status: IncidentStatus | None = None
    category: FailureCategory | None = None
    source: IncidentSource | None = None
    destination_id: uuid.UUID | None = None
    vehicle_id: uuid.UUID | None = None
    trip_id: uuid.UUID | None = None
    software_version: str | None = None
    assigned_to: uuid.UUID | None = None
    is_simulated: bool | None = None
    occurred_from: datetime | None = None
    occurred_to: datetime | None = None


def find_by_request(
    db: Session, reporter_id: uuid.UUID, client_request_id: str
) -> tuple[uuid.UUID, str | None] | None:
    """(incident id, request hash) of an earlier report sent with the same Idempotency-Key."""
    row = db.execute(
        select(Incident.id, Incident.request_hash).where(
            Incident.reporter_id == reporter_id, Incident.client_request_id == client_request_id
        )
    ).one_or_none()
    return None if row is None else (row[0], row[1])


def insert_report(db: Session, values: dict[str, Any]) -> uuid.UUID | None:
    """Insert an owner report; None means one with the same (reporter, Idempotency-Key)
    already exists, which the partial unique index decides (D-5.25)."""
    statement = (
        insert(Incident)
        .values(**values)
        .on_conflict_do_nothing(
            index_elements=[Incident.reporter_id, Incident.client_request_id],
            index_where=Incident.client_request_id.isnot(None),
        )
        .returning(Incident.id)
    )
    return db.execute(statement).scalar_one_or_none()


def insert_auto_detected(db: Session, values: dict[str, Any]) -> uuid.UUID | None:
    """Insert an auto-detected incident; None means the trip already has one."""
    statement = (
        insert(Incident)
        .values(**values)
        .on_conflict_do_nothing(
            index_elements=[Incident.trip_id],
            # A literal, not a bind parameter: PostgreSQL can only match the partial
            # unique index when the predicate is written out exactly.
            index_where=text("source = 'auto_detected'"),
        )
        .returning(Incident.id)
    )
    return db.execute(statement).scalar_one_or_none()


def find_auto_detected(db: Session, trip_id: uuid.UUID) -> uuid.UUID | None:
    return db.scalar(
        select(Incident.id).where(
            Incident.trip_id == trip_id, Incident.source == IncidentSource.AUTO_DETECTED
        )
    )


def add_history(
    db: Session,
    incident_id: uuid.UUID,
    *,
    from_status: IncidentStatus | None,
    to_status: IncidentStatus,
    changed_by: uuid.UUID | None,
    note: str | None,
) -> None:
    db.add(
        IncidentHistory(
            incident_id=incident_id,
            from_status=from_status,
            to_status=to_status,
            changed_by=changed_by,
            note=note,
            # Set here, not by the database default: now() is the transaction's start time,
            # so two changes in one transaction would otherwise share a timestamp.
            changed_at=datetime.now(UTC),
        )
    )
    db.flush()


def get_model(db: Session, incident_id: uuid.UUID) -> Incident | None:
    return db.get(Incident, incident_id)


def _visible_to(owner_id: uuid.UUID) -> ColumnElement[bool]:
    """What a vehicle owner may see: their own reports, and incidents detected automatically
    on vehicles they own now. Someone else's report about the same vehicle stays hidden."""
    return or_(
        Incident.reporter_id == owner_id,
        and_(
            Incident.source == IncidentSource.AUTO_DETECTED,
            Incident.vehicle_id.in_(select(Vehicle.id).where(Vehicle.owner_id == owner_id)),
        ),
    )


def is_visible_to_owner(db: Session, incident_id: uuid.UUID, owner_id: uuid.UUID) -> bool:
    query = select(Incident.id).where(Incident.id == incident_id, _visible_to(owner_id))
    return db.scalar(query) is not None


def _rows() -> Select[tuple[Incident, str]]:
    return select(Incident, SoftwareVersion.version).join(
        SoftwareVersion, SoftwareVersion.id == Incident.software_version_id
    )


def get_incident(db: Session, incident_id: uuid.UUID) -> IncidentRow | None:
    row = db.execute(_rows().where(Incident.id == incident_id)).one_or_none()
    return None if row is None else IncidentRow(row[0], row[1])


def list_incidents(
    db: Session, filters: IncidentFilters, *, offset: int, limit: int
) -> tuple[list[IncidentRow], int]:
    query = _rows()
    conditions = [
        (filters.status, Incident.status),
        (filters.category, Incident.category),
        (filters.source, Incident.source),
        (filters.destination_id, Incident.destination_id),
        (filters.vehicle_id, Incident.vehicle_id),
        (filters.trip_id, Incident.trip_id),
        (filters.software_version, SoftwareVersion.version),
        (filters.assigned_to, Incident.assigned_to),
        (filters.is_simulated, Incident.is_simulated),
    ]
    for value, column in conditions:
        if value is not None:
            query = query.where(column == value)
    if filters.visible_to_owner is not None:
        query = query.where(_visible_to(filters.visible_to_owner))
    if filters.occurred_from is not None:
        query = query.where(Incident.occurred_at >= filters.occurred_from)
    if filters.occurred_to is not None:
        query = query.where(Incident.occurred_at < filters.occurred_to)
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = db.execute(
        query.order_by(Incident.occurred_at.desc(), Incident.id).offset(offset).limit(limit)
    ).all()
    return [IncidentRow(row[0], row[1]) for row in rows], total


def list_history(db: Session, incident_id: uuid.UUID) -> list[IncidentHistory]:
    return list(
        db.scalars(
            select(IncidentHistory)
            .where(IncidentHistory.incident_id == incident_id)
            .order_by(IncidentHistory.changed_at, IncidentHistory.id)
        ).all()
    )
