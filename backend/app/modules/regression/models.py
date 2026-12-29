import uuid
from datetime import datetime
from typing import Any

from geoalchemy2 import WKBElement
from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
    true,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.enums import ArrivalPointKind, RegressionRunStatus, ResultSide, ValidationOutcome
from app.db.base import Base
from app.db.columns import (
    TimestampMixin,
    created_at_column,
    geography,
    str_enum,
    uuid_pk,
)


class RegressionTest(TimestampMixin, Base):
    __tablename__ = "regression_tests"
    __table_args__ = (
        # "We expect the outcome to be unknown" is not a meaningful test.
        CheckConstraint("expected_outcome <> 'unknown'", name="expected_outcome_determinate"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    name: Mapped[str] = mapped_column(String(200), unique=True)
    description: Mapped[str | None] = mapped_column(Text)
    origin: Mapped[WKBElement] = mapped_column(geography("POINT"))
    destination_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("destinations.id"), index=True)
    intended_point: Mapped[WKBElement] = mapped_column(geography("POINT"))
    expected_outcome: Mapped[ValidationOutcome] = mapped_column(
        str_enum(ValidationOutcome, "expected_outcome")
    )
    default_routing_configuration_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("routing_configurations.id")
    )
    incident_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("incidents.id", ondelete="SET NULL"), index=True
    )
    # Frozen at creation so a later change to the global defaults doesn't change the test.
    thresholds: Mapped[dict[str, Any]] = mapped_column(JSONB)
    is_active: Mapped[bool] = mapped_column(server_default=true())
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))

    arrival_points: Mapped[list["RegressionTestArrivalPoint"]] = relationship(
        cascade="all, delete-orphan", passive_deletes=True
    )


class RegressionTestArrivalPoint(Base):
    """Snapshot of the acceptable arrival points when the test was created. Editing the
    destination later must not change what an old test checks against."""

    __tablename__ = "regression_test_arrival_points"
    __table_args__ = (UniqueConstraint("regression_test_id", "label"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    regression_test_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("regression_tests.id", ondelete="CASCADE")
    )
    source_arrival_point_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("destination_arrival_points.id", ondelete="SET NULL")
    )
    label: Mapped[str] = mapped_column(String(120))
    kind: Mapped[ArrivalPointKind] = mapped_column(str_enum(ArrivalPointKind, "kind"))
    location: Mapped[WKBElement] = mapped_column(geography("POINT"))
    is_primary: Mapped[bool]
    is_acceptable: Mapped[bool]
    acceptance_radius_m: Mapped[float | None] = mapped_column(Float)
    # Copied too, so a regression test can still tell the wrong side of the street.
    frontage_line: Mapped[WKBElement | None] = mapped_column(geography("LINESTRING"))


class RegressionRun(Base):
    """One baseline-vs-candidate comparison over a set of regression tests."""

    __tablename__ = "regression_runs"
    __table_args__ = (
        CheckConstraint("baseline_config_id <> candidate_config_id", name="distinct_configs"),
        CheckConstraint(
            "finished_at IS NULL OR finished_at >= started_at", name="finished_after_started"
        ),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    baseline_config_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("routing_configurations.id"))
    candidate_config_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("routing_configurations.id")
    )
    status: Mapped[RegressionRunStatus] = mapped_column(str_enum(RegressionRunStatus, "status"))
    summary: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    triggered_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class TestResult(Base):
    """Outcome of one regression test on one side (baseline or candidate) of a run.

    The new_failure / resolved_failure / unchanged classification is derived by comparing
    the two sides at read time, so it can never disagree with the stored results.
    """

    __test__ = False  # not a pytest test class, despite the name

    __tablename__ = "test_results"
    __table_args__ = (UniqueConstraint("regression_run_id", "regression_test_id", "side"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    regression_run_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("regression_runs.id", ondelete="CASCADE")
    )
    regression_test_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("regression_tests.id"), index=True
    )
    side: Mapped[ResultSide] = mapped_column(str_enum(ResultSide, "side"))
    routing_configuration_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("routing_configurations.id")
    )
    route_computation_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("route_computations.id", ondelete="SET NULL")
    )
    outcome: Mapped[ValidationOutcome] = mapped_column(str_enum(ValidationOutcome, "outcome"))
    reason_code: Mapped[str] = mapped_column(String(60))
    explanation: Mapped[str] = mapped_column(Text)
    passed: Mapped[bool]
    # Everything needed to re-run this exact check: origin, points, thresholds, config hash.
    input_snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB)
    # Every distance the verdict was based on, as in arrival_validations.metrics.
    metrics: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    executed_at: Mapped[datetime] = created_at_column()
