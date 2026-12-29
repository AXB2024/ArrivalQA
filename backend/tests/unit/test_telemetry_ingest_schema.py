import struct
from datetime import timedelta, timezone
from typing import Any

import pytest
from geoalchemy2 import WKBElement
from pydantic import ValidationError

from app.core.geo import Coordinate, coordinate_from_wkb, point_ewkt
from app.modules.telemetry.schemas import TripIngest
from app.modules.vehicles.anonymization import anonymize_vehicle_identifier
from tests.telemetry_payloads import STARTED_AT, event, trip_payload


def _errors(payload: dict[str, Any]) -> str:
    with pytest.raises(ValidationError) as caught:
        TripIngest.model_validate(payload)
    return str(caught.value)


# --- payload hash ----------------------------------------------------------------------


def test_payload_hash_ignores_time_zone_spelling_and_event_order() -> None:
    payload = trip_payload()
    in_utc = TripIngest.model_validate(payload)

    plus_two = timezone(timedelta(hours=2))
    shifted = payload | {
        "started_at": STARTED_AT.astimezone(plus_two).isoformat(),
        "events": list(reversed(payload["events"])),
    }

    assert TripIngest.model_validate(shifted).payload_hash() == in_utc.payload_hash()


def test_payload_hash_changes_when_any_value_changes() -> None:
    payload = trip_payload()
    moved = payload | {"actual_arrival": {"lon": -122.41, "lat": 37.78}}

    original = TripIngest.model_validate(payload).payload_hash()
    assert TripIngest.model_validate(moved).payload_hash() != original


# --- validation rules ------------------------------------------------------------------


def test_simulation_label_requires_is_simulated() -> None:
    message = _errors(trip_payload(is_simulated=False, simulation_label="success"))
    assert "simulation_label is only allowed" in message


def test_ended_before_started_is_rejected() -> None:
    message = _errors(trip_payload(ended_at=(STARTED_AT - timedelta(minutes=1)).isoformat()))
    assert "ended_at must not be before started_at" in message


def test_finished_trip_needs_ended_at_and_in_progress_trip_must_not_have_one() -> None:
    assert "ended_at is required" in _errors(trip_payload(ended_at=None))
    assert "in_progress trip cannot have ended_at" in _errors(trip_payload(status="in_progress"))


def test_duplicate_sequence_numbers_are_rejected() -> None:
    message = _errors(trip_payload(events=[event(1), event(1, seconds=9)]))
    assert "sequence_no values must be unique" in message


def test_naive_timestamps_are_rejected() -> None:
    _errors(trip_payload(started_at="2026-11-02T15:00:00"))


def test_unknown_fields_and_out_of_range_values_are_rejected() -> None:
    _errors(trip_payload(owner_id="someone"))
    _errors(trip_payload(origin={"lon": -200, "lat": 37.7}))
    _errors(trip_payload(events=[event(0, heading_deg=361)]))
    _errors(trip_payload(events=[event(0, speed_mps=-1)]))


# --- helpers ---------------------------------------------------------------------------


def test_anonymized_id_is_stable_case_insensitive_and_hides_the_raw_value() -> None:
    first = anonymize_vehicle_identifier("5YJ3E1EA7KF000001")
    assert anonymize_vehicle_identifier("  5yj3e1ea7kf000001 ") == first
    assert anonymize_vehicle_identifier("5YJ3E1EA7KF000002") != first
    assert len(first) == 32
    assert "5YJ3" not in first


def test_point_round_trips_through_ewkb() -> None:
    srid_flag = 0x20000000
    raw = struct.pack("<BIIdd", 1, 1 | srid_flag, 4326, -122.4194, 37.7793)

    assert coordinate_from_wkb(WKBElement(raw, extended=True)) == Coordinate(
        lon=-122.4194, lat=37.7793
    )
    assert point_ewkt(-122.4194, 37.7793) == "SRID=4326;POINT(-122.4194 37.7793)"


def test_non_point_wkb_is_rejected() -> None:
    linestring_header = struct.pack("<BII", 1, 2, 2) + b"\x00" * 32
    with pytest.raises(ValueError, match="Expected a point"):
        coordinate_from_wkb(WKBElement(linestring_header))
