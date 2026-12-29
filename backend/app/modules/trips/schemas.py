import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel

from app.core.enums import SimulationLabel, TelemetryEventType, TripStatus
from app.core.geo import Coordinate
from app.core.geojson import LineStringGeometry, PointGeometry


class TripOut(BaseModel):
    id: uuid.UUID
    external_trip_id: str
    vehicle_id: uuid.UUID
    anonymized_vehicle_id: str
    software_version: str
    origin: Coordinate
    requested_destination_id: uuid.UUID | None
    requested_destination_text: str
    requested_point: Coordinate
    planned_endpoint: Coordinate | None
    actual_arrival: Coordinate | None
    arrival_accuracy_m: float | None
    started_at: datetime
    ended_at: datetime | None
    status: TripStatus
    is_simulated: bool
    simulation_label: SimulationLabel | None
    created_at: datetime


class TripDetailOut(TripOut):
    event_count: int


# GeoJSON features for the trip track, so a map library can draw it directly.
class TrackPathProperties(BaseModel):
    kind: Literal["path"] = "path"
    event_count: int


class TrackEventProperties(BaseModel):
    kind: Literal["event"] = "event"
    sequence_no: int
    recorded_at: datetime
    event_type: TelemetryEventType
    speed_mps: float | None
    heading_deg: float | None
    accuracy_m: float | None


class TrackPathFeature(BaseModel):
    type: Literal["Feature"] = "Feature"
    geometry: LineStringGeometry
    properties: TrackPathProperties


class TrackEventFeature(BaseModel):
    type: Literal["Feature"] = "Feature"
    geometry: PointGeometry
    properties: TrackEventProperties


class TripTrackOut(BaseModel):
    """GeoJSON FeatureCollection: one LineString of the whole track (when it has at least
    two points), then one Point per event in sequence order."""

    type: Literal["FeatureCollection"] = "FeatureCollection"
    trip_id: uuid.UUID
    features: list[TrackPathFeature | TrackEventFeature]
