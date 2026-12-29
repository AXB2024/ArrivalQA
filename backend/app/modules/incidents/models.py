import uuid
from datetime import datetime

from geoalchemy2 import WKBElement
from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.enums import (
    FailureCategory,
    IncidentSource,
    IncidentStatus,
    ResolutionReason,
    VehicleModel,
)
from app.db.base import Base
from app.db.columns import (
    TimestampMixin,
    created_at_column,
    geography,
    gist_index,
    str_enum,
    uuid_pk,
)


class Incident(TimestampMixin, Base):
    __tablename__ = "incidents"
    __table_args__ = (
        CheckConstraint(
            "source = 'auto_detected' OR reporter_id IS NOT NULL", name="owner_report_has_reporter"
        ),
        CheckConstraint(
            "(status = 'resolved') = (resolution_reason IS NOT NULL)",
            name="resolution_reason_iff_resolved",
        ),
        CheckConstraint(
            "(client_request_id IS NULL) = (request_hash IS NULL)", name="idempotency_pair"
        ),
        CheckConstraint("char_length(description) <= 4000", name="description_length"),
        # Small allowance for clock skew between the reporting device and the server.
        CheckConstraint(
            "occurred_at <= created_at + interval '5 minutes'", name="occurred_not_in_future"
        ),
        # Owner retries with the same Idempotency-Key land on the existing incident.
        Index(
            "uq_incidents_reporter_client_request",
            "reporter_id",
            "client_request_id",
            unique=True,
            postgresql_where=text("client_request_id IS NOT NULL"),
        ),
        # Re-processing a trip never creates a second auto-detected incident.
        Index(
            "uq_incidents_auto_detected_trip",
            "trip_id",
            unique=True,
            postgresql_where=text("source = 'auto_detected'"),
        ),
        Index("ix_incidents_status", "status"),
        Index("ix_incidents_category", "category"),
        Index("ix_incidents_occurred_at", "occurred_at"),
        gist_index("incidents", "intended_arrival"),
        gist_index("incidents", "actual_arrival"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    source: Mapped[IncidentSource] = mapped_column(str_enum(IncidentSource, "source"))
    reporter_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), index=True)
    client_request_id: Mapped[str | None] = mapped_column(String(100))
    request_hash: Mapped[str | None] = mapped_column(String(64))
    trip_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("trips.id"))
    vehicle_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("vehicles.id"), index=True)
    destination_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("destinations.id"), index=True
    )
    intended_destination_text: Mapped[str] = mapped_column(Text)
    intended_arrival: Mapped[WKBElement] = mapped_column(geography("POINT"))
    actual_arrival: Mapped[WKBElement] = mapped_column(geography("POINT"))
    # Snapshot at report time, so later vehicle changes don't rewrite history.
    vehicle_model: Mapped[VehicleModel] = mapped_column(str_enum(VehicleModel, "vehicle_model"))
    software_version_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("software_versions.id"), index=True
    )
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    description: Mapped[str] = mapped_column(Text)
    category: Mapped[FailureCategory] = mapped_column(str_enum(FailureCategory, "category"))
    status: Mapped[IncidentStatus] = mapped_column(
        str_enum(IncidentStatus, "status"), server_default=IncidentStatus.REPORTED.value
    )
    resolution_reason: Mapped[ResolutionReason | None] = mapped_column(
        str_enum(ResolutionReason, "resolution_reason")
    )
    assigned_to: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    # Optimistic locking: the ORM adds "AND lock_version = :expected" to every UPDATE and
    # raises StaleDataError if another writer got there first.
    lock_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    is_simulated: Mapped[bool]

    history: Mapped[list["IncidentHistory"]] = relationship(
        back_populates="incident",
        order_by="IncidentHistory.changed_at",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    __mapper_args__ = {"version_id_col": lock_version}


class IncidentHistory(Base):
    """Append-only audit trail of status changes."""

    __tablename__ = "incident_history"
    __table_args__ = (
        Index("ix_incident_history_incident_id_changed_at", "incident_id", "changed_at"),
        CheckConstraint(
            "from_status IS NULL OR from_status <> to_status", name="status_actually_changes"
        ),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    incident_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("incidents.id", ondelete="CASCADE"))
    # NULL on the creation entry.
    from_status: Mapped[IncidentStatus | None] = mapped_column(
        str_enum(IncidentStatus, "from_status")
    )
    to_status: Mapped[IncidentStatus] = mapped_column(str_enum(IncidentStatus, "to_status"))
    # NULL when the system made the change (auto-detection).
    changed_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    note: Mapped[str | None] = mapped_column(Text)
    changed_at: Mapped[datetime] = created_at_column()

    incident: Mapped[Incident] = relationship(back_populates="history")
