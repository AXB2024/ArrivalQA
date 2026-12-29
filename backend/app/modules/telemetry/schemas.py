"""Telemetry ingest contract: one request carries one whole trip and all of its events."""

import hashlib
import json
import uuid
from datetime import UTC, datetime
from typing import Annotated, Self

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

from app.core.enums import (
    SimulationLabel,
    TelemetryEventType,
    TripStatus,
    ValidationOutcome,
    VehicleModel,
)
from app.core.geo import Coordinate
from app.modules.vehicles.schemas import SoftwareVersionString, VehicleIdentifier

# Enough for a 3-hour trip at one fix per second; anything larger is not one trip.
MAX_EVENTS_PER_TRIP = 20_000


def _to_utc(value: datetime) -> datetime:
    return value.astimezone(UTC)


# Timezone required, then stored in UTC, so "…+02:00" and the same instant in "…Z" hash alike.
UtcDatetime = Annotated[AwareDatetime, AfterValidator(_to_utc)]


class IngestVehicle(BaseModel):
    model_config = ConfigDict(extra="forbid")

    vehicle_identifier: VehicleIdentifier = Field(
        description="Raw vehicle identifier; the server stores only its HMAC."
    )
    model: VehicleModel


class TelemetryEventIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sequence_no: int = Field(ge=0, le=2_147_483_647)
    recorded_at: UtcDatetime
    event_type: TelemetryEventType
    location: Coordinate
    speed_mps: float | None = Field(default=None, ge=0, le=100)
    heading_deg: float | None = Field(default=None, ge=0, le=360)
    accuracy_m: float | None = Field(default=None, ge=0, le=10_000)


class TripIngest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    external_trip_id: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True, min_length=1, max_length=100, pattern=r"^[0-9A-Za-z._:\-]+$"
        ),
    ] = Field(description="Client-chosen unique id. Re-sending the same trip is safe.")
    vehicle: IngestVehicle
    software_version: SoftwareVersionString
    is_simulated: bool
    simulation_label: SimulationLabel | None = Field(
        default=None, description="Intended ground truth; only allowed on simulated trips."
    )
    origin: Coordinate
    requested_destination_id: uuid.UUID | None = None
    requested_destination_text: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)
    ]
    requested_point: Coordinate
    planned_endpoint: Coordinate | None = None
    actual_arrival: Coordinate | None = None
    arrival_accuracy_m: float | None = Field(default=None, ge=0, le=10_000)
    started_at: UtcDatetime
    ended_at: UtcDatetime | None = None
    status: TripStatus
    events: list[TelemetryEventIn] = Field(max_length=MAX_EVENTS_PER_TRIP)

    @model_validator(mode="after")
    def _check_consistency(self) -> Self:
        if self.simulation_label is not None and not self.is_simulated:
            raise ValueError("simulation_label is only allowed when is_simulated is true")
        if self.ended_at is not None and self.ended_at < self.started_at:
            raise ValueError("ended_at must not be before started_at")
        if self.status != TripStatus.IN_PROGRESS and self.ended_at is None:
            raise ValueError("ended_at is required unless the trip is in_progress")
        if self.status == TripStatus.IN_PROGRESS and self.ended_at is not None:
            raise ValueError("an in_progress trip cannot have ended_at")
        sequence_numbers = [event.sequence_no for event in self.events]
        if len(sequence_numbers) != len(set(sequence_numbers)):
            raise ValueError("event sequence_no values must be unique within a trip")
        return self

    def payload_hash(self) -> str:
        """sha256 of the canonical JSON form: sorted keys, UTC times, no whitespace.

        Events are hashed in sequence order, so the same events sent in a different order
        still count as the same trip.
        """
        data = self.model_dump(mode="json")
        data["events"].sort(key=lambda event: event["sequence_no"])
        canonical = json.dumps(data, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class TripIngestResult(BaseModel):
    trip_id: uuid.UUID
    external_trip_id: str
    created: bool = Field(description="False when this exact trip had already been ingested.")
    events_received: int
    events_inserted: int
    validation_outcome: ValidationOutcome | None = Field(
        description="The trip's current arrival verdict (validated at ingest)."
    )
    validation_reason: str | None
    incident_id: uuid.UUID | None = Field(
        description="The auto-detected incident, when the arrival was incorrect."
    )
