"""Read access to destinations and their arrival points.

The seed files are the source of truth (D-4.13), so the API is read-only: editing a point
would silently change what past validations were checked against.
"""

import uuid

from sqlalchemy.orm import Session

from app.core.enums import DestinationCategory
from app.core.errors import NotFoundError
from app.core.geo import Coordinate, coordinate_from_wkb
from app.core.geojson import line_from_geojson, multipolygon_from_geojson
from app.core.pagination import Page, PageParams
from app.modules.destinations import repository
from app.modules.destinations.models import Destination
from app.modules.destinations.repository import ArrivalPointRow
from app.modules.destinations.schemas import ArrivalPointOut, DestinationDetailOut, DestinationOut


def _location(destination: Destination) -> Coordinate:
    location = coordinate_from_wkb(destination.location)
    assert location is not None  # NOT NULL column
    return location


def _fields(destination: Destination, active_points: int) -> dict[str, object]:
    return {
        "id": destination.id,
        "name": destination.name,
        "category": destination.category,
        "address": destination.address,
        "location": _location(destination),
        "data_source": destination.data_source,
        "source_attribution": destination.source_attribution,
        "osm_type": destination.osm_type,
        "osm_id": destination.osm_id,
        "active_arrival_point_count": active_points,
        "created_at": destination.created_at,
        "updated_at": destination.updated_at,
    }


def _point_out(row: ArrivalPointRow) -> ArrivalPointOut:
    point = row.point
    location = coordinate_from_wkb(point.location)
    assert location is not None
    return ArrivalPointOut(
        id=point.id,
        destination_id=point.destination_id,
        label=point.label,
        kind=point.kind,
        location=location,
        is_primary=point.is_primary,
        is_acceptable=point.is_acceptable,
        acceptance_radius_m=point.acceptance_radius_m,
        frontage_line=line_from_geojson(row.frontage_geojson),
        data_source=point.data_source,
        osm_node_id=point.osm_node_id,
        is_active=point.is_active,
    )


def list_destinations(
    db: Session,
    *,
    category: DestinationCategory | None,
    name_contains: str | None,
    params: PageParams,
) -> Page[DestinationOut]:
    rows, total = repository.list_destinations(
        db,
        category=category,
        name_contains=name_contains,
        offset=params.offset,
        limit=params.page_size,
    )
    return Page[DestinationOut](
        items=[
            DestinationOut.model_validate(_fields(row.destination, row.active_point_count))
            for row in rows
        ],
        page=params.page,
        page_size=params.page_size,
        total=total,
    )


def get_destination(
    db: Session, destination_id: uuid.UUID, *, include_inactive: bool
) -> DestinationDetailOut:
    found = repository.get_destination(db, destination_id)
    if found is None:
        raise NotFoundError("Destination not found.", code="DESTINATION_NOT_FOUND")
    destination, footprint = found
    points = repository.list_arrival_points(db, destination_id, include_inactive=include_inactive)
    active = sum(1 for row in points if row.point.is_active)
    return DestinationDetailOut.model_validate(
        _fields(destination, active)
        | {
            "footprint": multipolygon_from_geojson(footprint),
            "arrival_points": [_point_out(row) for row in points],
        }
    )
