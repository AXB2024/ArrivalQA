import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.enums import FailureCategory, IncidentSource, IncidentStatus
from app.core.geo import Coordinate
from app.core.geojson import PolygonGeometry

# Open incidents: resolved ones drop out of hotspots once fixed.
DEFAULT_STATUSES: tuple[IncidentStatus, ...] = (
    IncidentStatus.REPORTED,
    IncidentStatus.UNDER_INVESTIGATION,
    IncidentStatus.CONFIRMED,
    IncidentStatus.PENDING_VALIDATION,
)
DEFAULT_EPS_M = 25.0
DEFAULT_MIN_POINTS = 3


class ClusteringParams(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    eps_m: float = Field(
        DEFAULT_EPS_M,
        ge=5,
        le=500,
        description="Clustering distance: incidents within this many metres of each other "
        "(directly or through a chain of neighbours) join one cluster.",
    )
    min_points: int = Field(
        DEFAULT_MIN_POINTS, ge=2, le=100, description="Fewest incidents that form a cluster."
    )
    included_statuses: list[IncidentStatus] = Field(
        default_factory=lambda: list(DEFAULT_STATUSES),
        min_length=1,
        # Defaults are normalised too, so the default run and an explicit request for the
        # same statuses in another order match the same stored run.
        validate_default=True,
        description="Incident statuses to cluster (default: every open status).",
    )

    @field_validator("included_statuses")
    @classmethod
    def _sorted_unique(cls, value: list[IncidentStatus]) -> list[IncidentStatus]:
        # One canonical order, so the same set always matches the same stored run.
        return sorted(set(value))


DEFAULT_PARAMS = ClusteringParams()


class ClusterOut(BaseModel):
    id: uuid.UUID
    clustering_run_id: uuid.UUID
    destination_id: uuid.UUID | None
    destination_name: str | None
    category: FailureCategory
    centroid: Coordinate
    hull: PolygonGeometry | None = Field(
        description="Convex hull of the member arrivals; null when they are fewer than three "
        "or in a line."
    )
    radius_m: float = Field(description="Distance from the centroid to the furthest member.")
    incident_count: int
    simulated_incident_count: int
    affected_vehicle_count: int
    affected_software_versions: list[str]
    first_occurred_at: datetime
    last_occurred_at: datetime


class ClusterMemberOut(BaseModel):
    incident_id: uuid.UUID
    source: IncidentSource
    status: IncidentStatus
    vehicle_id: uuid.UUID
    software_version: str
    trip_id: uuid.UUID | None
    occurred_at: datetime
    actual_arrival: Coordinate
    is_simulated: bool


class ClusterDetailOut(ClusterOut):
    members: list[ClusterMemberOut]


class ClusteringRunOut(BaseModel):
    id: uuid.UUID
    eps_m: float
    min_points: int
    included_statuses: list[IncidentStatus]
    input_hash: str
    created_by: uuid.UUID | None
    created_at: datetime
    cluster_count: int
    clustered_incident_count: int


class ClusteringRunDetailOut(ClusteringRunOut):
    clusters: list[ClusterOut]


class ClusteringRunResult(BaseModel):
    run: ClusteringRunDetailOut
    created: bool = Field(
        description="False when a run with the same parameters over the same incidents "
        "already existed; that run is returned."
    )
    incidents_considered: int
