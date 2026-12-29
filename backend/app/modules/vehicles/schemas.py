import uuid
from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.core.enums import VehicleModel

# Raw identifier as sent by the client (a VIN for real cars, "SIM-…" for the simulator).
VehicleIdentifier = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=3, max_length=64)
]
# Calendar-style versions such as "2026.44.2"; letters, digits, dots, dashes and plus signs.
SoftwareVersionString = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=32, pattern=r"^[0-9A-Za-z.+\-]+$"
    ),
]


class VehicleCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    vehicle_identifier: VehicleIdentifier = Field(
        description="Raw vehicle identifier such as a VIN. Only an HMAC of it is stored."
    )
    model: VehicleModel
    software_version: SoftwareVersionString


class VehicleUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model: VehicleModel | None = None
    software_version: SoftwareVersionString | None = None


class VehicleOut(BaseModel):
    id: uuid.UUID
    anonymized_vehicle_id: str
    owner_id: uuid.UUID | None
    model: VehicleModel
    software_version: str
    is_simulated: bool
    created_at: datetime
    updated_at: datetime
