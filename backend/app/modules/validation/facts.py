"""Everything the engine's verdict depends on, measured by PostGIS in one place.

The engine (engine.py) is pure Python over these facts, so its rules can be unit-tested
without a database, while every distance comes from PostGIS on the geography type
(metres on the Earth's surface, D-2.1).
"""

import hashlib
import json
import uuid
from dataclasses import asdict, dataclass
from typing import Any

from pydantic import BaseModel
from sqlalchemy import ColumnElement, and_, func, literal, null, select
from sqlalchemy.orm import Session

from app.core.enums import ArrivalPointKind, TripStatus
from app.core.geo import Coordinate, coordinate_ewkt
from app.modules.destinations.models import Destination, DestinationArrivalPoint
from app.modules.validation.thresholds import ValidationThresholds


@dataclass(frozen=True)
class ValidationInput:
    """What is being judged: a trip's arrival or the arrival in an owner's report."""

    destination_id: uuid.UUID | None
    actual: Coordinate | None
    planned: Coordinate | None
    requested: Coordinate | None
    arrival_accuracy_m: float | None = None
    trip_status: TripStatus | None = None  # None for owner reports, which have no trip state


@dataclass(frozen=True)
class PointSource:
    """Where the arrival points come from. By default a destination's active points; a
    regression test passes its own frozen copy, which has the same columns."""

    model: Any  # DestinationArrivalPoint or a table with the same point columns
    condition: ColumnElement[bool]


@dataclass(frozen=True)
class Relation:
    """How a location (the stop or the planned endpoint) relates to one arrival point."""

    distance_m: float
    # The straight line from the point to the location crosses the point's frontage line
    # (the street centreline in front of it), so the location is across the street.
    crosses_frontage: bool
    frontage_offset_m: float | None  # distance from the location to the frontage line


@dataclass(frozen=True)
class PointFacts:
    id: uuid.UUID
    label: str
    kind: ArrivalPointKind
    is_primary: bool
    is_acceptable: bool
    acceptance_radius_m: float | None
    has_frontage: bool
    actual: Relation | None
    planned: Relation | None


@dataclass(frozen=True)
class OtherPoint:
    """The nearest active arrival point of a *different* destination."""

    destination_id: uuid.UUID
    destination_name: str
    point_id: uuid.UUID
    label: str
    acceptance_radius_m: float | None
    distance_m: float


@dataclass(frozen=True)
class OtherFootprint:
    destination_id: uuid.UUID
    destination_name: str


@dataclass(frozen=True)
class ValidationFacts:
    input: ValidationInput
    destination_name: str | None  # None when there is no destination or the id is unknown
    has_footprint: bool
    inside_own_footprint: bool | None  # None without a stop or a footprint
    actual_to_footprint_m: float | None
    points: tuple[PointFacts, ...]
    other_footprint: OtherFootprint | None
    other_point: OtherPoint | None
    requested_to_destination_m: float | None
    requested_to_planned_m: float | None
    planned_to_actual_m: float | None
    requested_to_actual_m: float | None

    def digest(self) -> str:
        """Fingerprint of everything the engine sees. Part of a stored verdict's key, so a
        moved entrance, a new radius or a changed neighbour gives a new verdict (D-5.24)."""
        canonical = json.dumps(
            asdict(self), default=_json_value, sort_keys=True, separators=(",", ":")
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _json_value(value: object) -> object:
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, BaseModel):  # Coordinate
        return value.model_dump(mode="json")
    raise TypeError(f"Can't fingerprint a {type(value).__name__}")


def _geog(coordinate: Coordinate) -> ColumnElement[Any]:
    return func.ST_GeogFromText(literal(coordinate_ewkt(coordinate)))


def _relation_columns(
    point: Any, location: Coordinate | None, prefix: str
) -> list[ColumnElement[Any]]:
    if location is None:
        return [null().label(f"{prefix}_{name}") for name in ("distance", "crosses", "offset")]
    here = _geog(location)
    segment = func.geography(func.ST_MakeLine(func.geometry(point.location), func.geometry(here)))
    return [
        func.ST_Distance(point.location, here).label(f"{prefix}_distance"),
        and_(point.frontage_line.isnot(None), func.ST_Intersects(point.frontage_line, segment))
        .label(f"{prefix}_crosses"),
        func.ST_Distance(point.frontage_line, here).label(f"{prefix}_offset"),
    ]


def _relation(row: Any, prefix: str) -> Relation | None:
    distance = getattr(row, f"{prefix}_distance")
    if distance is None:
        return None
    return Relation(
        distance_m=float(distance),
        crosses_frontage=bool(getattr(row, f"{prefix}_crosses")),
        frontage_offset_m=_optional_float(getattr(row, f"{prefix}_offset")),
    )


def _optional_float(value: Any) -> float | None:
    return None if value is None else float(value)


