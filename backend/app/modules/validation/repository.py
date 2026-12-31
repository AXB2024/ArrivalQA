import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import Select, and_, func, select, tuple_, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.enums import (
    FailureAttribution,
    FailureCategory,
    SimulationLabel,
    ValidationOutcome,
    ValidationSubject,
)
from app.modules.incidents.models import Incident
from app.modules.trips.models import Trip
from app.modules.validation.models import ArrivalValidation


@dataclass(frozen=True)
class ValidationRow:
    validation: ArrivalValidation
    external_trip_id: str | None
    simulation_label: SimulationLabel | None
    is_simulated: bool


@dataclass(frozen=True)
class ValidationFilters:
    outcome: ValidationOutcome | None = None
    reason_code: str | None = None
    subject_type: ValidationSubject | None = None
    destination_id: uuid.UUID | None = None
    attribution: FailureAttribution | None = None
    inferred_category: FailureCategory | None = None
    is_simulated: bool | None = None
    simulation_label: SimulationLabel | None = None


def lock_trip(db: Session, trip_id: uuid.UUID) -> Trip | None:
    """Row-lock the trip so two validations of it can't both switch the current verdict."""
    return db.scalar(select(Trip).where(Trip.id == trip_id).with_for_update())


def lock_incident(db: Session, incident_id: uuid.UUID) -> None:
    db.execute(select(Incident.id).where(Incident.id == incident_id).with_for_update())


def _subject_column(subject: ValidationSubject) -> Any:
    return (
        ArrivalValidation.trip_id
        if subject == ValidationSubject.TRIP
        else ArrivalValidation.incident_id
    )


def find_run(
    db: Session,
    subject: ValidationSubject,
    subject_id: uuid.UUID,
    *,
    engine_version: str,
    thresholds_hash: str,
    facts_hash: str,
) -> ArrivalValidation | None:
    return db.scalar(
        select(ArrivalValidation).where(
            _subject_column(subject) == subject_id,
            ArrivalValidation.engine_version == engine_version,
            ArrivalValidation.thresholds_hash == thresholds_hash,
            ArrivalValidation.facts_hash == facts_hash,
        )
    )


def insert_run(db: Session, subject: ValidationSubject, values: dict[str, Any]) -> uuid.UUID | None:
    """Insert a verdict unless this subject already has one for the same engine version,
    thresholds and facts; None means it did (D-5.24)."""
    column = _subject_column(subject)
    statement = (
        insert(ArrivalValidation)
        .values(**values)
        .on_conflict_do_nothing(
            index_elements=[
                column,
                ArrivalValidation.engine_version,
                ArrivalValidation.thresholds_hash,
                ArrivalValidation.facts_hash,
            ],
            index_where=column.isnot(None),
        )
        .returning(ArrivalValidation.id)
    )
    return db.execute(statement).scalar_one_or_none()


def make_current(db: Session, validation: ArrivalValidation, subject: ValidationSubject) -> None:
    """Flag `validation` as its subject's current verdict, and as the latest run for its engine
    version and thresholds. Old flags are cleared first, so the unique indexes on them are
    never violated mid-statement."""
    column = _subject_column(subject)
    subject_id = validation.trip_id if subject == ValidationSubject.TRIP else validation.incident_id
    db.execute(
        update(ArrivalValidation)
        .where(
            column == subject_id,
            ArrivalValidation.is_current,
            ArrivalValidation.id != validation.id,
        )
        .values(is_current=False)
    )
    db.execute(
        update(ArrivalValidation)
        .where(
            column == subject_id,
            ArrivalValidation.engine_version == validation.engine_version,
            ArrivalValidation.thresholds_hash == validation.thresholds_hash,
            ArrivalValidation.is_latest_run,
            ArrivalValidation.id != validation.id,
        )
        .values(is_latest_run=False)
    )
    db.execute(
        update(ArrivalValidation)
        .where(ArrivalValidation.id == validation.id)
        .values(is_current=True, is_latest_run=True)
    )
    db.refresh(validation)


def get(db: Session, validation_id: uuid.UUID) -> ArrivalValidation | None:
    return db.get(ArrivalValidation, validation_id)


