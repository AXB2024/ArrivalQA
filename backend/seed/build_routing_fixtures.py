"""Build the versioned routing fixtures used for regression testing without Valhalla.

    docker compose exec backend python -m seed.build_routing_fixtures

Each fixture stands for the routing behaviour of one simulated software build: routes to
a listed destination end at the listed endpoint, routes anywhere else end at the
destination's primary arrival point. The wrong places come from the simulator's own
designed failures (simulator/scenarios.py), so regression results can be checked against
a known answer:

- sim-nav-2026.44.0: the three recurring hotspots, which fail in every build.
- sim-nav-2026.48.2: the hotspots plus the candidate build's two regressions (Kaiser Geary
  to a private car park, CPMC Van Ness to the opposite side of the street).
- sim-nav-2026.50.0: a hypothetical fix build, not in the simulator: both regressions and
  the Chinese Hospital hotspot fixed; Saint Mary's and CPMC Pacific Heights still fail.

The files are committed, and a test checks that rebuilding gives the same bytes.
"""

import json
import sys
from pathlib import Path

from seed.ids import destination_id
from simulator.geo import LonLat
from simulator.scenarios import (
    RECURRING_HOTSPOTS,
    REGRESSIONS,
    SimDestination,
    load_destinations,
    opposite_side,
)

FIXTURE_DIR = Path(__file__).resolve().parents[1] / "app" / "modules" / "routing" / "fixtures"
FIXED_IN_2026_50 = {"osm-way-160703804"}  # Chinese Hospital


def _wrong_place(destination: SimDestination, how: str) -> LonLat:
    if how == "opposite_side":
        place = opposite_side(destination.primary)
        assert place is not None, f"{destination.key} primary has no frontage line"
        return place
    return destination.point(how).location


def _entry(destination: SimDestination, how: str) -> dict[str, object]:
    lon, lat = _wrong_place(destination, how)
    reason = (
        "opposite side of the street from the primary entrance"
        if how == "opposite_side"
        else how
    )
    return {
        "destination": destination.name,
        "endpoint": {"lon": round(lon, 7), "lat": round(lat, 7)},
        "reason": reason,
    }


def build() -> dict[str, dict[str, object]]:
    by_key = {d.key: d for d in load_destinations()}
    hotspots = {key: _entry(by_key[key], label) for key, label in RECURRING_HOTSPOTS.items()}
    regressions = {key: _entry(by_key[key], how) for key, how in REGRESSIONS.items()}

    def fixture(description: str, entries: dict[str, dict[str, object]]) -> dict[str, object]:
        return {
            "format": 1,
            "description": description,
            "routes": {str(destination_id(key)): entries[key] for key in sorted(entries)},
        }

    return {
        "sim-nav-2026.44.0.json": fixture(
            "Simulated routing of build 2026.44.0: the three recurring hotspots.", hotspots
        ),
        "sim-nav-2026.48.2.json": fixture(
            "Simulated routing of candidate build 2026.48.2: the hotspots plus regressions at "
            "Kaiser Geary (private car park) and CPMC Van Ness (opposite side of the street).",
            hotspots | regressions,
        ),
        "sim-nav-2026.50.0.json": fixture(
            "Hypothetical fix build 2026.50.0 (not simulated): both 2026.48.2 regressions and "
            "the Chinese Hospital hotspot fixed.",
            {k: v for k, v in hotspots.items() if k not in FIXED_IN_2026_50},
        ),
    }


def render(body: dict[str, object]) -> str:
    return json.dumps(body, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def main() -> int:
    FIXTURE_DIR.mkdir(parents=True, exist_ok=True)
    for name, body in build().items():
        (FIXTURE_DIR / name).write_text(render(body), encoding="utf-8")
        print(f"wrote {FIXTURE_DIR / name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