def live_points(destination_id: uuid.UUID | None) -> PointSource:
    point = DestinationArrivalPoint
    return PointSource(point, and_(point.destination_id == destination_id, point.is_active))


def _points(db: Session, data: ValidationInput, source: PointSource) -> tuple[PointFacts, ...]:
    point = source.model
    rows = db.execute(
        select(
            point.id,
            point.label,
            point.kind,
            point.is_primary,
            point.is_acceptable,
            point.acceptance_radius_m,
            point.frontage_line.isnot(None).label("has_frontage"),
            *_relation_columns(point, data.actual, "actual"),
            *_relation_columns(point, data.planned, "planned"),
        )
        .where(source.condition)
        .order_by(point.label)
    ).all()
    return tuple(
        PointFacts(
            id=row.id,
            label=row.label,
            kind=row.kind,
            is_primary=row.is_primary,
            is_acceptable=row.is_acceptable,
            acceptance_radius_m=row.acceptance_radius_m,
            has_frontage=row.has_frontage,
            actual=_relation(row, "actual"),
            planned=_relation(row, "planned"),
        )
        for row in rows
    )


def _distance(a: Coordinate | None, b: Coordinate | None) -> ColumnElement[Any]:
    if a is None or b is None:
        return null()
    return func.ST_Distance(_geog(a), _geog(b))


def _others(
    db: Session, data: ValidationInput, actual: Coordinate, search_m: float
) -> tuple[OtherFootprint | None, OtherPoint | None]:
    here = _geog(actual)
    footprint = db.execute(
        select(Destination.id, Destination.name)
        .where(Destination.id != data.destination_id, func.ST_Covers(Destination.footprint, here))
        .order_by(Destination.name)
        .limit(1)
    ).one_or_none()
    point = DestinationArrivalPoint
    distance = func.ST_Distance(point.location, here)
    nearest = db.execute(
        select(
            Destination.id,
            Destination.name,
            point.id,
            point.label,
            point.acceptance_radius_m,
            distance.label("distance"),
        )
        .join(Destination, Destination.id == point.destination_id)
        .where(
            point.destination_id != data.destination_id,
            point.is_active,
            func.ST_DWithin(point.location, here, search_m),
        )
        .order_by(distance, point.id)
        .limit(1)
    ).one_or_none()
    return (
        None if footprint is None else OtherFootprint(footprint[0], footprint[1]),
        None
        if nearest is None
        else OtherPoint(
            destination_id=nearest[0],
            destination_name=nearest[1],
            point_id=nearest[2],
            label=nearest[3],
            acceptance_radius_m=nearest[4],
            distance_m=float(nearest[5]),
        ),
    )


def gather_facts(
    db: Session,
    data: ValidationInput,
    thresholds: ValidationThresholds,
    points: PointSource | None = None,
) -> ValidationFacts:
    pairs = db.execute(
        select(
            _distance(data.requested, data.planned),
            _distance(data.planned, data.actual),
            _distance(data.requested, data.actual),
        )
    ).one()
    empty = ValidationFacts(
        input=data,
        destination_name=None,
        has_footprint=False,
        inside_own_footprint=None,
        actual_to_footprint_m=None,
        points=(),
        other_footprint=None,
        other_point=None,
        requested_to_destination_m=None,
        requested_to_planned_m=_optional_float(pairs[0]),
        planned_to_actual_m=_optional_float(pairs[1]),
        requested_to_actual_m=_optional_float(pairs[2]),
    )
    if data.destination_id is None:
        return empty

    actual = None if data.actual is None else _geog(data.actual)
    requested = None if data.requested is None else _geog(data.requested)
    destination = db.execute(
        select(
            Destination.name,
            Destination.footprint.isnot(None),
            null() if actual is None else func.ST_Covers(Destination.footprint, actual),
            null() if actual is None else func.ST_Distance(Destination.footprint, actual),
            null() if requested is None else func.ST_Distance(Destination.location, requested),
        ).where(Destination.id == data.destination_id)
    ).one_or_none()
    if destination is None:
        return empty

    other_footprint, other_point = (None, None)
    if data.actual is not None:
        other_footprint, other_point = _others(
            db, data, data.actual, thresholds.other_property_search_m
        )
    return ValidationFacts(
        input=data,
        destination_name=destination[0],
        has_footprint=bool(destination[1]),
        inside_own_footprint=None if destination[2] is None else bool(destination[2]),
        actual_to_footprint_m=_optional_float(destination[3]),
        points=_points(db, data, points or live_points(data.destination_id)),
        other_footprint=other_footprint,
        other_point=other_point,
        requested_to_destination_m=_optional_float(destination[4]),
        requested_to_planned_m=empty.requested_to_planned_m,
        planned_to_actual_m=empty.planned_to_actual_m,
        requested_to_actual_m=empty.requested_to_actual_m,
    )
