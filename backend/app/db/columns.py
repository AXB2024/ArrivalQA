"""Column helpers so every model declares ids, timestamps, enums and geography the same way."""

import uuid
from datetime import datetime
from enum import StrEnum

from geoalchemy2 import Geography
from sqlalchemy import DateTime, Enum, Index, func, text
from sqlalchemy.orm import Mapped, MappedColumn, mapped_column

WGS84_SRID = 4326


def uuid_pk() -> MappedColumn[uuid.UUID]:
    # Python-side default gives objects an id before flush; the server default covers raw SQL.
    return mapped_column(
        primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )


def created_at_column() -> MappedColumn[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class TimestampMixin:
    created_at: Mapped[datetime] = created_at_column()
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


def str_enum(enum_class: type[StrEnum], name: str) -> Enum:
    """Text column + CHECK constraint (named ck_<table>_<name>) storing the enum's values."""
    return Enum(
        enum_class,
        name=name,
        native_enum=False,
        create_constraint=True,
        length=40,
        validate_strings=True,
        values_callable=lambda members: [member.value for member in members],
    )


def geography(geometry_type: str) -> Geography:
    """WGS84 geography: ST_Distance / ST_DWithin return metres on the spheroid.

    GeoAlchemy's implicit spatial index is disabled; GIST indexes are declared explicitly
    with `gist_index` so they are visible in models and migrations alike.
    """
    return Geography(geometry_type=geometry_type, srid=WGS84_SRID, spatial_index=False)


def gist_index(table_name: str, column_name: str) -> Index:
    return Index(f"gix_{table_name}_{column_name}", column_name, postgresql_using="gist")
