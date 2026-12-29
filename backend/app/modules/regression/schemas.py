import uuid
from datetime import datetime
from typing import Any, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.core.enums import (
    ArrivalPointKind,
    RegressionChange,
    RegressionRunStatus,
    ValidationOutcome,
)
from app.core.geo import Coordinate
from app.core.geojson import LineStringGeometry
from app.modules.routing.schemas import ConfigurationRef
from app.modules.validation.thresholds import DEFAULT_THRESHOLDS, ValidationThresholds


class RegressionTestCreate(BaseModel):
    """A navigation test case. From an incident, the destination and origin default to
    the incident's destination and its trip's origin."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(None, max_length=2000)
    incident_id: uuid.UUID | None = None
    origin: Coordinate | None = None
    destination_id: uuid.UUID | None = None
    expected_outcome: ValidationOutcome = Field(
        ValidationOutcome.SUCCESS,
        description="The verdict a correct route should get (never `unknown`).",
    )
    default_routing_configuration_id: uuid.UUID | None = None
    thresholds: ValidationThresholds = Field(
        default_factory=lambda: DEFAULT_THRESHOLDS,
        description="Validation thresholds, frozen into the test (defaults if omitted).",
    )

    @field_validator("expected_outcome")
    @classmethod
    def _determinate(cls, value: ValidationOutcome) -> ValidationOutcome:
        if value == ValidationOutcome.UNKNOWN:
            raise ValueError("expected_outcome can't be unknown")
        return value

    @model_validator(mode="after")
    def _source(self) -> Self:
        if self.incident_id is None and (self.origin is None or self.destination_id is None):
            raise ValueError("origin and destination_id are required without an incident_id")
        return self


class RegressionTestUpdate(BaseModel):
    """Tests are frozen for reproducibility; they can only be retired or brought back."""

    model_config = ConfigDict(extra="forbid")

    is_active: bool


class TestArrivalPointOut(BaseModel):
    __test__ = False  # not a pytest test class

    id: uuid.UUID
    source_arrival_point_id: uuid.UUID | None
    label: str
    kind: ArrivalPointKind
    location: Coordinate
    is_primary: bool
    is_acceptable: bool
    acceptance_radius_m: float | None
    frontage_line: LineStringGeometry | None


class RegressionTestOut(BaseModel):
    id: uuid.UUID
    name: str
    description: str | None
    origin: Coordinate
    destination_id: uuid.UUID
    destination_name: str
    intended_point: Coordinate
    expected_outcome: ValidationOutcome
    default_routing_configuration_id: uuid.UUID | None
    incident_id: uuid.UUID | None
    is_active: bool
    created_by: uuid.UUID
    created_at: datetime
    updated_at: datetime


class RegressionTestDetailOut(RegressionTestOut):
    thresholds: dict[str, Any]
    arrival_points: list[TestArrivalPointOut] = Field(
        description="The destination's active arrival points, copied when the test was made."
    )


class RegressionRunCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    baseline_configuration_id: uuid.UUID
    candidate_configuration_id: uuid.UUID
    test_ids: list[uuid.UUID] | None = Field(
        None,
        min_length=1,
        max_length=500,
        description="Tests to run (default: every active test).",
    )

    @model_validator(mode="after")
    def _distinct(self) -> Self:
        if self.baseline_configuration_id == self.candidate_configuration_id:
            raise ValueError("baseline and candidate must be different configurations")
        if self.test_ids is not None and len(set(self.test_ids)) != len(self.test_ids):
            raise ValueError("test_ids contains duplicates")
        return self


class RunSummary(BaseModel):
    tests: int
    baseline_passed: int
    candidate_passed: int
    new_failures: int
    resolved_failures: int
    unchanged_passing: int
    unchanged_failing: int


class RegressionRunOut(BaseModel):
    id: uuid.UUID
    baseline: ConfigurationRef
    candidate: ConfigurationRef
    status: RegressionRunStatus
    summary: RunSummary | None
    error: str | None = Field(description="Why the run failed, when it did.")
    triggered_by: uuid.UUID
    started_at: datetime
    finished_at: datetime | None


class SideResult(BaseModel):
    routing_configuration_id: uuid.UUID
    route_computation_id: uuid.UUID | None
    outcome: ValidationOutcome
    reason_code: str
    explanation: str
    passed: bool
    modelled_stop: Coordinate | None


class ComparisonOut(BaseModel):
    regression_test_id: uuid.UUID
    test_name: str
    destination_name: str
    expected_outcome: ValidationOutcome
    change: RegressionChange
    baseline: SideResult
    candidate: SideResult
