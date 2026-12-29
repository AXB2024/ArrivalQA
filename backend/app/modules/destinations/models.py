import uuid

from geoalchemy2 import WKBElement
from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Float,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    false,
    text,
    true,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.enums import ArrivalPointKind, DataSource, DestinationCategory, OsmElementType
from app.db.base import Base
from app.db.columns import TimestampMixin, geography, gist_index, str_enum, uuid_pk


class Destination(TimestampMixin, Base):
    __tablename__ = "destinations"
    __table_args__ = (
        UniqueConstraint("osm_type", "osm_id"),
        CheckConstraint("(osm_type IS NULL) = (osm_id IS NULL)", name="osm_reference_complete"),
        gist_index("destinations", "location"),
        gist_index("destinations", "footprint"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    name: Mapped[str] = mapped_column(String(200))
    category: Mapped[DestinationCategory] = mapped_column(
        str_enum(DestinationCategory, "category")
    )
    address: Mapped[str] = mapped_column(Text)
    # Canonical geocode point: what a navigation system would get from an address lookup.
    location: Mapped[WKBElement] = mapped_column(geography("POINT"))
    # Property boundary. Lets the validator tell "next to our entrance" from "on the
    # neighbour's lot" when two points are only metres apart.
    footprint: Mapped[WKBElement | None] = mapped_column(geography("MULTIPOLYGON"))
    osm_type: Mapped[OsmElementType | None] = mapped_column(str_enum(OsmElementType, "osm_type"))
    osm_id: Mapped[int | None] = mapped_column(BigInteger)
    data_source: Mapped[DataSource] = mapped_column(str_enum(DataSource, "data_source"))
    source_attribution: Mapped[str] = mapped_column(Text)

    arrival_points: Mapped[list["DestinationArrivalPoint"]] = relationship(
        back_populates="destination", cascade="all, delete-orphan", passive_deletes=True
    )


class DestinationArrivalPoint(TimestampMixin, Base):
    __tablename__ = "destination_arrival_points"
    __table_args__ = (
        UniqueConstraint("destination_id", "label"),
        # At most one active primary point per destination.
        Index(
            "uq_destination_arrival_points_one_primary",
            "destination_id",
            unique=True,
            postgresql_where=text("is_primary AND is_active"),
        ),
        CheckConstraint("NOT (is_primary AND NOT is_acceptable)", name="primary_is_acceptable"),
        CheckConstraint(
            "acceptance_radius_m IS NULL"
            " OR (acceptance_radius_m > 0 AND acceptance_radius_m <= 200)",
            name="acceptance_radius_range",
        ),
        gist_index("destination_arrival_points", "location"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    destination_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("destinations.id", ondelete="CASCADE")
    )
    label: Mapped[str] = mapped_column(String(120))
    kind: Mapped[ArrivalPointKind] = mapped_column(str_enum(ArrivalPointKind, "kind"))
    location: Mapped[WKBElement] = mapped_column(geography("POINT"))
    is_primary: Mapped[bool] = mapped_column(server_default=false())
    # False marks a known *wrong* point on the property (e.g. a loading dock), so arriving
    # there is reported as incorrect instead of "somewhere on the property".
    is_acceptable: Mapped[bool] = mapped_column(server_default=true())
    # NULL means "use the global default radius".
    acceptance_radius_m: Mapped[float | None] = mapped_column(Float)
    # Street centreline in front of the point; crossing it means the wrong side of the road.
    frontage_line: Mapped[WKBElement | None] = mapped_column(geography("LINESTRING"))
    data_source: Mapped[DataSource] = mapped_column(str_enum(DataSource, "data_source"))
    osm_node_id: Mapped[int | None] = mapped_column(BigInteger)
    is_active: Mapped[bool] = mapped_column(server_default=true())

    destination: Mapped[Destination] = relationship(back_populates="arrival_points")
