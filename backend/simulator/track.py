"""Synthetic GPS tracks.

Routes are not road-snapped (no routing engine is needed): the car drives an L-shaped path
roughly following San Francisco's street grid, then a short final approach to where it
stops. Speed slows near the end, fixes come every few seconds with GPS-like noise.
"""

import random
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from app.core.enums import TelemetryEventType
from simulator.geo import LonLat, bearing_deg, distance_m, jitter, offset_polar

FIX_INTERVAL_S = 5.0
CRUISE_SPEED_MPS = (8.0, 13.0)
APPROACH_SPEED_MPS = 3.0
APPROACH_DISTANCE_M = 150.0
PARKED_AFTER_S = 45


@dataclass(frozen=True)
class Track:
    events: list[dict[str, Any]]
    ended_at: datetime


def _round(point: LonLat) -> dict[str, float]:
    return {"lon": round(point[0], 7), "lat": round(point[1], 7)}


def route_waypoints(rng: random.Random, origin: LonLat, stop: LonLat) -> list[LonLat]:
    """Origin, one grid-style corner, an approach point ~80 m out, then the stop."""
    corner = (stop[0], origin[1]) if rng.random() < 0.5 else (origin[0], stop[1])
    approach = offset_polar(stop, 80.0, rng.uniform(0, 360))
    return [origin, corner, approach, stop]


def _sample_path(path: list[LonLat], step_m: float) -> list[LonLat]:
    """Points every `step_m` metres along the path, always including the last vertex."""
    points = [path[0]]
    remaining = step_m  # distance still to go before the next sample
    for a, b in zip(path, path[1:], strict=False):
        length = distance_m(a, b)
        position = 0.0
        while length - position >= remaining:
            position += remaining
            t = position / length
            points.append((a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])))
            remaining = step_m
        remaining -= length - position
    if distance_m(points[-1], path[-1]) > 0.01:
        points.append(path[-1])
    return points


def build_track(
    rng: random.Random,
    path: list[LonLat],
    started_at: datetime,
    *,
    arrives: bool,
    cut_at_fraction: float | None = None,
) -> Track:
    """GPS events along `path`.

    `arrives`: end with ARRIVED and PARKED events at the last vertex.
    `cut_at_fraction`: the signal is lost after this share of the fixes (no arrival).
    """
    cruise = rng.uniform(*CRUISE_SPEED_MPS)
    raw_points = _sample_path(path, cruise * FIX_INTERVAL_S / 2)
    stop = path[-1]
    # Thin out the cruise part to one fix per interval, keep every point near the end.
    points = [
        p for i, p in enumerate(raw_points)
        if distance_m(p, stop) < APPROACH_DISTANCE_M or i % 2 == 0
    ]
    if cut_at_fraction is not None:
        points = points[: max(2, int(len(points) * cut_at_fraction))]

    events: list[dict[str, Any]] = []
    moment = started_at
    for index, point in enumerate(points):
        near_end = distance_m(point, stop) < APPROACH_DISTANCE_M
        speed = APPROACH_SPEED_MPS if near_end else cruise
        following = points[index + 1] if index + 1 < len(points) else point
        heading = bearing_deg(point, following) if following != point else 0.0
        accuracy = rng.uniform(3.0, 7.0)
        events.append({
            "sequence_no": index,
            "recorded_at": moment.isoformat(),
            "event_type": (
                TelemetryEventType.ROUTE_PLANNED if index == 0 else TelemetryEventType.GPS_FIX
            ).value,
            "location": _round(jitter(rng, point, accuracy / 2)),
            "speed_mps": round(speed * rng.uniform(0.85, 1.1), 2),
            "heading_deg": round(heading, 1),
            "accuracy_m": round(accuracy, 1),
        })
        if index + 1 < len(points):
            step = distance_m(point, points[index + 1])
            moment += timedelta(seconds=max(1.0, round(step / speed, 1)))

    if arrives:
        for offset_s, event_type in ((2, TelemetryEventType.ARRIVED),
                                     (PARKED_AFTER_S, TelemetryEventType.PARKED)):
            moment_at = moment + timedelta(seconds=offset_s)
            events.append({
                "sequence_no": len(events),
                "recorded_at": moment_at.isoformat(),
                "event_type": event_type.value,
                "location": _round(stop),
                "speed_mps": 0.0,
                "heading_deg": events[-1]["heading_deg"],
                "accuracy_m": round(rng.uniform(3.0, 6.0), 1),
            })
        moment += timedelta(seconds=PARKED_AFTER_S)
    return Track(events=events, ended_at=moment)
