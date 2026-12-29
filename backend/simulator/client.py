"""Send trips to the telemetry ingest endpoint and tally what happened."""

import time
from collections import Counter
from collections.abc import Iterable
from typing import Any

import httpx

INGEST_PATH = "/api/v1/telemetry/trips"
RETRIES = 3


def send_trips(client: httpx.Client, trips: Iterable[dict[str, Any]]) -> Counter[str]:
    """POST each trip; returns counts of created / replayed / conflict / rejected / failed.

    The client must already carry the X-Ingest-Key header. Connection errors and 5xx answers
    are retried, which is safe because ingest is idempotent.
    """
    outcomes: Counter[str] = Counter()
    for trip in trips:
        outcomes[_send_one(client, trip)] += 1
    return outcomes


def _send_one(client: httpx.Client, trip: dict[str, Any]) -> str:
    for attempt in range(1, RETRIES + 1):
        try:
            response = client.post(INGEST_PATH, json=trip)
        except httpx.TransportError:
            if attempt == RETRIES:
                return "failed"
            time.sleep(0.5 * attempt)
            continue
        if response.status_code >= 500 and attempt < RETRIES:
            time.sleep(0.5 * attempt)
            continue
        if response.status_code == 201:
            return "created"
        if response.status_code == 200:
            return "replayed"
        if response.status_code == 409:
            return "conflict"
        if response.status_code in (401, 422):
            return "rejected"
        return "failed"
    return "failed"
