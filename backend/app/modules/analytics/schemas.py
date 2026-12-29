from datetime import datetime

from pydantic import BaseModel, Field

from app.core.enums import IncidentStatus

FAILURE_RATE_DEFINITION = (
    "Confirmed failures divided by completed trips with a definite verdict (successful, "
    "acceptable alternate or incorrect arrival). Unknown verdicts, trips not validated yet "
    "and trips that were not completed are left out of the denominator."
)


class ArrivalCounts(BaseModel):
    """Completed trips by verdict. The five verdict counts always add up to
    `completed_trips`."""

    completed_trips: int
    successful: int = Field(description="Arrived at the primary point.")
    acceptable_alternate: int = Field(description="Arrived at another acceptable point.")
    failed: int = Field(description="Confirmed navigation failures (incorrect arrivals).")
    unknown: int = Field(description="Not enough data to judge.")
    not_validated: int = Field(
        description="No verdict yet from the current engine version (see `make validate`)."
    )
    confirmed_arrivals: int = Field(description="successful + acceptable_alternate")
    judged_trips: int = Field(
        description="The failure rate's denominator: successful + acceptable_alternate + failed"
    )
    failure_rate: float | None = Field(
        description="failed / judged_trips, 0 to 1; null when no trip was judged."
    )


class VersionArrivals(ArrivalCounts):
    software_version: str


class IncidentCounts(BaseModel):
    total: int
    open: int = Field(description="Every status except resolved.")
    resolved: int
    by_status: dict[IncidentStatus, int]


class OverviewOut(BaseModel):
    period_from: datetime | None
    period_to: datetime | None
    is_simulated: bool | None
    engine_version: str
    thresholds_hash: str
    failure_rate_definition: str
    arrivals: ArrivalCounts
    incidents: IncidentCounts
    by_software_version: list[VersionArrivals] = Field(description="Oldest version first.")
