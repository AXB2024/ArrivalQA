"""Where a car following a recomputed route would stop.

Valhalla's route shape ends on the road centreline, which is also what the seeded
frontage lines are, so judging the raw endpoint would put every stop "on" the street. A
car pulls over to the curb on its right (right-hand traffic), so the modelled stop is the
endpoint moved CURB_OFFSET_M to the right of the final direction of travel. A route that
arrives with the destination on its left therefore stops across the street from it,
which is exactly the wrong-side-of-road failure. Fixture routes already end at a curb
point and are used as they are.
"""

import math

from app.core.enums import RoutingEngine
from app.core.geo import Coordinate

CURB_OFFSET_M = 5.0
_M_PER_DEG_LAT = 111_320.0
_MIN_SEGMENT_M = 0.5  # ignore near-duplicate shape points when finding the direction


def _east_north_m(a: tuple[float, float], b: tuple[float, float]) -> tuple[float, float]:
    m_per_deg_lon = _M_PER_DEG_LAT * math.cos(math.radians((a[1] + b[1]) / 2))
    return ((b[0] - a[0]) * m_per_deg_lon, (b[1] - a[1]) * _M_PER_DEG_LAT)


def curb_stop(
    coordinates: list[tuple[float, float]], offset_m: float = CURB_OFFSET_M
) -> Coordinate | None:
    """The route's last point moved `offset_m` to the right of the last direction of
    travel; the last point itself if the route has no usable final segment."""
    if not coordinates:
        return None
    end = coordinates[-1]
    for previous in reversed(coordinates[:-1]):
        east, north = _east_north_m(previous, end)
        length = math.hypot(east, north)
        if length >= _MIN_SEGMENT_M:
            # Rotate the unit direction (east, north) 90 degrees clockwise: right-hand side.
            right_east, right_north = north / length, -east / length
            m_per_deg_lon = _M_PER_DEG_LAT * math.cos(math.radians(end[1]))
            return Coordinate(
                lon=end[0] + right_east * offset_m / m_per_deg_lon,
                lat=end[1] + right_north * offset_m / _M_PER_DEG_LAT,
            )
    return Coordinate(lon=end[0], lat=end[1])


def modelled_stop(
    engine: RoutingEngine, coordinates: list[tuple[float, float]]
) -> Coordinate | None:
    if not coordinates:
        return None
    if engine == RoutingEngine.VALHALLA:
        return curb_stop(coordinates)
    lon, lat = coordinates[-1]
    return Coordinate(lon=lon, lat=lat)
