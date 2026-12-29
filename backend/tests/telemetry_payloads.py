"""Builders for telemetry ingest payloads, shared by unit and integration tests."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

BASE_LON, BASE_LAT = -122.4194, 37.7793
STARTED_AT = datetime(2026, 11, 2, 15, 0, tzinfo=UTC)


def event(sequence_no: int, *, seconds: int | None = None, **overrides: Any) -> dict[str, Any]:
    recorded = STARTED_AT + timedelta(seconds=seconds if seconds is not None else sequence_no * 5)
    values: dict[str, Any] = {
        "sequence_no": sequence_no,
        "recorded_at": recorded.isoformat(),
        "event_type": "gps_fix",
        "location": {"lon": BASE_LON + sequence_no * 0.0001, "lat": BASE_LAT},
        "speed_mps": 8.5,
        "heading_deg": 90.0,
        "accuracy_m": 4.0,
    }
    return values | overrides


def trip_payload(event_count: int = 5, **overrides: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "external_trip_id": f"test-{uuid.uuid4().hex[:12]}",
        "vehicle": {"vehicle_identifier": f"SIM-TEST-{uuid.uuid4().hex[:8]}", "model": "model_y"},
        "software_version": "2026.44.0",
        "is_simulated": True,
        "simulation_label": "success",
        "origin": {"lon": BASE_LON - 0.02, "lat": BASE_LAT - 0.01},
        "requested_destination_text": "Test Hospital",
        "requested_point": {"lon": BASE_LON, "lat": BASE_LAT},
        "planned_endpoint": {"lon": BASE_LON + 0.0002, "lat": BASE_LAT},
        "actual_arrival": {"lon": BASE_LON + 0.0002, "lat": BASE_LAT + 0.00001},
        "arrival_accuracy_m": 4.0,
        "started_at": STARTED_AT.isoformat(),
        "ended_at": (STARTED_AT + timedelta(minutes=15)).isoformat(),
        "status": "completed",
        "events": [event(i) for i in range(event_count)],
    }
    return values | overrides
