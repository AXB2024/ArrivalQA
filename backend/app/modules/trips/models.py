import uuid
from datetime import datetime

from geoalchemy2 import WKBElement
from sqlalchemy import CheckConstraint, DateTime, Float, ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.enums import SimulationLabel, TripStatus
from app.db.base import Base
from app.db.columns import created_at_column, geography, gist_index, str_enum, uuid_pk


class Trip(Base):
    __tablename__ = "trips"
    __table_args__ = (
        CheckConstraint("ended_at IS NULL OR ended_at >= started_at", name="ended_after_started"),
        CheckConstraint(
            "arrival_accuracy_m IS NULL OR arrival_accuracy_m >= 0", name="accuracy_non_negative"
        ),
        CheckConstraint(
            "simulation_label IS NULL OR is_simulated", name="label_only_on_simulated"
        ),
        Index("ix_trips_vehicle_id_started_at", "vehicle_id", "started_at"),
        Index("ix_trips_status_ended_at", "status", "ended_at"),
        gist_index("trips", "origin"),
        gist_index("trips", "planned_endpoint"),
        gist_index("trips", "actual_arrival"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    # Idempotency key supplied by the vehicle / simulator.
    external_trip_id: Mapped[str] = mapped_column(String(100), unique=True)
    # sha256 of the canonical ingest payload: same id + different payload is a conflict.
    payload_hash: Mapped[str] = mapped_column(String(64))
    vehicle_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("vehicles.id"))
    # Version at trip time; the vehicle's current version may have moved on since.
    software_version_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("software_versions.id"), index=True
    )
    routing_configuration_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("routing_configurations.id")
    )
    origin: Mapped[WKBElement] = mapped_column(geography("POINT"))
    requested_destination_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("destinations.id"), index=True
    )
    requested_destination_text: Mapped[str] = mapped_column(Text)
    requested_point: Mapped[WKBElement] = mapped_column(geography("POINT"))
    planned_endpoint: Mapped[WKBElement | None] = mapped_column(geography("POINT"))
    actual_arrival: Mapped[WKBElement | None] = mapped_column(geography("POINT"))
    arrival_accuracy_m: Mapped[float | None] = mapped_column(Float)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[TripStatus] = mapped_column(str_enum(TripStatus, "status"))
    is_simulated: Mapped[bool]
    simulation_label: Mapped[SimulationLabel | None] = mapped_column(
        str_enum(SimulationLabel, "simulation_label")
    )
    created_at: Mapped[datetime] = created_at_column()
