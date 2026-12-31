"""Engine version and the configurable distance thresholds it uses.

A stored verdict is identified by (subject, ENGINE_VERSION, thresholds hash, facts hash), so
changing a default here, or the decision rules in engine.py, must come with a new ENGINE_VERSION:
otherwise re-running would return the old verdicts as if nothing had changed.
"""

import hashlib
import json

from pydantic import BaseModel, ConfigDict, Field

ENGINE_VERSION = "1.0.0"


class ValidationThresholds(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    default_acceptance_radius_m: float = Field(
        30.0, gt=0, le=200, description="Radius for arrival points that don't set their own."
    )
    radius_scale: float = Field(
        1.0, ge=0.25, le=4.0, description="Multiplies every arrival point's radius."
    )
    max_arrival_accuracy_m: float = Field(
        50.0, gt=0, le=500, description="A final GPS fix less precise than this gives unknown."
    )
    ambiguity_margin_m: float = Field(
        3.0,
        ge=0,
        le=50,
        description="An acceptable and an unacceptable point this close in distance from the "
        "stop make the verdict unknown.",
    )
    side_of_road_max_offset_m: float = Field(
        35.0,
        gt=0,
        le=100,
        description="A stop across an entrance's frontage street, at most this far from the "
        "street centreline, is on the wrong side of the road.",
    )
    address_mismatch_m: float = Field(
        100.0,
        gt=0,
        le=2000,
        description="Off the property and further than this from every acceptable point: "
        "wrong address rather than wrong entrance.",
    )
    route_followed_m: float = Field(
        30.0,
        gt=0,
        le=500,
        description="A stop this close to a wrong planned endpoint is blamed on routing.",
    )
    other_property_search_m: float = Field(
        200.0,
        gt=0,
        le=1000,
        description="How far to look for other destinations' arrival points near the stop.",
    )

    def digest(self) -> str:
        canonical = json.dumps(self.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


DEFAULT_THRESHOLDS = ValidationThresholds()
