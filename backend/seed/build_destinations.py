"""Build `seed/data/destinations.geojson` from the saved Overpass response.

The curation below picks, for each hospital, which OpenStreetMap entrances and car parks
become arrival points, what kind each one is, which one is primary, and which are known
wrong places to stop (staff-only or private). Everything else is computed, so rebuilding
from the same raw file gives the same output:

    docker compose exec backend python -m seed.build_destinations

Points taken from OSM elements are `osm_verified`. Where OSM maps no entrance at all, an
approximate main entrance is placed at the footprint corner nearest the street in the
hospital's address and marked `manually_curated`, with "(approximate)" in its label.
"""

import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.core.enums import ArrivalPointKind, DataSource, DestinationCategory
from seed.fetch_osm import RAW_PATH

OUTPUT_PATH = Path(__file__).parent / "data" / "destinations.geojson"
OSM_ATTRIBUTION = "© OpenStreetMap contributors, ODbL"
MANUAL_ATTRIBUTION = "; approximate points placed by Arrival QA from OSM footprints"

K = ArrivalPointKind


@dataclass(frozen=True)
class PointSpec:
    kind: ArrivalPointKind
    node: int | None = None  # OSM entrance / parking_entrance node
    parking_way: int | None = None  # OSM car park; the point is its centroid
    near_street: str | None = None  # approximate: footprint corner nearest this street
    primary: bool = False
    acceptable: bool = True


