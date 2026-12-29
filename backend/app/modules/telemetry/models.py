import uuid
from datetime import datetime

from geoalchemy2 import WKBElement
from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Identity,
    Integer,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.enums import TelemetryEventType
from app.db.base import Base
from app.db.columns import created_at_column, geography, str_enum


class TelemetryEvent(Base):
    __tablename__ = "telemetry_events"
    __table_args__ = (
        # Re-sent events are dropped by ON CONFLICT DO NOTHING against this constraint. Its
        # index also serves "events for trip X in order" queries.
        UniqueConstraint("trip_id", "sequence_no"),
        CheckConstraint("sequence_no >= 0", name="sequence_non_negative"),
        CheckConstraint(
            "heading_deg IS NULL OR (heading_deg >= 0 AND heading_deg <= 360)",
            name="heading_range",
        ),
        CheckConstraint("speed_mps IS NULL OR speed_mps >= 0", name="speed_non_negative"),
        CheckConstraint("accuracy_m IS NULL OR accuracy_m >= 0", name="accuracy_non_negative"),
    )

    # bigint identity: high-volume table, no need for globally unique ids.
    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    trip_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("trips.id", ondelete="CASCADE"))
    sequence_no: Mapped[int] = mapped_column(Integer)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    event_type: Mapped[TelemetryEventType] = mapped_column(
        str_enum(TelemetryEventType, "event_type")
    )
    # No spatial index: events are only ever read per trip, never searched by location.
    location: Mapped[WKBElement] = mapped_column(geography("POINT"))
    speed_mps: Mapped[float | None] = mapped_column(Float)
    heading_deg: Mapped[float | None] = mapped_column(Float)
    accuracy_m: Mapped[float | None] = mapped_column(Float)
    received_at: Mapped[datetime] = created_at_column()
