"""Coordinates in API schemas and their conversion to and from PostGIS geography values.

Points are written as EWKT strings (GeoAlchemy wraps them in ST_GeogFromText) and read
back from the EWKB that PostGIS returns, so reading a point needs no extra SQL function.
"""

import struct

from geoalchemy2 import WKBElement
from pydantic import BaseModel, ConfigDict, Field

from app.db.columns import WGS84_SRID

_WKB_POINT = 1
_EWKB_SRID_FLAG = 0x20000000
_EWKB_TYPE_MASK = 0x0FFFFFFF


class Coordinate(BaseModel):
    """A WGS84 position. Longitude first, as in GeoJSON and PostGIS."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    lon: float = Field(ge=-180, le=180)
    lat: float = Field(ge=-90, le=90)


def point_ewkt(lon: float, lat: float) -> str:
    return f"SRID={WGS84_SRID};POINT({lon!r} {lat!r})"


def coordinate_ewkt(coordinate: Coordinate) -> str:
    return point_ewkt(coordinate.lon, coordinate.lat)


def linestring_ewkt(coordinates: list[tuple[float, float]]) -> str:
    body = ", ".join(f"{lon!r} {lat!r}" for lon, lat in coordinates)
    return f"SRID={WGS84_SRID};LINESTRING({body})"


def coordinate_from_wkb(element: WKBElement | None) -> Coordinate | None:
    """Decode a PostGIS point. Raises ValueError for any other geometry type."""
    if element is None:
        return None
    data = element.data
    raw = bytes.fromhex(data) if isinstance(data, str) else bytes(data)
    if len(raw) < 21:
        raise ValueError("WKB too short for a point")

    order = "<" if raw[0] == 1 else ">"
    (geometry_type,) = struct.unpack_from(f"{order}I", raw, 1)
    offset = 5
    if geometry_type & _EWKB_SRID_FLAG:
        offset += 4  # skip the embedded SRID
    if geometry_type & _EWKB_TYPE_MASK != _WKB_POINT:
        raise ValueError(f"Expected a point, got WKB type {geometry_type & _EWKB_TYPE_MASK}")
    lon, lat = struct.unpack_from(f"{order}dd", raw, offset)
    return Coordinate(lon=lon, lat=lat)