CURATION: dict[int, list[PointSpec]] = {
    # San Francisco General Hospital: no entrances mapped in OSM.
    24446045: [
        PointSpec(K.MAIN_ENTRANCE, near_street="Potrero Avenue", primary=True),
        PointSpec(K.PARKING_LOT, parking_way=242749095),
        PointSpec(K.PARKING_LOT, parking_way=1292693467),
    ],
    # CPMC Davies Campus
    112073351: [
        PointSpec(K.MAIN_ENTRANCE, node=358804582, primary=True),
        PointSpec(K.PARKING_LOT, parking_way=451613589, acceptable=False),
        PointSpec(K.PARKING_LOT, parking_way=160699007, acceptable=False),
    ],
    # Saint Mary's Medical Center
    160702015: [
        PointSpec(K.MAIN_ENTRANCE, node=12602204360, primary=True),
        PointSpec(K.SIDE_ENTRANCE, node=12602218551),
        PointSpec(K.SIDE_ENTRANCE, node=12602204371),
        PointSpec(K.PARKING_ENTRANCE, node=12888071539),
        PointSpec(K.PARKING_LOT, parking_way=1162792795),
        PointSpec(K.SIDE_ENTRANCE, node=12338335622, acceptable=False),
    ],
    # Chinese Hospital: no entrances mapped in OSM.
    160703804: [
        PointSpec(K.MAIN_ENTRANCE, near_street="Jackson Street", primary=True),
        PointSpec(K.PARKING_LOT, parking_way=260916204),
        PointSpec(K.PARKING_LOT, parking_way=1395040476, acceptable=False),
    ],
    # California Pacific Medical Center (Pacific Heights, 2333 Buchanan Street)
    160705973: [
        PointSpec(K.MAIN_ENTRANCE, node=12352192177, primary=True),
        PointSpec(K.SIDE_ENTRANCE, node=10735499329),
        PointSpec(K.SIDE_ENTRANCE, node=12352192195),
        PointSpec(K.PARKING_ENTRANCE, node=10720135673),
        PointSpec(K.PARKING_LOT, parking_way=26765512),
        PointSpec(K.LOADING_DOCK, node=12178874451, acceptable=False),
        PointSpec(K.SIDE_ENTRANCE, node=12352192192, acceptable=False),
    ],
    # CPMC Mission Bernal Campus: the emergency entrance is the only public door mapped.
    160709337: [
        PointSpec(K.EMERGENCY_ENTRANCE, node=4119631109, primary=True),
        PointSpec(K.PARKING_ENTRANCE, node=11455312771),
        PointSpec(K.PARKING_LOT, parking_way=539370945),
        PointSpec(K.SIDE_ENTRANCE, node=13714884717, acceptable=False),
    ],
    # Saint Francis Memorial Hospital: no entrances mapped in OSM.
    160710807: [
        PointSpec(K.MAIN_ENTRANCE, near_street="Hyde Street", primary=True),
        PointSpec(K.PARKING_ENTRANCE, node=12471295538),
        PointSpec(K.PARKING_LOT, parking_way=259922708),
        PointSpec(K.PARKING_LOT, parking_way=436474249, acceptable=False),
    ],
    # Kaiser Permanente Medical Center, Geary Campus
    160833245: [
        PointSpec(K.MAIN_ENTRANCE, node=12405769870, primary=True),
        PointSpec(K.SIDE_ENTRANCE, node=12405725378),
        PointSpec(K.SIDE_ENTRANCE, node=12405769821),
        PointSpec(K.PARKING_ENTRANCE, node=10832058955),
        PointSpec(K.PARKING_LOT, parking_way=1341114701),
        PointSpec(K.PARKING_LOT, parking_way=1341114697, acceptable=False),
    ],
    # UCSF Mount Zion Campus
    160833250: [
        PointSpec(K.MAIN_ENTRANCE, node=14269335120, primary=True),
        PointSpec(K.EMERGENCY_ENTRANCE, node=12405811902),
        PointSpec(K.SIDE_ENTRANCE, node=12405811919),
        PointSpec(K.PARKING_ENTRANCE, node=65314594),
        PointSpec(K.PARKING_LOT, parking_way=36950194),
        PointSpec(K.SIDE_ENTRANCE, node=7275860186, acceptable=False),
    ],
    # Laguna Honda Hospital and Rehabilitation Center
    160835902: [
        PointSpec(K.MAIN_ENTRANCE, node=5321969168, primary=True),
        PointSpec(K.PARKING_LOT, parking_way=360070874),
        PointSpec(K.PARKING_LOT, parking_way=360070873, acceptable=False),
    ],
    # CPMC Van Ness Campus
    288533921: [
        PointSpec(K.MAIN_ENTRANCE, node=10935261536, primary=True),
        PointSpec(K.MAIN_ENTRANCE, node=10167005342),
        PointSpec(K.EMERGENCY_ENTRANCE, node=2920899617),
        PointSpec(K.PARKING_ENTRANCE, node=8602603647),
        PointSpec(K.PARKING_ENTRANCE, node=12452629499),
    ],
    # UCSF Medical Center at Mission Bay
    580277612: [
        PointSpec(K.MAIN_ENTRANCE, node=3584470229, primary=True),
        PointSpec(K.SIDE_ENTRANCE, node=3584470235),
        PointSpec(K.PARKING_ENTRANCE, node=6760321345),
        PointSpec(K.PARKING_LOT, parking_way=142843006),
    ],
}

KIND_LABELS = {
    K.MAIN_ENTRANCE: "Main entrance",
    K.EMERGENCY_ENTRANCE: "Emergency entrance",
    K.DROP_OFF: "Drop-off",
    K.PARKING_ENTRANCE: "Parking entrance",
    K.PARKING_LOT: "Parking",
    K.SIDE_ENTRANCE: "Side entrance",
    K.LOADING_DOCK: "Service door",
}
# How close counts as "arrived here", by kind. Car parks are big; curbside doors are not.
RADIUS_BY_KIND = {
    K.MAIN_ENTRANCE: 25.0,
    K.EMERGENCY_ENTRANCE: 25.0,
    K.DROP_OFF: 20.0,
    K.PARKING_ENTRANCE: 25.0,
    K.PARKING_LOT: 60.0,
    K.SIDE_ENTRANCE: 20.0,
    K.LOADING_DOCK: 15.0,
}
# Kinds where a driver stops at the curb, so the street in front matters (side of road).
CURBSIDE_KINDS = {K.MAIN_ENTRANCE, K.EMERGENCY_ENTRANCE, K.DROP_OFF}
FRONTAGE_HALF_LENGTH_M = 40.0
FRONTAGE_MAX_DISTANCE_M = 60.0
STREET_HIGHWAYS = {"primary", "secondary", "tertiary", "residential", "unclassified",
                   "living_street"}

