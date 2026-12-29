"""Turn destinations and the fleet into ingest payloads, one per simulated trip.

Each trip gets a `simulation_label`, the ground truth the validator (Step 5) is checked
against:

- success: the route ends at the primary entrance and the car stops there.
- alternate_arrival: the car stops at another acceptable point (a garage, a side door).
- incorrect_arrival: a one-off failure. Either the route itself ends at the wrong place
  (routing endpoint) or the route is right and the car stops somewhere else (final
  approach). Wrong places are the opposite side of the street, a neighbouring block, or a
  known wrong point such as a staff-only door.
- recurring_failure: at a few hotspot destinations, routes keep ending at the same wrong
  point, across vehicles and software versions, so the failures cluster on the map.
- regression: candidate build 2026.48.2 sends trips to two destinations to the wrong place,
  where earlier builds succeed.
- insufficient_data: GPS lost before arrival, a very imprecise final fix, or a cancelled trip.

Same seed, same output: every random choice comes from a generator seeded per trip.
"""

import random
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from app.core.enums import SimulationLabel, TripStatus
from seed.destinations import DEFAULT_PATH, read_destinations
from seed.ids import destination_id
from simulator.fleet import REGRESSION_VERSION, SimulatedVehicle, fleet
from simulator.geo import LonLat, distance_m, jitter, mirror_across_line, offset_polar
from simulator.track import build_track, route_waypoints

DEFAULT_START = datetime(2026, 9, 15, tzinfo=UTC)
DEFAULT_END = datetime(2026, 12, 20, tzinfo=UTC)

# Approximate neighbourhood centres used as trip origins (simulated, not surveyed).
ORIGINS: tuple[LonLat, ...] = (
    (-122.4194, 37.7599),  # Mission
    (-122.4950, 37.7540),  # Outer Sunset
    (-122.4830, 37.7800),  # Richmond
    (-122.4330, 37.7502),  # Noe Valley
    (-122.4370, 37.8000),  # Marina
    (-122.4100, 37.8000),  # North Beach
    (-122.4000, 37.7785),  # SoMa
    (-122.4156, 37.7390),  # Bernal Heights
    (-122.4300, 37.7240),  # Excelsior
    (-122.3890, 37.7330),  # Bayview
    (-122.4000, 37.7600),  # Potrero Hill
    (-122.4469, 37.7692),  # Haight-Ashbury
    (-122.4350, 37.7609),  # Castro
    (-122.4350, 37.7925),  # Pacific Heights
    (-122.4660, 37.7600),  # Inner Sunset
    (-122.4330, 37.7340),  # Glen Park
    (-122.3880, 37.7580),  # Dogpatch
)
MIN_TRIP_DISTANCE_M = 1_200.0

# Hotspots: destination key -> label of the wrong point routes keep ending at.
RECURRING_HOTSPOTS: dict[str, str] = {
    "osm-way-160702015": "Side entrance, Fulton Street (access: students)",  # Saint Mary's
    "osm-way-160705973": "Service door, Sacramento Street (access: private)",  # CPMC Pacific
    "osm-way-160703804": "Parking, Stone Street (access: private)",  # Chinese Hospital
}
RECURRING_SHARE = 0.4
# Regressions in REGRESSION_VERSION: destination key -> how the candidate build fails.
REGRESSIONS: dict[str, str] = {
    "osm-way-160833245": "Parking, Geary Boulevard (access: private)",  # Kaiser Geary
    "osm-way-288533921": "opposite_side",  # CPMC Van Ness
}
REGRESSION_SHARE = 0.85
REGRESSION_FOCUS = 0.4

# Mix for everything that is not a hotspot or regression trip.
BASE_MIX: tuple[tuple[SimulationLabel, float], ...] = (
    (SimulationLabel.SUCCESS, 0.60),
    (SimulationLabel.ALTERNATE_ARRIVAL, 0.18),
    (SimulationLabel.INCORRECT_ARRIVAL, 0.14),
    (SimulationLabel.INSUFFICIENT_DATA, 0.08),
)


@dataclass(frozen=True)
class SimPoint:
    label: str
    location: LonLat
    is_primary: bool
    is_acceptable: bool
    frontage_line: list[LonLat] | None


