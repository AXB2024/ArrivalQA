import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from app.core.enums import (
    FailureAttribution,
    FailureCategory,
    SimulationLabel,
    ValidationOutcome,
    ValidationSubject,
)
from app.modules.validation.thresholds import ValidationThresholds


class ValidationOut(BaseModel):
    id: uuid.UUID
    subject_type: ValidationSubject
    trip_id: uuid.UUID | None
    incident_id: uuid.UUID | None
    destination_id: uuid.UUID | None
    outcome: ValidationOutcome
    reason_code: str
    explanation: str
    matched_arrival_point_id: uuid.UUID | None
    inferred_category: FailureCategory | None
    attribution: FailureAttribution | None
    metrics: dict[str, Any] = Field(
        description="Every distance the engine measured, per arrival point and between the "
        "requested point, the planned endpoint and the actual arrival."
    )
    thresholds: dict[str, Any]
    engine_version: str
    thresholds_hash: str
    is_current: bool
    created_at: datetime


class ValidationListItem(ValidationOut):
    external_trip_id: str | None
    simulation_label: SimulationLabel | None
    is_simulated: bool


class TripValidationRun(BaseModel):
    validation: ValidationOut
    created: bool = Field(
        description="False when this trip had already been validated with the same engine "
        "version, thresholds and destination data; the stored verdict is returned and made current."
    )
    incident_id: uuid.UUID | None = Field(
        description="The auto-detected incident for this trip, when the default-threshold "
        "verdict is incorrect."
    )


class ThresholdsOut(BaseModel):
    engine_version: str
    thresholds: ValidationThresholds
    thresholds_hash: str


class AgreementCell(BaseModel):
    simulation_label: SimulationLabel
    expected_outcome: ValidationOutcome
    outcome: ValidationOutcome
    count: int
    agrees: bool


class SimulationAgreementOut(BaseModel):
    """How the engine's verdicts compare with the simulator's intended ground truth."""

    engine_version: str
    thresholds_hash: str
    total: int
    agreeing: int
    agreement_rate: float | None
    cells: list[AgreementCell]
