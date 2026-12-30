import hashlib
import json
import uuid
from datetime import datetime
from typing import Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.core.enums import (
    FailureCategory,
    PreferredSide,
    RouteComputationStatus,
    RoutingEngine,
    ValidationOutcome,
)
from app.core.geo import Coordinate
from app.core.geojson import LineStringGeometry

_COSTING_PATTERN = r"^[a-z_]{2,30}$"


class RoutingConfigurationCreate(BaseModel):
    """A new, immutable routing configuration. Changing one means creating a new version."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9][A-Za-z0-9 ._-]*$")
    version: str = Field(min_length=1, max_length=50, pattern=r"^[A-Za-z0-9][A-Za-z0-9._+-]*$")
    engine: RoutingEngine
    costing: str = Field("auto", pattern=_COSTING_PATTERN)
    costing_options: dict[str, Any] = Field(
        default_factory=dict, description="Valhalla costing options for `costing`."
    )
    preferred_side: PreferredSide | None = Field(
        None, description="Side of the street to reach the destination on (Valhalla only)."
    )
    fixture_ref: str | None = Field(
        None, description="Fixture file name in the routing fixtures folder (fixture only)."
    )
    map_data_version: str | None = Field(None, max_length=100)
    engine_version: str | None = Field(None, max_length=50)

    @model_validator(mode="after")
    def _engine_fields(self) -> Self:
        if self.engine == RoutingEngine.FIXTURE:
            if self.fixture_ref is None:
                raise ValueError("fixture_ref is required for the fixture engine")
            if self.costing_options or self.preferred_side is not None:
                raise ValueError("costing_options and preferred_side apply to Valhalla only")
        elif self.fixture_ref is not None:
            raise ValueError("fixture_ref applies to the fixture engine only")
        if len(json.dumps(self.costing_options)) > 4000:
            raise ValueError("costing_options is too large")
        return self

    def config_hash(self) -> str:
        """Identity of how this configuration routes: name, version and the descriptive
        map/engine labels are left out, so two configurations that route the same way
        can't both exist."""
        canonical = json.dumps(
            {
                "engine": self.engine.value,
                "costing": self.costing,
                "costing_options": self.costing_options,
                "preferred_side": self.preferred_side,
                "fixture_ref": self.fixture_ref,
            },
            sort_keys=True,
            separators=(",", ":"),
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class RoutingConfigurationOut(BaseModel):
    id: uuid.UUID
    name: str
    version: str
    engine: RoutingEngine
    costing: str
    costing_options: dict[str, Any]
    preferred_side: PreferredSide | None
    fixture_ref: str | None
    fixture_description: str | None = Field(
        description="The fixture file's own description (fixture configurations only)."
    )
    map_data_version: str | None
    engine_version: str | None
    config_hash: str
    created_by: uuid.UUID | None
    created_at: datetime


class ConfigurationRef(BaseModel):
    id: uuid.UUID
    name: str
    version: str
    engine: RoutingEngine


class StopAssessment(BaseModel):
    """The validation engine's verdict on where a car following the route would stop."""

    outcome: ValidationOutcome
    reason_code: str
    explanation: str
    inferred_category: FailureCategory | None


class RouteComputationOut(BaseModel):
    id: uuid.UUID
    source: Literal["recomputed_route"] = Field(
        "recomputed_route",
        description="A route computed now by a routing configuration, not the trip's "
        "recorded GPS track (see /trips/{id}/track for that).",
    )
    trip_id: uuid.UUID | None
    routing_configuration: ConfigurationRef
    status: RouteComputationStatus
    origin: Coordinate
    destination: Coordinate
    endpoint: Coordinate | None = Field(description="Last point of the route geometry.")
    modelled_stop: Coordinate | None = Field(
        description="Where a car following the route would stop: for Valhalla the endpoint "
        "moved to the right-hand curb (on a one-way street, the curb on the destination's "
        "side), for fixtures the endpoint itself."
    )
    route: LineStringGeometry | None
    distance_m: float | None
    duration_s: float | None
    engine_version: str | None
    map_data_version: str | None
    error_detail: str | None
    computed_at: datetime


class ReplayRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    routing_configuration_id: uuid.UUID


class ReplayOut(BaseModel):
    computation: RouteComputationOut
    created: bool = Field(
        description="False when the same route had already been computed and is returned."
    )
    assessment: StopAssessment | None = Field(
        description="Verdict on the modelled stop against the trip's destination; null "
        "when there is no route."
    )