@dataclass(frozen=True)
class SimDestination:
    key: str
    name: str
    address: str
    location: LonLat
    points: tuple[SimPoint, ...]

    @property
    def primary(self) -> SimPoint:
        return next(p for p in self.points if p.is_primary)

    @property
    def alternates(self) -> list[SimPoint]:
        return [p for p in self.points if p.is_acceptable and not p.is_primary]

    @property
    def wrong_points(self) -> list[SimPoint]:
        return [p for p in self.points if not p.is_acceptable]

    def point(self, label: str) -> SimPoint:
        return next(p for p in self.points if p.label == label)


def load_destinations(path: Path = DEFAULT_PATH) -> list[SimDestination]:
    return [
        SimDestination(
            key=loaded.seed.key,
            name=loaded.seed.name,
            address=loaded.seed.address,
            location=loaded.location,
            points=tuple(
                SimPoint(
                    label=p.label,
                    location=p.location,
                    is_primary=p.is_primary,
                    is_acceptable=p.is_acceptable,
                    frontage_line=p.frontage_line,
                )
                for p in loaded.seed.arrival_points
            ),
        )
        for loaded in read_destinations(path)
    ]


@dataclass(frozen=True)
class Outcome:
    label: SimulationLabel
    planned: LonLat
    stop: LonLat  # where the track ends
    arrives: bool  # whether the car reports an arrival at `stop`
    arrival_accuracy_m: float | None = None
    status: TripStatus = TripStatus.COMPLETED
    cut_at_fraction: float | None = None


def opposite_side(point: SimPoint) -> LonLat | None:
    if point.frontage_line is None:
        return None
    return mirror_across_line(point.location, point.frontage_line, min_offset_m=12.0)


def _wrong_place(rng: random.Random, destination: SimDestination) -> LonLat:
    options: list[LonLat] = [offset_polar(destination.location, rng.uniform(120, 250),
                                          rng.uniform(0, 360))]  # neighbouring block
    opposite = opposite_side(destination.primary)
    if opposite is not None:
        options.append(opposite)
    options.extend(p.location for p in destination.wrong_points)
    return rng.choice(options)


def _settle(rng: random.Random, point: LonLat) -> LonLat:
    """Where a car aiming at `point` actually comes to rest: a few metres off."""
    return jitter(rng, point, 3.0)


def _incorrect(rng: random.Random, destination: SimDestination) -> Outcome:
    wrong = _wrong_place(rng, destination)
    if rng.random() < 0.7:  # the route itself ended at the wrong place
        return Outcome(SimulationLabel.INCORRECT_ARRIVAL, wrong, _settle(rng, wrong), True, 4.0)
    # Right route, wrong final approach.
    planned = destination.primary.location
    return Outcome(SimulationLabel.INCORRECT_ARRIVAL, planned, _settle(rng, wrong), True, 4.0)


def _insufficient(rng: random.Random, destination: SimDestination) -> Outcome:
    planned = destination.primary.location
    roll = rng.random()
    if roll < 0.5:  # GPS lost on the way
        return Outcome(SimulationLabel.INSUFFICIENT_DATA, planned, planned, False,
                       cut_at_fraction=rng.uniform(0.55, 0.85))
    if roll < 0.8:  # arrived, but the final fix is too imprecise to judge
        return Outcome(SimulationLabel.INSUFFICIENT_DATA, planned, jitter(rng, planned, 30.0),
                       True, round(rng.uniform(90.0, 150.0), 1))
    return Outcome(SimulationLabel.INSUFFICIENT_DATA, planned, planned, False,
                   status=TripStatus.CANCELLED, cut_at_fraction=rng.uniform(0.2, 0.5))