def current(
    db: Session, subject: ValidationSubject, subject_id: uuid.UUID
) -> ArrivalValidation | None:
    return db.scalar(
        select(ArrivalValidation).where(
            _subject_column(subject) == subject_id, ArrivalValidation.is_current
        )
    )


def _rows() -> Select[tuple[ArrivalValidation, str | None, SimulationLabel | None, bool]]:
    external_id: Any = Trip.external_trip_id  # NULL for incident verdicts (outer join)
    return (
        select(
            ArrivalValidation,
            external_id,
            Trip.simulation_label,
            func.coalesce(Trip.is_simulated, Incident.is_simulated),
        )
        .outerjoin(Trip, Trip.id == ArrivalValidation.trip_id)
        .outerjoin(Incident, Incident.id == ArrivalValidation.incident_id)
    )


def list_current(
    db: Session, filters: ValidationFilters, *, offset: int, limit: int
) -> tuple[list[ValidationRow], int]:
    query = _rows().where(ArrivalValidation.is_current)
    if filters.outcome is not None:
        query = query.where(ArrivalValidation.outcome == filters.outcome)
    if filters.reason_code is not None:
        query = query.where(ArrivalValidation.reason_code == filters.reason_code)
    if filters.subject_type is not None:
        query = query.where(ArrivalValidation.subject_type == filters.subject_type)
    if filters.destination_id is not None:
        query = query.where(ArrivalValidation.destination_id == filters.destination_id)
    if filters.attribution is not None:
        query = query.where(ArrivalValidation.attribution == filters.attribution)
    if filters.inferred_category is not None:
        query = query.where(ArrivalValidation.inferred_category == filters.inferred_category)
    if filters.is_simulated is not None:
        query = query.where(
            func.coalesce(Trip.is_simulated, Incident.is_simulated) == filters.is_simulated
        )
    if filters.simulation_label is not None:
        query = query.where(Trip.simulation_label == filters.simulation_label)
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = db.execute(
        query.order_by(ArrivalValidation.created_at.desc(), ArrivalValidation.id)
        .offset(offset)
        .limit(limit)
    ).all()
    return [ValidationRow(row[0], row[1], row[2], bool(row[3])) for row in rows], total


def simulation_agreement(
    db: Session, *, engine_version: str, thresholds_hash: str
) -> list[tuple[SimulationLabel, ValidationOutcome, int]]:
    """Verdict counts per simulator ground-truth label, for one engine version and
    threshold set (only the latest such verdict of each simulated trip)."""
    rows = db.execute(
        select(Trip.simulation_label, ArrivalValidation.outcome, func.count())
        .join(Trip, Trip.id == ArrivalValidation.trip_id)
        .where(
            Trip.simulation_label.isnot(None),
            ArrivalValidation.engine_version == engine_version,
            ArrivalValidation.thresholds_hash == thresholds_hash,
            ArrivalValidation.is_latest_run,
        )
        .group_by(Trip.simulation_label, ArrivalValidation.outcome)
        .order_by(Trip.simulation_label, ArrivalValidation.outcome)
    ).all()
    return [(row[0], row[1], row[2]) for row in rows]


def trips_with_latest_facts(
    db: Session,
    *,
    engine_version: str,
    thresholds_hash: str,
    after: tuple[datetime, uuid.UUID] | None,
    limit: int,
) -> list[tuple[Trip, str | None]]:
    """One batch of all trips in (started_at, id) order, each with the facts fingerprint of
    its latest verdict for this engine version and threshold set (None without one)."""
    query = (
        select(Trip, ArrivalValidation.facts_hash)
        # At most one row per trip: uq_arrival_validations_latest_trip_run.
        .outerjoin(
            ArrivalValidation,
            and_(
                ArrivalValidation.trip_id == Trip.id,
                ArrivalValidation.engine_version == engine_version,
                ArrivalValidation.thresholds_hash == thresholds_hash,
                ArrivalValidation.is_latest_run,
            ),
        )
        .order_by(Trip.started_at, Trip.id)
        .limit(limit)
    )
    if after is not None:
        query = query.where(tuple_(Trip.started_at, Trip.id) > after)
    return [(row[0], row[1]) for row in db.execute(query)]
