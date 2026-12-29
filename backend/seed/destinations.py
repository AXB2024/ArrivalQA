"""Load `seed/data/destinations.geojson` into the database. Safe to re-run.

    docker compose exec backend python -m seed.destinations

Each destination and arrival point gets a deterministic id (see `seed.ids`), so a re-run
updates rows in place. An arrival point that is no longer in the file is deactivated, not
deleted, because past validations may still refer to it (D-2.10).
"""

import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.database import get_session_factory
from app.core.enums import ArrivalPointKind, DataSource, DestinationCategory, OsmElementType
from app.core.geo import linestring_ewkt, point_ewkt
from app.db.columns import WGS84_SRID
from app.modules.destinations.models import Destination, DestinationArrivalPoint
from seed.ids import arrival_point_id, destination_id

DEFAULT_PATH = Path(__file__).parent / "data" / "destinations.geojson"

Position = tuple[float, float]


class ArrivalPointSeed(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str = Field(max_length=120)
    kind: ArrivalPointKind
    location: Position
    is_primary: bool
    is_acceptable: bool
    acceptance_radius_m: float | None = Field(default=None, gt=0, le=200)
    frontage_line: list[Position] | None = Field(default=None, min_length=2)
    data_source: DataSource
    osm_node_id: int | None = None


class FootprintSeed(BaseModel):
    type: str = Field(pattern="^MultiPolygon$")
    coordinates: list[list[list[Position]]]


class DestinationSeed(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str
    name: str = Field(max_length=200)
    category: DestinationCategory
    address: str
    osm_type: OsmElementType | None
    osm_id: int | None
    data_source: DataSource
    source_attribution: str
    footprint: FootprintSeed | None
    arrival_points: list[ArrivalPointSeed] = Field(min_length=1)


@dataclass(frozen=True)
class LoadedDestination:
    seed: DestinationSeed
    location: Position


def read_destinations(path: Path = DEFAULT_PATH) -> list[LoadedDestination]:
    collection = json.loads(path.read_text())
    loaded = []
    for feature in collection["features"]:
        seed = DestinationSeed.model_validate(feature["properties"])
        lon, lat = feature["geometry"]["coordinates"]
        if sum(point.is_primary for point in seed.arrival_points) != 1:
            raise ValueError(f"{seed.key}: exactly one primary arrival point is required")
        loaded.append(LoadedDestination(seed, (lon, lat)))
    return loaded


def _multipolygon_ewkt(footprint: FootprintSeed) -> str:
    polygons = ", ".join(
        "(" + ", ".join(
            "(" + ", ".join(f"{lon!r} {lat!r}" for lon, lat in ring) + ")" for ring in polygon
        ) + ")"
        for polygon in footprint.coordinates
    )
    return f"SRID={WGS84_SRID};MULTIPOLYGON({polygons})"


def _upsert(db: Session, model: type[Any], values: dict[str, Any]) -> None:
    statement = insert(model).values(**values)
    db.execute(
        statement.on_conflict_do_update(
            index_elements=[model.id],
            set_={key: statement.excluded[key] for key in values if key != "id"}
            | {"updated_at": func.now()},
        )
    )


def load_destinations(db: Session, destinations: list[LoadedDestination]) -> tuple[int, int]:
    """Upsert every destination and arrival point; returns (destinations, active points)."""
    point_count = 0
    for loaded in destinations:
        seed = loaded.seed
        dest_id = destination_id(seed.key)
        _upsert(db, Destination, {
            "id": dest_id,
            "name": seed.name,
            "category": seed.category,
            "address": seed.address,
            "location": point_ewkt(*loaded.location),
            "footprint": _multipolygon_ewkt(seed.footprint) if seed.footprint else None,
            "osm_type": seed.osm_type,
            "osm_id": seed.osm_id,
            "data_source": seed.data_source,
            "source_attribution": seed.source_attribution,
        })

        # Clear the primary flag first: moving "primary" from one point to another would
        # otherwise briefly break the one-primary-per-destination unique index.
        db.execute(
            update(DestinationArrivalPoint)
            .where(DestinationArrivalPoint.destination_id == dest_id)
            .values(is_primary=False)
        )
        point_ids = []
        for point in seed.arrival_points:
            point_id = arrival_point_id(seed.key, point.label)
            point_ids.append(point_id)
            _upsert(db, DestinationArrivalPoint, {
                "id": point_id,
                "destination_id": dest_id,
                "label": point.label,
                "kind": point.kind,
                "location": point_ewkt(*point.location),
                "is_primary": point.is_primary,
                "is_acceptable": point.is_acceptable,
                "acceptance_radius_m": point.acceptance_radius_m,
                "frontage_line": (
                    linestring_ewkt(point.frontage_line) if point.frontage_line else None
                ),
                "data_source": point.data_source,
                "osm_node_id": point.osm_node_id,
                "is_active": True,
            })
        point_count += len(point_ids)
        db.execute(
            update(DestinationArrivalPoint)
            .where(
                DestinationArrivalPoint.destination_id == dest_id,
                DestinationArrivalPoint.id.not_in(point_ids),
            )
            .values(is_active=False, updated_at=func.now())
        )
    return len(destinations), point_count


def main() -> int:
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_PATH
    destinations = read_destinations(path)
    with get_session_factory()() as db:
        dest_count, point_count = load_destinations(db, destinations)
        db.commit()
    print(f"Loaded {dest_count} destinations and {point_count} active arrival points.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
