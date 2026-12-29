import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, or_, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.enums import RoutingEngine
from app.modules.routing.models import RouteComputation, RoutingConfiguration


@dataclass(frozen=True)
class ComputationRow:
    computation: RouteComputation
    configuration: RoutingConfiguration
    route_geojson: str | None


def get_config(db: Session, config_id: uuid.UUID) -> RoutingConfiguration | None:
    return db.get(RoutingConfiguration, config_id)


def find_config_clash(
    db: Session, *, name: str, version: str, config_hash: str
) -> RoutingConfiguration | None:
    """An existing configuration with the same name and version, or that routes the same."""
    return db.scalar(
        select(RoutingConfiguration)
        .where(
            or_(
                RoutingConfiguration.config_hash == config_hash,
                (RoutingConfiguration.name == name) & (RoutingConfiguration.version == version),
            )
        )
        .limit(1)
    )


def insert_config(db: Session, values: dict[str, Any]) -> uuid.UUID | None:
    """None when a unique key (name + version, or config hash) already holds a row."""
    statement = (
        insert(RoutingConfiguration)
        .values(**values)
        .on_conflict_do_nothing()
        .returning(RoutingConfiguration.id)
    )
    return db.execute(statement).scalar_one_or_none()


def list_configs(
    db: Session, *, engine: RoutingEngine | None, offset: int, limit: int
) -> tuple[list[RoutingConfiguration], int]:
    query = select(RoutingConfiguration)
    if engine is not None:
        query = query.where(RoutingConfiguration.engine == engine)
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = db.scalars(
        query.order_by(RoutingConfiguration.name, RoutingConfiguration.version)
        .offset(offset)
        .limit(limit)
    ).all()
    return list(rows), total


def find_ok_computation_id(db: Session, request_hash: str) -> uuid.UUID | None:
    return db.scalar(
        select(RouteComputation.id).where(
            RouteComputation.request_hash == request_hash, RouteComputation.status == "ok"
        )
    )


def insert_computation(db: Session, values: dict[str, Any]) -> uuid.UUID | None:
    """Insert a computation. For an ok route whose request was already computed (a
    concurrent copy won), nothing is inserted and None is returned. The partial index
    predicate is a literal: a bound parameter stops matching once psycopg prepares the
    statement (D-5.14)."""
    statement = (
        insert(RouteComputation)
        .values(**values)
        .on_conflict_do_nothing(
            index_elements=[RouteComputation.request_hash],
            index_where=text("status = 'ok'"),
        )
        .returning(RouteComputation.id)
    )
    return db.execute(statement).scalar_one_or_none()


def _computation_query() -> Any:
    route: Any = func.ST_AsGeoJSON(RouteComputation.geometry)
    return select(RouteComputation, RoutingConfiguration, route).join(
        RoutingConfiguration,
        RoutingConfiguration.id == RouteComputation.routing_configuration_id,
    )


def get_computation(db: Session, computation_id: uuid.UUID) -> ComputationRow | None:
    row = db.execute(
        _computation_query().where(RouteComputation.id == computation_id)
    ).one_or_none()
    return None if row is None else ComputationRow(row[0], row[1], row[2])


def list_trip_computations(
    db: Session, trip_id: uuid.UUID, *, offset: int, limit: int
) -> tuple[list[ComputationRow], int]:
    total = (
        db.scalar(
            select(func.count())
            .select_from(RouteComputation)
            .where(RouteComputation.trip_id == trip_id)
        )
        or 0
    )
    rows = db.execute(
        _computation_query()
        .where(RouteComputation.trip_id == trip_id)
        .order_by(RouteComputation.computed_at.desc(), RouteComputation.id)
        .offset(offset)
        .limit(limit)
    ).all()
    return [ComputationRow(r[0], r[1], r[2]) for r in rows], total
