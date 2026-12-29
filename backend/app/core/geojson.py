"""GeoJSON (RFC 7946) geometry shapes shared by API responses, so map libraries can draw
them directly. Coordinates are [longitude, latitude]."""

import json
from typing import Literal

from pydantic import BaseModel

Position = tuple[float, float]


class PointGeometry(BaseModel):
    type: Literal["Point"] = "Point"
    coordinates: Position


class LineStringGeometry(BaseModel):
    type: Literal["LineString"] = "LineString"
    coordinates: list[Position]


class PolygonGeometry(BaseModel):
    type: Literal["Polygon"] = "Polygon"
    coordinates: list[list[Position]]


class MultiPolygonGeometry(BaseModel):
    type: Literal["MultiPolygon"] = "MultiPolygon"
    coordinates: list[list[list[Position]]]


def line_from_geojson(text: str | None) -> LineStringGeometry | None:
    """Parse the output of PostGIS ST_AsGeoJSON for a LineString column."""
    return None if text is None else LineStringGeometry.model_validate(json.loads(text))


def polygon_from_geojson(text: str | None) -> PolygonGeometry | None:
    """Parse the output of PostGIS ST_AsGeoJSON for a Polygon column."""
    return None if text is None else PolygonGeometry.model_validate(json.loads(text))


def multipolygon_from_geojson(text: str | None) -> MultiPolygonGeometry | None:
    """Parse the output of PostGIS ST_AsGeoJSON for a MultiPolygon column."""
    return None if text is None else MultiPolygonGeometry.model_validate(json.loads(text))
