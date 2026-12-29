"""Generate simulated trips and send them to telemetry ingest.

    docker compose exec backend python -m simulator --trips 300 --seed 42
    docker compose exec backend python -m simulator --dry-run trips.jsonl

The ingest key comes from TELEMETRY_INGEST_KEY. Re-running with the same seed re-sends the
same trips, which ingest answers as replays without storing anything twice.
"""

import argparse
import json
import os
import sys
from collections import Counter
from pathlib import Path

import httpx

from simulator.client import send_trips
from simulator.scenarios import generate_trips


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m simulator", description=__doc__.split("\n")[0])
    parser.add_argument("--trips", type=int, default=300, help="number of trips (default 300)")
    parser.add_argument("--seed", type=int, default=42, help="random seed (default 42)")
    parser.add_argument("--api-url", default=os.environ.get("SIMULATOR_API_URL",
                                                            "http://localhost:8000"))
    parser.add_argument("--dry-run", metavar="FILE", type=Path,
                        help="write the trips as JSON lines to FILE instead of sending them")
    args = parser.parse_args(argv)
    if args.trips < 1:
        parser.error("--trips must be at least 1")

    trips = generate_trips(args.seed, args.trips)
    labels = Counter(trip["simulation_label"] for trip in trips)
    print("Generated " + ", ".join(f"{n} {label}" for label, n in sorted(labels.items())))

    if args.dry_run is not None:
        with args.dry_run.open("w") as output:
            for trip in trips:
                output.write(json.dumps(trip) + "\n")
        print(f"Wrote {len(trips)} trips to {args.dry_run}")
        return 0

    key = os.environ.get("TELEMETRY_INGEST_KEY")
    if not key:
        print("TELEMETRY_INGEST_KEY is not set.", file=sys.stderr)
        return 1
    with httpx.Client(base_url=args.api_url, headers={"X-Ingest-Key": key}, timeout=30) as client:
        outcomes = send_trips(client, trips)

    print("Ingest results: " + ", ".join(f"{n} {name}" for name, n in sorted(outcomes.items())))
    # Conflicts mean the generator changed since trips with these ids were first sent.
    return 0 if not (outcomes["failed"] or outcomes["rejected"] or outcomes["conflict"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
