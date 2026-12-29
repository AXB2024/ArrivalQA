import uuid
from datetime import datetime

from geoalchemy2 import WKBElement
from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.enums import FailureCategory
from app.db.base import Base
from app.db.columns import created_at_column, geography, gist_index, str_enum, uuid_pk


class ClusteringRun(Base):
    """One execution of the clustering job. Clusters are snapshots tied to the run that
    produced them, so changing eps or new incidents never silently rewrites old results."""

    __tablename__ = "clustering_runs"
    __table_args__ = (
        # Same parameters over the same incident set => reuse the existing run.
        UniqueConstraint("eps_m", "min_points", "included_statuses", "input_hash"),
        CheckConstraint("eps_m >= 5 AND eps_m <= 500", name="eps_range"),
        CheckConstraint("min_points >= 2", name="min_points_at_least_two"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    eps_m: Mapped[float] = mapped_column(Float)
    min_points: Mapped[int] = mapped_column(Integer)
    included_statuses: Mapped[list[str]] = mapped_column(ARRAY(String(40)))
    input_hash: Mapped[str] = mapped_column(String(64))
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = created_at_column()

    clusters: Mapped[list["IncidentCluster"]] = relationship(
        back_populates="run", cascade="all, delete-orphan", passive_deletes=True
    )


class IncidentCluster(Base):
    __tablename__ = "incident_clusters"
    __table_args__ = (
        CheckConstraint("first_occurred_at <= last_occurred_at", name="occurrence_order"),
        CheckConstraint("incident_count >= 2", name="incident_count_at_least_two"),
        CheckConstraint(
            "affected_vehicle_count >= 1 AND affected_vehicle_count <= incident_count",
            name="vehicle_count_range",
        ),
        gist_index("incident_clusters", "centroid"),
        gist_index("incident_clusters", "hull"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    clustering_run_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("clustering_runs.id", ondelete="CASCADE"), index=True
    )
    # Clusters are partitioned by destination and category, so two failure modes at one
    # hospital show up as two clusters rather than one blurred one.
    destination_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("destinations.id"))
    category: Mapped[FailureCategory] = mapped_column(str_enum(FailureCategory, "category"))
    centroid: Mapped[WKBElement] = mapped_column(geography("POINT"))
    hull: Mapped[WKBElement | None] = mapped_column(geography("POLYGON"))
    radius_m: Mapped[float] = mapped_column(Float)
    incident_count: Mapped[int] = mapped_column(Integer)
    affected_vehicle_count: Mapped[int] = mapped_column(Integer)
    affected_software_versions: Mapped[list[str]] = mapped_column(ARRAY(String(32)))
    first_occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    run: Mapped[ClusteringRun] = relationship(back_populates="clusters")
    members: Mapped[list["IncidentClusterMember"]] = relationship(
        cascade="all, delete-orphan", passive_deletes=True
    )


class IncidentClusterMember(Base):
    __tablename__ = "incident_cluster_members"

    cluster_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("incident_clusters.id", ondelete="CASCADE"), primary_key=True
    )
    incident_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("incidents.id", ondelete="CASCADE"), primary_key=True, index=True
    )
