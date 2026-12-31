import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import CheckConstraint, ForeignKey, Index, String, Text, text, true
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.enums import FailureAttribution, FailureCategory, ValidationOutcome, ValidationSubject
from app.db.base import Base
from app.db.columns import created_at_column, str_enum, uuid_pk


class ArrivalValidation(Base):
    """A persisted, explainable verdict of the arrival validation engine.

    A subject can be validated many times (new engine version, new thresholds, changed
    destination data); exactly one result per subject is flagged `is_current`, and re-running
    with the same engine version, thresholds and measured facts is a no-op thanks to the
    partial unique indexes below.

    `is_latest_run` marks the newest result per subject, engine version and thresholds, so
    counts over one threshold set see each subject once, however often its facts changed.
    """

    __tablename__ = "arrival_validations"
    __table_args__ = (
        CheckConstraint(
            "(subject_type = 'trip' AND trip_id IS NOT NULL AND incident_id IS NULL)"
            " OR (subject_type = 'incident' AND incident_id IS NOT NULL AND trip_id IS NULL)",
            name="exactly_one_subject",
        ),
        Index(
            "uq_arrival_validations_trip_run",
            "trip_id",
            "engine_version",
            "thresholds_hash",
            "facts_hash",
            unique=True,
            postgresql_where=text("trip_id IS NOT NULL"),
        ),
        Index(
            "uq_arrival_validations_incident_run",
            "incident_id",
            "engine_version",
            "thresholds_hash",
            "facts_hash",
            unique=True,
            postgresql_where=text("incident_id IS NOT NULL"),
        ),
        Index(
            "uq_arrival_validations_latest_trip_run",
            "trip_id",
            "engine_version",
            "thresholds_hash",
            unique=True,
            postgresql_where=text("is_latest_run AND trip_id IS NOT NULL"),
        ),
        Index(
            "uq_arrival_validations_latest_incident_run",
            "incident_id",
            "engine_version",
            "thresholds_hash",
            unique=True,
            postgresql_where=text("is_latest_run AND incident_id IS NOT NULL"),
        ),
        Index(
            "uq_arrival_validations_current_trip",
            "trip_id",
            unique=True,
            postgresql_where=text("is_current AND trip_id IS NOT NULL"),
        ),
        Index(
            "uq_arrival_validations_current_incident",
            "incident_id",
            unique=True,
            postgresql_where=text("is_current AND incident_id IS NOT NULL"),
        ),
        # Dashboard counts only ever look at current results.
        Index(
            "ix_arrival_validations_current_outcome",
            "outcome",
            postgresql_where=text("is_current"),
        ),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    subject_type: Mapped[ValidationSubject] = mapped_column(
        str_enum(ValidationSubject, "subject_type")
    )
    trip_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("trips.id", ondelete="CASCADE"))
    incident_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("incidents.id", ondelete="CASCADE")
    )
    destination_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("destinations.id"))
    outcome: Mapped[ValidationOutcome] = mapped_column(str_enum(ValidationOutcome, "outcome"))
    reason_code: Mapped[str] = mapped_column(String(60))
    explanation: Mapped[str] = mapped_column(Text)
    matched_arrival_point_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("destination_arrival_points.id", ondelete="SET NULL")
    )
    inferred_category: Mapped[FailureCategory | None] = mapped_column(
        str_enum(FailureCategory, "inferred_category")
    )
    attribution: Mapped[FailureAttribution | None] = mapped_column(
        str_enum(FailureAttribution, "attribution")
    )
    # Every distance the engine computed, and the thresholds it used: the "why" behind a verdict.
    metrics: Mapped[dict[str, Any]] = mapped_column(JSONB)
    thresholds: Mapped[dict[str, Any]] = mapped_column(JSONB)
    engine_version: Mapped[str] = mapped_column(String(20))
    thresholds_hash: Mapped[str] = mapped_column(String(64))
    # ValidationFacts.digest(). NULL only on verdicts stored before migration 0004: their facts
    # are unknown, so they are never reused.
    facts_hash: Mapped[str | None] = mapped_column(String(64))
    is_current: Mapped[bool] = mapped_column(server_default=true())
    is_latest_run: Mapped[bool] = mapped_column(server_default=true())
    created_at: Mapped[datetime] = created_at_column()
