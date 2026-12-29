import uuid
from dataclasses import dataclass

from sqlalchemy import Select, exists, func, select
from sqlalchemy.orm import Session

from app.core.enums import DestinationCategory
from app.core.geo import Coordinate, coordinate_ewkt
from app.modules.destinations.models import Destination, DestinationArrivalPoint


@dataclass(frozen=True)
class DestinationRow:
    destination: Destination
    active_point_count: int


@dataclass(frozen=True)
class ArrivalPointRow:
    point: DestinationArrivalPoint
    frontage_geojson: str | None


def destination_exists(db: Session, destination_id: uuid.UUID) -> bool:
    return bool(db.scalar(select(exists().where(Destination.id == destination_id))))


def _active_point_count() -> Select[tuple[uuid.UUID, int]]:
    return (
        select(DestinationArrivalPoint.destination_id, func.count().label("n"))
        .where(DestinationArrivalPoint.is_active)
        .group_by(DestinationArrivalPoint.destination_id)
    )


def _escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def list_destinations(
    db: Session,
    *,
    category: DestinationCategory | None,
    name_contains: str | None,
    offset: int,
    limit: int,
) -> tuple[list[DestinationRow], int]:
    counts = _active_point_count().subquery()
    query = select(Destination, func.coalesce(counts.c.n, 0)).outerjoin(
        counts, counts.c.destination_id == Destination.id
    )
    if category is not None:
        query = query.where(Destination.category == category)
    if name_contains:
        query = query.where(
            Destination.name.ilike(f"%{_escape_like(name_contains)}%", escape="\\")
        )
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = db.execute(query.order_by(Destination.name, Destination.id).offset(offset).limit(limit))
    return [DestinationRow(row[0], row[1]) for row in rows], total


def get_destination(
    db: Session, destination_id: uuid.UUID
) -> tuple[Destination, str | None] | None:
    """The destination and its footprint as GeoJSON text."""
    row = db.execute(
        select(Destination, func.ST_AsGeoJSON(Destination.footprint)).where(
            Destination.id == destination_id
        )
    ).one_or_none()
    return None if row is None else (row[0], row[1])


def list_arrival_points(
    db: Session, destination_id: uuid.UUID, *, include_inactive: bool
) -> list[ArrivalPointRow]:
    query = select(
        DestinationArrivalPoint, func.ST_AsGeoJSON(DestinationArrivalPoint.frontage_line)
    ).where(DestinationArrivalPoint.destination_id == destination_id)
    if not include_inactive:
        query = query.where(DestinationArrivalPoint.is_active)
    rows = db.execute(
        query.order_by(
            DestinationArrivalPoint.is_primary.desc(),
            DestinationArrivalPoint.label,
        )
    )
    return [ArrivalPointRow(row[0], row[1]) for row in rows]


def primary_point(db: Session, destination_id: uuid.UUID) -> DestinationArrivalPoint | None:
    return db.scalar(
        select(DestinationArrivalPoint).where(
            DestinationArrivalPoint.destination_id == destination_id,
            DestinationArrivalPoint.is_primary,
            DestinationArrivalPoint.is_active,
        )
    )


def nearest_destination(
    db: Session, location: Coordinate, within_m: float
) -> uuid.UUID | None:
    """The destination whose footprint (or, without one, geocode point) is nearest to
    `location`, if any lies within `within_m` metres."""
    here = func.ST_GeogFromText(coordinate_ewkt(location))
    shape = func.coalesce(Destination.footprint, Destination.location)
    return db.scalar(
        select(Destination.id)
        .where(func.ST_DWithin(shape, here, within_m))
        .order_by(func.ST_Distance(shape, here), Destination.id)
        .limit(1)
    )
