"""A small test hospital laid out in metres, so validation tests can place stops precisely.

Local frame: x east, y north, metres from the factories' base point.

    y=80  +-----------------------+      dock (-40, 70), unacceptable, 15 m
          |  property footprint   |      parking (40, 60), acceptable, 30 m
          |                       |      main entrance (0, 0), primary, 25 m
    y=0   +-----------[M]---------+
    y=-10 ===== frontage street (centreline) =====

A neighbouring property ("Neighbour Clinic") covers x 200..260, y 0..60.
"""

import math
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.core.enums import ArrivalPointKind
from app.db.models import Destination, DestinationArrivalPoint
from tests.integration.factories import BASE_LAT, BASE_LON, make_arrival_point, make_destination

_M_PER_DEG_LAT = 111_320.0
_M_PER_DEG_LON = _M_PER_DEG_LAT * math.cos(math.radians(BASE_LAT))


def lonlat(x: float, y: float) -> tuple[float, float]:
    return (BASE_LON + x / _M_PER_DEG_LON, BASE_LAT + y / _M_PER_DEG_LAT)


def coord(x: float, y: float) -> dict[str, float]:
    lon, lat = lonlat(x, y)
    return {"lon": lon, "lat": lat}


def point_ewkt(x: float, y: float) -> str:
    lon, lat = lonlat(x, y)
    return f"SRID=4326;POINT({lon} {lat})"


def _ring(x0: float, y0: float, x1: float, y1: float) -> str:
    corners = [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]
    return ", ".join("{} {}".format(*lonlat(x, y)) for x, y in corners)


def box_ewkt(x0: float, y0: float, x1: float, y1: float) -> str:
    return f"SRID=4326;MULTIPOLYGON((({_ring(x0, y0, x1, y1)})))"


def line_ewkt(*points: tuple[float, float]) -> str:
    body = ", ".join("{} {}".format(*lonlat(x, y)) for x, y in points)
    return f"SRID=4326;LINESTRING({body})"


@dataclass(frozen=True)
class Site:
    hospital: Destination
    neighbour: Destination
    main: DestinationArrivalPoint
    parking: DestinationArrivalPoint
    dock: DestinationArrivalPoint
    neighbour_entrance: DestinationArrivalPoint


def make_site(db: Session) -> Site:
    hospital = make_destination(
        db, name="Site Hospital", location=point_ewkt(0, 40), footprint=box_ewkt(-50, 0, 50, 80)
    )
    main = make_arrival_point(
        db,
        hospital,
        label="Main entrance, Test Street",
        kind=ArrivalPointKind.MAIN_ENTRANCE,
        location=point_ewkt(0, 0),
        is_primary=True,
        acceptance_radius_m=25.0,
        frontage_line=line_ewkt((-60, -10), (60, -10)),
    )
    parking = make_arrival_point(
        db,
        hospital,
        label="Parking, Test Street",
        kind=ArrivalPointKind.PARKING_LOT,
        location=point_ewkt(40, 60),
        acceptance_radius_m=30.0,
    )
    dock = make_arrival_point(
        db,
        hospital,
        label="Service door (access: private)",
        kind=ArrivalPointKind.LOADING_DOCK,
        location=point_ewkt(-40, 70),
        is_acceptable=False,
        acceptance_radius_m=15.0,
    )
    neighbour = make_destination(
        db,
        name="Neighbour Clinic",
        location=point_ewkt(230, 30),
        footprint=box_ewkt(200, 0, 260, 60),
    )
    neighbour_entrance = make_arrival_point(
        db,
        neighbour,
        label="Clinic entrance",
        location=point_ewkt(230, 0),
        is_primary=True,
        acceptance_radius_m=20.0,
    )
    db.commit()
    return Site(hospital, neighbour, main, parking, dock, neighbour_entrance)