LonLat = tuple[float, float]


# --- small planar geometry in a local metric frame --------------------------------------
# Equirectangular projection around each hospital: accurate to centimetres over the few
# hundred metres involved, and needs no GIS library.


class LocalFrame:
    def __init__(self, origin: LonLat) -> None:
        self.lon0, self.lat0 = origin
        self.m_per_deg_lat = 111_320.0
        self.m_per_deg_lon = 111_320.0 * math.cos(math.radians(self.lat0))

    def to_xy(self, p: LonLat) -> tuple[float, float]:
        return ((p[0] - self.lon0) * self.m_per_deg_lon, (p[1] - self.lat0) * self.m_per_deg_lat)

    def to_lonlat(self, x: float, y: float) -> LonLat:
        return (self.lon0 + x / self.m_per_deg_lon, self.lat0 + y / self.m_per_deg_lat)


def _distance_m(frame: LocalFrame, a: LonLat, b: LonLat) -> float:
    (ax, ay), (bx, by) = frame.to_xy(a), frame.to_xy(b)
    return math.hypot(ax - bx, ay - by)


def _project_on_polyline(
    frame: LocalFrame, point: LonLat, line: list[LonLat]
) -> tuple[float, float]:
    """(distance from point to line, arc position of the closest point along the line)."""
    px, py = frame.to_xy(point)
    best = (math.inf, 0.0)
    travelled = 0.0
    for a, b in zip(line, line[1:], strict=False):
        (ax, ay), (bx, by) = frame.to_xy(a), frame.to_xy(b)
        dx, dy = bx - ax, by - ay
        length = math.hypot(dx, dy)
        along = 0.0 if length == 0 else ((px - ax) * dx + (py - ay) * dy) / length**2
        t = max(0.0, min(1.0, along))
        cx, cy = ax + t * dx, ay + t * dy
        distance = math.hypot(px - cx, py - cy)
        if distance < best[0]:
            best = (distance, travelled + t * length)
        travelled += length
    return best


def _sub_polyline(frame: LocalFrame, line: list[LonLat], start: float, end: float) -> list[LonLat]:
    """The part of `line` between two arc positions (metres from its first vertex)."""
    xy = [frame.to_xy(p) for p in line]
    out: list[tuple[float, float]] = []
    travelled = 0.0
    for (ax, ay), (bx, by) in zip(xy, xy[1:], strict=False):
        length = math.hypot(bx - ax, by - ay)
        seg_start, seg_end = travelled, travelled + length
        if seg_end >= start and seg_start <= end and length > 0:
            t0 = max(0.0, (start - seg_start) / length)
            t1 = min(1.0, (end - seg_start) / length)
            p0 = (ax + t0 * (bx - ax), ay + t0 * (by - ay))
            p1 = (ax + t1 * (bx - ax), ay + t1 * (by - ay))
            if not out:
                out.append(p0)
            out.append(p1)
        travelled = seg_end
    return [tuple(round(c, 7) for c in frame.to_lonlat(x, y)) for x, y in out]  # type: ignore[misc]


