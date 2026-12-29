"""Metre-based offsets on WGS84 coordinates, accurate enough over a city."""

import math
import random

LonLat = tuple[float, float]

METRES_PER_DEGREE_LAT = 111_320.0


def _metres_per_degree_lon(lat: float) -> float:
    return METRES_PER_DEGREE_LAT * math.cos(math.radians(lat))


def offset(point: LonLat, east_m: float, north_m: float) -> LonLat:
    lon, lat = point
    return (lon + east_m / _metres_per_degree_lon(lat), lat + north_m / METRES_PER_DEGREE_LAT)


def offset_polar(point: LonLat, distance_m: float, bearing_deg: float) -> LonLat:
    angle = math.radians(bearing_deg)
    return offset(point, distance_m * math.sin(angle), distance_m * math.cos(angle))


def delta_m(a: LonLat, b: LonLat) -> tuple[float, float]:
    """(east, north) metres from a to b."""
    mid_lat = (a[1] + b[1]) / 2
    return ((b[0] - a[0]) * _metres_per_degree_lon(mid_lat),
            (b[1] - a[1]) * METRES_PER_DEGREE_LAT)


def distance_m(a: LonLat, b: LonLat) -> float:
    east, north = delta_m(a, b)
    return math.hypot(east, north)


def bearing_deg(a: LonLat, b: LonLat) -> float:
    east, north = delta_m(a, b)
    return math.degrees(math.atan2(east, north)) % 360.0


def jitter(rng: random.Random, point: LonLat, sigma_m: float) -> LonLat:
    """Gaussian GPS-style noise around a point."""
    return offset(point, rng.gauss(0, sigma_m), rng.gauss(0, sigma_m))


def mirror_across_line(point: LonLat, line: list[LonLat], min_offset_m: float) -> LonLat:
    """Reflect `point` across the nearest segment of `line` (the street centreline), so the
    result is on the opposite side of the street, at least `min_offset_m` from the line."""
    best: tuple[float, float, float, float, float] | None = None  # dist, ex, ey, nx, ny
    for a, b in zip(line, line[1:], strict=False):
        ax, ay = delta_m(point, a)
        bx, by = delta_m(point, b)
        dx, dy = bx - ax, by - ay
        length_sq = dx * dx + dy * dy
        t = 0.0 if length_sq == 0 else max(0.0, min(1.0, -(ax * dx + ay * dy) / length_sq))
        cx, cy = ax + t * dx, ay + t * dy  # closest point on the segment, relative to point
        distance = math.hypot(cx, cy)
        if best is None or distance < best[0]:
            length = math.sqrt(length_sq) or 1.0
            best = (distance, cx, cy, -dy / length, dx / length)
    assert best is not None
    distance, cx, cy, nx, ny = best
    if distance < 1e-6:  # the point lies on the line: step off along the normal
        return offset(point, nx * min_offset_m, ny * min_offset_m)
    # Same distance again beyond the closest point, but never closer than min_offset_m.
    beyond = max(distance, min_offset_m)
    ux, uy = cx / distance, cy / distance
    return offset(point, cx + ux * beyond, cy + uy * beyond)
