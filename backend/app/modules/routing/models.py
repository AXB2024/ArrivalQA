import uuid
from datetime import datetime
from typing import Any

from geoalchemy2 import WKBElement
from sqlalchemy import (
    CheckConstraint,
    Float,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.enums import PreferredSide, RouteComputationStatus, RoutingEngine
from app.db.base import Base
from app.db.columns import created_at_column, geography, gist_index, str_enum, uuid_pk


class RoutingConfiguration(Base):
    """A versioned, immutable routing setup. Baseline and candidate regression runs each
    point at one, so results can be reproduced later."""

    __tablename__ = "routing_configurations"
    __table_args__ = (
        UniqueConstraint("name", "version"),
        CheckConstraint(
            "(engine = 'fixture') = (fixture_ref IS NOT NULL)", name="fixture_ref_matches_engine"
        ),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    name: Mapped[str] = mapped_column(String(100))
    version: Mapped[str] = mapped_column(String(50))
    engine: Mapped[RoutingEngine] = mapped_column(str_enum(RoutingEngine, "engine"))
    costing: Mapped[str] = mapped_column(String(30), server_default="auto")
    costing_options: Mapped[dict[str, Any]] = mapped_column(
        JSONB, server_default=text("'{}'::jsonb")
    )
    fixture_ref: Mapped[str | None] = mapped_column(Text)
    # Which side of the street the route should reach the destination on (Valhalla only;
    # NULL lets the engine choose).
    preferred_side: Mapped[PreferredSide | None] = mapped_column(
        str_enum(PreferredSide, "preferred_side")
    )
    map_data_version: Mapped[str | None] = mapped_column(String(100))
    engine_version: Mapped[str | None] = mapped_column(String(50))
    # sha256 of the canonical configuration; two configs that route identically can't coexist.
    config_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = created_at_column()


class RouteComputation(Base):
    """A route recomputed by the routing service (replay or regression run). Kept apart from
    the historical telemetry track so the two are never confused."""

    __tablename__ = "route_computations"
    __table_args__ = (
        # Identical successful requests are served from here instead of the engine.
        Index(
            "uq_route_computations_ok_request",
            "request_hash",
            unique=True,
            postgresql_where=text("status = 'ok'"),
        ),
        CheckConstraint("status <> 'ok' OR geometry IS NOT NULL", name="ok_has_geometry"),
        gist_index("route_computations", "geometry"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    trip_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("trips.id", ondelete="CASCADE"), index=True
    )
    routing_configuration_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("routing_configurations.id")
    )
    origin: Mapped[WKBElement] = mapped_column(geography("POINT"))
    destination: Mapped[WKBElement] = mapped_column(geography("POINT"))
    request_hash: Mapped[str] = mapped_column(String(64))
    status: Mapped[RouteComputationStatus] = mapped_column(
        str_enum(RouteComputationStatus, "status")
    )
    geometry: Mapped[WKBElement | None] = mapped_column(geography("LINESTRING"))
    endpoint: Mapped[WKBElement | None] = mapped_column(geography("POINT"))
    distance_m: Mapped[float | None] = mapped_column(Float)
    duration_s: Mapped[float | None] = mapped_column(Float)
    map_data_version: Mapped[str | None] = mapped_column(String(100))
    engine_version: Mapped[str | None] = mapped_column(String(50))
    error_detail: Mapped[str | None] = mapped_column(Text)
    raw_response: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    computed_at: Mapped[datetime] = created_at_column()
