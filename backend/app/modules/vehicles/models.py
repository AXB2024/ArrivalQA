import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.enums import VehicleModel
from app.db.base import Base
from app.db.columns import TimestampMixin, created_at_column, str_enum, uuid_pk


class SoftwareVersion(Base):
    """Normalised vehicle software versions; `released_at` orders them for trend charts."""

    __tablename__ = "software_versions"

    id: Mapped[uuid.UUID] = uuid_pk()
    version: Mapped[str] = mapped_column(String(32), unique=True)
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    is_simulated: Mapped[bool]
    created_at: Mapped[datetime] = created_at_column()


class Vehicle(TimestampMixin, Base):
    __tablename__ = "vehicles"

    id: Mapped[uuid.UUID] = uuid_pk()
    # HMAC of the source identifier; the raw VIN is never stored.
    anonymized_vehicle_id: Mapped[str] = mapped_column(String(32), unique=True)
    # NULL for the simulated fleet, which has no owning user account.
    owner_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    model: Mapped[VehicleModel] = mapped_column(str_enum(VehicleModel, "model"))
    software_version_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("software_versions.id"))
    is_simulated: Mapped[bool]
