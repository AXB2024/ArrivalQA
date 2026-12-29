"""Deterministic ids for seeded rows.

Seeded destinations and arrival points get uuid5 ids derived from their stable keys, so the
loader can be re-run safely and the simulator (and later, regression tests) can name a
destination without querying the database first.
"""

import uuid

# Fixed namespace for Arrival QA seed data. Never change it: every seeded id depends on it.
SEED_NAMESPACE = uuid.UUID("6f1d3c52-9a0e-4c47-8d0b-2f6b6a3e9c10")


def destination_id(key: str) -> uuid.UUID:
    return uuid.uuid5(SEED_NAMESPACE, f"destination:{key}")


def arrival_point_id(destination_key: str, label: str) -> uuid.UUID:
    return uuid.uuid5(SEED_NAMESPACE, f"arrival_point:{destination_key}:{label}")
