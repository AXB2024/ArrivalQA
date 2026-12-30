import json
from collections import Counter
from datetime import datetime, timedelta
from typing import Any

import pytest

from app.core.enums import SimulationLabel
from app.modules.telemetry.schemas import TripIngest
from seed.build_destinations import OUTPUT_PATH, build
from seed.destinations import read_destinations
from seed.fetch_osm import RAW_PATH
from seed.ids import destination_id
from simulator.fleet import REGRESSION_VERSION, fleet
from simulator.geo import delta_m, distance_m, mirror_across_line
from simulator.scenarios import (
    DEFAULT_END,
    RECURRING_HOTSPOTS,
    REGRESSIONS,
    SimDestination,
    generate_trips,
    load_destinations,
)

SETTLE_TOLERANCE_M = 15.0  # 3 m sigma per axis; 15 m is about 5 sigma


@pytest.fixture(scope="module")
def destinations() -> list[SimDestination]:
    return load_destinations()


@pytest.fixture(scope="module")
def trips(destinations: list[SimDestination]) -> list[dict[str, Any]]:
    return generate_trips(42, 300, destinations=destinations)


def _by_id(destinations: list[SimDestination]) -> dict[str, SimDestination]:
    return {str(destination_id(d.key)): d for d in destinations}


def _lonlat(coordinate: dict[str, float]) -> tuple[float, float]:
    return (coordinate["lon"], coordinate["lat"])


# --- seed data --------------------------------------------------------------------------


def test_destinations_file_is_reproducible_from_the_raw_osm_response() -> None:
    rebuilt = json.loads(json.dumps(build(json.loads(RAW_PATH.read_text()))))
    assert rebuilt == json.loads(OUTPUT_PATH.read_text())


def test_seed_data_meets_the_requirements() -> None:
    loaded = read_destinations()
    assert len(loaded) >= 10
    for destination in loaded:
        points = destination.seed.arrival_points
        assert sum(p.is_primary for p in points) == 1
        assert sum(p.is_acceptable for p in points) >= 2 or destination.seed.key in {
            "osm-way-112073351"  # Davies: OSM maps one public door; its car parks are private
        }
        assert "OpenStreetMap" in destination.seed.source_attribution
    kinds = Counter(p.data_source.value for d in loaded for p in d.seed.arrival_points)
    assert set(kinds) == {"osm_verified"}  # no approximate points left (D-4.22)


# --- generated trips --------------------------------------------------------------------


def test_same_seed_gives_identical_trips(destinations: list[SimDestination]) -> None:
    first = generate_trips(7, 25, destinations=destinations)
    assert generate_trips(7, 25, destinations=destinations) == first
    assert generate_trips(8, 25, destinations=destinations) != first


def test_every_trip_is_a_valid_simulated_ingest_payload(trips: list[dict[str, Any]]) -> None:
    for trip in trips:
        parsed = TripIngest.model_validate(trip)
        assert parsed.is_simulated
        assert parsed.vehicle.vehicle_identifier.startswith("SIM-")
        assert parsed.ended_at is not None and parsed.ended_at < DEFAULT_END + timedelta(days=1)
        times = [event.recorded_at for event in parsed.events]
        assert times == sorted(times)
    assert len({trip["external_trip_id"] for trip in trips}) == len(trips)


def test_all_labels_are_present(trips: list[dict[str, Any]]) -> None:
    labels = Counter(trip["simulation_label"] for trip in trips)
    assert set(labels) == {label.value for label in SimulationLabel}
    assert labels[SimulationLabel.REGRESSION] >= 10
    assert labels[SimulationLabel.RECURRING_FAILURE] >= 10


def test_arrivals_match_their_label(
    trips: list[dict[str, Any]], destinations: list[SimDestination]
) -> None:
    places = _by_id(destinations)
    for trip in trips:
        destination = places[trip["requested_destination_id"]]
        label = SimulationLabel(trip["simulation_label"])
        arrival = trip["actual_arrival"] and _lonlat(trip["actual_arrival"])
        if label == SimulationLabel.SUCCESS:
            assert distance_m(arrival, destination.primary.location) < SETTLE_TOLERANCE_M
        elif label == SimulationLabel.ALTERNATE_ARRIVAL:
            assert min(
                distance_m(arrival, p.location) for p in destination.alternates
            ) < SETTLE_TOLERANCE_M
        elif label == SimulationLabel.RECURRING_FAILURE:
            hotspot = destination.point(RECURRING_HOTSPOTS[destination.key])
            assert distance_m(arrival, hotspot.location) < SETTLE_TOLERANCE_M
        elif label == SimulationLabel.REGRESSION:
            assert trip["software_version"] == REGRESSION_VERSION
            assert destination.key in REGRESSIONS
            assert distance_m(arrival, destination.primary.location) > 10
        elif label == SimulationLabel.INCORRECT_ARRIVAL:
            assert distance_m(arrival, destination.primary.location) > 10
        else:
            assert (
                trip["actual_arrival"] is None
                or trip["arrival_accuracy_m"] >= 90
                or trip["status"] == "cancelled"
            )


def test_earlier_builds_do_not_fail_at_regression_destinations(
    trips: list[dict[str, Any]], destinations: list[SimDestination]
) -> None:
    places = _by_id(destinations)
    baseline = [
        trip for trip in trips
        if places[trip["requested_destination_id"]].key in REGRESSIONS
        and trip["software_version"] != REGRESSION_VERSION
    ]
    assert baseline
    assert all(trip["simulation_label"] != "regression" for trip in baseline)


def test_vehicle_versions_only_move_forward(trips: list[dict[str, Any]]) -> None:
    order = ["2026.36.1", "2026.40.3", "2026.44.0", "2026.48.2"]
    seen: dict[str, int] = {}
    for trip in trips:  # sorted by start time
        vehicle = trip["vehicle"]["vehicle_identifier"]
        rank = order.index(trip["software_version"])
        assert rank >= seen.get(vehicle, 0)
        seen[vehicle] = rank


def test_vehicles_do_not_depend_on_the_seed() -> None:
    models = {v.identifier: v.model for v in fleet()}
    for seed in (1, 2):
        for trip in generate_trips(seed, 20):
            vehicle = trip["vehicle"]
            assert models[vehicle["vehicle_identifier"]].value == vehicle["model"]


def test_version_rollout_is_staggered() -> None:
    vehicles = fleet()
    moment = datetime.fromisoformat("2026-11-30T00:00:00+00:00")
    versions = {vehicle.version_at(moment) for vehicle in vehicles}
    assert versions == {"2026.44.0", REGRESSION_VERSION}


# --- geometry ---------------------------------------------------------------------------


def test_mirror_lands_on_the_other_side_of_the_street() -> None:
    street = [(-122.4200, 37.7800), (-122.4180, 37.7800)]  # runs east-west
    entrance = (-122.4190, 37.78005)  # ~5.6 m north of the centreline

    mirrored = mirror_across_line(entrance, street, min_offset_m=12.0)

    _, north = delta_m(street[0], mirrored)
    assert north < -11.9  # south side, at least 12 m from the centreline
