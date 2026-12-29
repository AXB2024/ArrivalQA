import hashlib
import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated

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
    FailureCategory,
    IncidentSource,
    IncidentStatus,
    ResolutionReason,
    VehicleModel,
)
from app.core.geo import Coordinate
from app.modules.validation.schemas import ValidationOut

# Same allowance for device clock skew as the database CHECK rule (D-2.32).
CLOCK_SKEW = timedelta(minutes=5)
EARLIEST_OCCURRED_AT = datetime(2000, 1, 1, tzinfo=UTC)


def _to_utc(value: datetime) -> datetime:
    return value.astimezone(UTC)


UtcDatetime = Annotated[AwareDatetime, AfterValidator(_to_utc)]
Text500 = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
Description = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)
]
Note = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


class IncidentCreate(BaseModel):
    """An owner's report of a navigation failure. The vehicle model and software version
    are copied from the vehicle (or the linked trip) at report time, not taken from here."""

    model_config = ConfigDict(extra="forbid")

    vehicle_id: uuid.UUID
    trip_id: uuid.UUID | None = Field(
        None, description="The trip this happened on, if known (must be by the same vehicle)."
    )
    destination_id: uuid.UUID | None = Field(
        None,
        description="Known destination, if any. When omitted, the linked trip's destination "
        "or the destination nearest the intended arrival (within 150 m) is used.",
    )
    intended_destination_text: Text500
    intended_arrival: Coordinate
    actual_arrival: Coordinate
    occurred_at: UtcDatetime
    description: Description
    category: FailureCategory

    @model_validator(mode="after")
    def _occurred_in_range(self) -> "IncidentCreate":
        if self.occurred_at > datetime.now(UTC) + CLOCK_SKEW:
            raise ValueError("occurred_at must not be in the future")
        if self.occurred_at < EARLIEST_OCCURRED_AT:
            raise ValueError("occurred_at is implausibly early")
        return self

    def request_hash(self) -> str:
        """SHA-256 of the canonical JSON body, to tell a retry from a different report."""
        canonical = json.dumps(self.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class IncidentUpdate(BaseModel):
    """An engineer's change. `lock_version` must be the version that was read; a status
    change can carry a note, and `resolved` needs a `resolution_reason`."""

    model_config = ConfigDict(extra="forbid")

    lock_version: int = Field(ge=1)
    status: IncidentStatus | None = None
    resolution_reason: ResolutionReason | None = None
    assigned_to: uuid.UUID | None = Field(
        None, description="An engineer's user id; send null to unassign."
    )
    note: Note | None = None


class IncidentHistoryOut(BaseModel):
    id: uuid.UUID
    from_status: IncidentStatus | None
    to_status: IncidentStatus
    changed_by: uuid.UUID | None
    note: str | None
    changed_at: datetime


class IncidentOut(BaseModel):
    id: uuid.UUID
    source: IncidentSource
    status: IncidentStatus
    category: FailureCategory
    reporter_id: uuid.UUID | None
    assigned_to: uuid.UUID | None
    trip_id: uuid.UUID | None
    vehicle_id: uuid.UUID
    destination_id: uuid.UUID | None
    intended_destination_text: str
    intended_arrival: Coordinate
    actual_arrival: Coordinate
    vehicle_model: VehicleModel
    software_version: str
    occurred_at: datetime
    description: str
    resolution_reason: ResolutionReason | None
    is_simulated: bool
    lock_version: int
    created_at: datetime
    updated_at: datetime


class IncidentDetailOut(IncidentOut):
    history: list[IncidentHistoryOut]
    validation: ValidationOut | None = Field(
        description="The engine's current verdict on this report (owner reports only)."
    )
    trip_validation: ValidationOut | None = Field(
        description="The current verdict on the linked trip, if any."
    )