def choose_outcome(rng: random.Random, destination: SimDestination, version: str) -> Outcome:
    regression = REGRESSIONS.get(destination.key)
    if regression is not None and version == REGRESSION_VERSION and rng.random() < REGRESSION_SHARE:
        if regression == "opposite_side":
            wrong = opposite_side(destination.primary)
            assert wrong is not None, f"{destination.key} primary has no frontage line"
        else:
            wrong = destination.point(regression).location
        return Outcome(SimulationLabel.REGRESSION, wrong, _settle(rng, wrong), True, 4.0)

    hotspot = RECURRING_HOTSPOTS.get(destination.key)
    if hotspot is not None and rng.random() < RECURRING_SHARE:
        wrong = destination.point(hotspot).location
        return Outcome(SimulationLabel.RECURRING_FAILURE, wrong, _settle(rng, wrong), True, 4.0)

    labels, weights = zip(*BASE_MIX, strict=True)
    label = rng.choices(labels, weights=weights)[0]
    if label == SimulationLabel.ALTERNATE_ARRIVAL and destination.alternates:
        target = rng.choice(destination.alternates).location
        return Outcome(label, target, _settle(rng, target), True, 4.0)
    if label == SimulationLabel.INCORRECT_ARRIVAL:
        return _incorrect(rng, destination)
    if label == SimulationLabel.INSUFFICIENT_DATA:
        return _insufficient(rng, destination)
    primary = destination.primary.location
    return Outcome(SimulationLabel.SUCCESS, primary, _settle(rng, primary), True, 4.0)


def _origin(rng: random.Random, destination: SimDestination) -> LonLat:
    for _ in range(20):
        candidate = jitter(rng, rng.choice(ORIGINS), 250.0)
        if distance_m(candidate, destination.location) >= MIN_TRIP_DISTANCE_M:
            return candidate
    return offset_polar(destination.location, 2_000.0, rng.uniform(0, 360))


def _coordinate(point: LonLat) -> dict[str, float]:
    return {"lon": round(point[0], 7), "lat": round(point[1], 7)}


def build_trip(
    seed: int,
    index: int,
    destinations: list[SimDestination],
    vehicles: list[SimulatedVehicle],
    start: datetime,
    end: datetime,
) -> dict[str, Any]:
    rng = random.Random(f"arrival-qa:{seed}:{index}")
    vehicle = rng.choice(vehicles)
    span_s = int((end - start).total_seconds())
    started_at = start + timedelta(seconds=rng.randrange(span_s))
    version = vehicle.version_at(started_at)
    # Candidate-build trips visit the regression destinations more often, so the
    # regression has enough trips to show up in a baseline-vs-candidate comparison.
    regression_places = [d for d in destinations if d.key in REGRESSIONS]
    if version == REGRESSION_VERSION and regression_places and rng.random() < REGRESSION_FOCUS:
        destination = rng.choice(regression_places)
    else:
        destination = rng.choice(destinations)

    outcome = choose_outcome(rng, destination, version)
    origin = _origin(rng, destination)
    track = build_track(
        rng,
        route_waypoints(rng, origin, outcome.stop),
        started_at,
        arrives=outcome.arrives,
        cut_at_fraction=outcome.cut_at_fraction,
    )
    return {
        "external_trip_id": f"sim-s{seed}-{index:05d}",
        "vehicle": {"vehicle_identifier": vehicle.identifier, "model": vehicle.model.value},
        "software_version": version,
        "is_simulated": True,
        "simulation_label": outcome.label.value,
        "origin": _coordinate(origin),
        "requested_destination_id": str(destination_id(destination.key)),
        "requested_destination_text": f"{destination.name}, {destination.address}",
        "requested_point": _coordinate(destination.location),
        "planned_endpoint": _coordinate(outcome.planned),
        "actual_arrival": _coordinate(outcome.stop) if outcome.arrives else None,
        "arrival_accuracy_m": outcome.arrival_accuracy_m if outcome.arrives else None,
        "started_at": started_at.isoformat(),
        "ended_at": track.ended_at.isoformat(),
        "status": outcome.status.value,
        "events": track.events,
    }


def generate_trips(
    seed: int,
    count: int,
    *,
    destinations: list[SimDestination] | None = None,
    start: datetime = DEFAULT_START,
    end: datetime = DEFAULT_END,
) -> list[dict[str, Any]]:
    """`count` trips, sorted by start time so each vehicle's version only moves forward."""
    places = destinations if destinations is not None else load_destinations()
    vehicles = fleet()
    trips = [build_trip(seed, i, places, vehicles, start, end) for i in range(count)]
    return sorted(trips, key=lambda trip: (trip["started_at"], trip["external_trip_id"]))
