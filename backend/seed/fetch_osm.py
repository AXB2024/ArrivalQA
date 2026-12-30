"""Fetch San Francisco hospitals and what surrounds them from the OpenStreetMap Overpass API.

Run once by hand; the result is the input for `seed.build_destinations`:

    docker compose exec backend python -m seed.fetch_osm

Data © OpenStreetMap contributors, available under the Open Database License (ODbL).
"""

import json
import sys
from pathlib import Path

import httpx

OVERPASS_URL = "https://overpass-api.de/api/interpreter"
RAW_PATH = Path(__file__).parent / "data" / "osm_hospitals_raw.json"

# south, west, north, east: the city of San Francisco without the Farallon Islands.
SF_BBOX = "37.703,-122.517,37.833,-122.355"

# "around" measures from a hospital's outline, even for doors inside it. Entrances get 100 m
# because San Francisco General's main door is 86 m inside its campus boundary.
QUERY = f"""
[out:json][timeout:120][bbox:{SF_BBOX}];
nwr["amenity"="hospital"]->.hospitals;
.hospitals out tags geom;
(
  node(around.hospitals:100)["entrance"];
  node(around.hospitals:60)["amenity"="parking_entrance"];
  node(around.hospitals:60)["emergency"="emergency_ward_entrance"];
)->.entrances;
.entrances out body;
way(around.hospitals:60)["amenity"="parking"];
out tags geom;
way(around.hospitals:30)["highway"~"^(primary|secondary|tertiary|residential|unclassified|living_street|service)$"];
out tags geom;
"""


def main() -> int:
    response = httpx.post(
        OVERPASS_URL,
        data={"data": QUERY},
        # Overpass asks clients to identify themselves; a generic name, no personal details.
        headers={"User-Agent": "arrival-qa-seed/0.1"},
        timeout=180,
    )
    if response.status_code != 200:
        print(f"Overpass returned HTTP {response.status_code}", file=sys.stderr)
        return 1
    payload = response.json()
    RAW_PATH.parent.mkdir(parents=True, exist_ok=True)
    RAW_PATH.write_text(json.dumps(payload, indent=1, sort_keys=True) + "\n")
    print(f"{len(payload.get('elements', []))} elements written to {RAW_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