def _centroid(ring: list[LonLat]) -> LonLat:
    """Area-weighted centroid of a simple polygon ring (falls back to the vertex mean)."""
    frame = LocalFrame(ring[0])
    xy = [frame.to_xy(p) for p in ring]
    area = cx = cy = 0.0
    for (x0, y0), (x1, y1) in zip(xy, xy[1:], strict=False):
        cross = x0 * y1 - x1 * y0
        area += cross
        cx += (x0 + x1) * cross
        cy += (y0 + y1) * cross
    if abs(area) < 1e-9:
        mean_x = sum(x for x, _ in xy) / len(xy)
        mean_y = sum(y for _, y in xy) / len(xy)
        return frame.to_lonlat(mean_x, mean_y)
    return frame.to_lonlat(cx / (3 * area), cy / (3 * area))


# --- building ---------------------------------------------------------------------------


def _ring(element: dict[str, Any]) -> list[LonLat]:
    return [(p["lon"], p["lat"]) for p in element.get("geometry", [])]


def _rounded(p: LonLat) -> list[float]:
    return [round(p[0], 7), round(p[1], 7)]


class Builder:
    def __init__(self, raw: dict[str, Any]) -> None:
        elements = raw["elements"]
        self.nodes = {e["id"]: e for e in elements if e["type"] == "node"}
        self.ways = {e["id"]: e for e in elements if e["type"] == "way"}
        self.streets = [
            e for e in elements
            if e["type"] == "way" and e.get("tags", {}).get("highway") in STREET_HIGHWAYS
            and "name" in e.get("tags", {})
        ]

    def nearest_street(
        self, frame: LocalFrame, point: LonLat, name: str | None = None
    ) -> tuple[dict[str, Any], float, float]:
        """(street way, distance to it, arc position on it), optionally only streets named
        `name`. A street is split into many OSM ways; the closest one wins."""
        best: tuple[dict[str, Any], float, float] | None = None
        for street in self.streets:
            if name is not None and street["tags"]["name"] != name:
                continue
            distance, position = _project_on_polyline(frame, point, _ring(street))
            if best is None or distance < best[1]:
                best = (street, distance, position)
        assert best is not None, "no named streets in the raw data"
        return best

    def chained(self, street: dict[str, Any], max_ways: int = 6) -> list[LonLat]:
        """The street's geometry joined end to end with same-named ways that share an end
        point, since OSM splits a street into separate ways at many intersections."""
        line = _ring(street)
        used = {street["id"]}
        same_name = [s for s in self.streets if s["tags"]["name"] == street["tags"]["name"]]
        for _ in range(max_ways):
            extended = False
            for other in same_name:
                if other["id"] in used:
                    continue
                geometry = _ring(other)
                if geometry[0] == line[-1]:
                    line = line + geometry[1:]
                elif geometry[-1] == line[-1]:
                    line = line + geometry[-2::-1]
                elif geometry[-1] == line[0]:
                    line = geometry[:-1] + line
                elif geometry[0] == line[0]:
                    line = geometry[:0:-1] + line
                else:
                    continue
                used.add(other["id"])
                extended = True
            if not extended:
                break
        return line

    def _point_location(self, spec: PointSpec, footprint: list[LonLat], frame: LocalFrame
                        ) -> tuple[LonLat, dict[str, Any], DataSource]:
        if spec.node is not None:
            node = self.nodes[spec.node]
            return (node["lon"], node["lat"]), node.get("tags", {}), DataSource.OSM_VERIFIED
        if spec.parking_way is not None:
            way = self.ways[spec.parking_way]
            return _centroid(_ring(way)), way.get("tags", {}), DataSource.OSM_VERIFIED
        assert spec.near_street is not None
        street_lines = [_ring(s) for s in self.streets if s["tags"]["name"] == spec.near_street]
        assert street_lines, f"street {spec.near_street!r} not in raw data"
        corner = min(
            footprint[:-1],
            key=lambda p: min(_project_on_polyline(frame, p, line)[0] for line in street_lines),
        )
        return corner, {}, DataSource.MANUALLY_CURATED

    def _label(self, spec: PointSpec, tags: dict[str, Any], street: str) -> str:
        if spec.kind == K.PARKING_LOT and "name" in tags:
            label = str(tags["name"])
        else:
            label = f"{KIND_LABELS[spec.kind]}, {street}"
        if spec.near_street is not None:
            label += " (approximate)"
        if not spec.acceptable:
            access = tags.get("access")
            label += f" (access: {access})" if access else " (not for visitors)"
        return label

    def destination(self, way_id: int, specs: list[PointSpec]) -> dict[str, Any]:
        hospital = self.ways[way_id]
        tags = hospital["tags"]
        footprint = _ring(hospital)
        assert footprint[0] == footprint[-1], f"way {way_id} footprint is not closed"
        location = _centroid(footprint)
        frame = LocalFrame(location)
        assert sum(spec.primary for spec in specs) == 1, f"way {way_id} needs one primary"

        points: list[dict[str, Any]] = []
        labels: set[str] = set()
        for spec in specs:
            position, point_tags, source = self._point_location(spec, footprint, frame)
            # An approximate point belongs to the street it was placed against.
            street, distance, _ = self.nearest_street(frame, position, spec.near_street)
            label = self._label(spec, point_tags, street["tags"]["name"])
            base, n = label, 2
            while label in labels:
                label, n = f"{base} {n}", n + 1
            labels.add(label)

            frontage = None
            curbside = spec.kind in CURBSIDE_KINDS and spec.acceptable
            if curbside and distance <= FRONTAGE_MAX_DISTANCE_M:
                line = self.chained(street)
                _, position_on = _project_on_polyline(frame, position, line)
                frontage = _sub_polyline(
                    frame,
                    line,
                    position_on - FRONTAGE_HALF_LENGTH_M,
                    position_on + FRONTAGE_HALF_LENGTH_M,
                )
            points.append({
                "label": label,
                "kind": spec.kind.value,
                "location": _rounded(position),
                "is_primary": spec.primary,
                "is_acceptable": spec.acceptable,
                "acceptance_radius_m": RADIUS_BY_KIND[spec.kind],
                "frontage_line": frontage,
                "data_source": source.value,
                "osm_node_id": spec.node,
            })

        street_address = " ".join(
            part for part in (tags.get("addr:housenumber"), tags.get("addr:street")) if part
        )
        manual = any(p["data_source"] == DataSource.MANUALLY_CURATED.value for p in points)
        return {
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": _rounded(location)},
            "properties": {
                "key": f"osm-way-{way_id}",
                "name": tags["name"],
                "category": DestinationCategory.HOSPITAL.value,
                "address": f"{street_address}, San Francisco, CA" if street_address
                else "San Francisco, CA",
                "osm_type": "way",
                "osm_id": way_id,
                "data_source": DataSource.OSM_VERIFIED.value,
                "source_attribution": OSM_ATTRIBUTION + (MANUAL_ATTRIBUTION if manual else ""),
                "footprint": {
                    "type": "MultiPolygon",
                    "coordinates": [[[_rounded(p) for p in footprint]]],
                },
                "arrival_points": points,
            },
        }


def build(raw: dict[str, Any]) -> dict[str, Any]:
    builder = Builder(raw)
    features = [builder.destination(way_id, specs) for way_id, specs in sorted(CURATION.items())]
    return {
        "type": "FeatureCollection",
        "attribution": OSM_ATTRIBUTION,
        "note": (
            "Geographic data from OpenStreetMap. Points with data_source manually_curated are "
            "approximations, not surveyed locations. Vehicle behaviour is simulated separately."
        ),
        "features": features,
    }


def main() -> int:
    collection = build(json.loads(RAW_PATH.read_text()))
    OUTPUT_PATH.write_text(json.dumps(collection, indent=1, ensure_ascii=False) + "\n")
    points = sum(len(f["properties"]["arrival_points"]) for f in collection["features"])
    print(f"{len(collection['features'])} destinations, {points} arrival points -> {OUTPUT_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
