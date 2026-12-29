import uuid
from datetime import datetime

from pydantic import BaseModel

from app.core.enums import ArrivalPointKind, DataSource, DestinationCategory, OsmElementType
from app.core.geo import Coordinate
from app.core.geojson import LineStringGeometry, MultiPolygonGeometry


class DestinationOut(BaseModel):
    id: uuid.UUID
    name: str
    category: DestinationCategory
    address: str
    location: Coordinate
    data_source: DataSource
    source_attribution: str
    osm_type: OsmElementType | None
    osm_id: int | None
    active_arrival_point_count: int
    created_at: datetime
    updated_at: datetime


class ArrivalPointOut(BaseModel):
    id: uuid.UUID
    destination_id: uuid.UUID
    label: str
    kind: ArrivalPointKind
    location: Coordinate
    is_primary: bool
    is_acceptable: bool
    acceptance_radius_m: float | None
    frontage_line: LineStringGeometry | None
    data_source: DataSource
    osm_node_id: int | None
    is_active: bool


class DestinationDetailOut(DestinationOut):
    footprint: MultiPolygonGeometry | None
    arrival_points: list[ArrivalPointOut]
