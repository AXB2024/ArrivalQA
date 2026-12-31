from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session

from app.core.enums import IncidentStatus, TripStatus, ValidationOutcome
from app.modules.incidents.models import Incident
from app.modules.trips.models import Trip
from app.modules.validation.models import ArrivalValidation
from app.modules.vehicles.models import SoftwareVersion


@dataclass(frozen=True)
class OverviewFilters:
    period_from: datetime | None = None
    period_to: datetime | None = None
    is_simulated: bool | None = None


def completed_trips_by_verdict(
    db: Session, filters: OverviewFilters, *, engine_version: str, thresholds_hash: str
) -> list[tuple[str, ValidationOutcome | None, int]]:
    """(software version, outcome, trips). The outcome is None for trips without a verdict
    from this engine version and threshold set."""
    query = (
        select(SoftwareVersion.version, ArrivalValidation.outcome, func.count())
        .select_from(Trip)
        .join(SoftwareVersion, SoftwareVersion.id == Trip.software_version_id)
        # At most one row per trip: uq_arrival_validations_latest_trip_run covers these columns.
        .outerjoin(
            ArrivalValidation,
            and_(
                ArrivalValidation.trip_id == Trip.id,
                ArrivalValidation.engine_version == engine_version,
                ArrivalValidation.thresholds_hash == thresholds_hash,
                ArrivalValidation.is_latest_run,
            ),
        )
        .where(Trip.status == TripStatus.COMPLETED)
        .group_by(SoftwareVersion.version, ArrivalValidation.outcome)
    )
    if filters.period_from is not None:
        query = query.where(Trip.started_at >= filters.period_from)
    if filters.period_to is not None:
        query = query.where(Trip.started_at < filters.period_to)
    if filters.is_simulated is not None:
        query = query.where(Trip.is_simulated == filters.is_simulated)
    return [(row[0], row[1], row[2]) for row in db.execute(query)]


def incidents_by_status(db: Session, filters: OverviewFilters) -> dict[IncidentStatus, int]:
    query = select(Incident.status, func.count()).group_by(Incident.status)
    if filters.period_from is not None:
        query = query.where(Incident.occurred_at >= filters.period_from)
    if filters.period_to is not None:
        query = query.where(Incident.occurred_at < filters.period_to)
    if filters.is_simulated is not None:
        query = query.where(Incident.is_simulated == filters.is_simulated)
    return {row[0]: row[1] for row in db.execute(query)}
