import uuid
from dataclasses import replace

from sqlalchemy.orm import Session

from app.core.enums import UserRole
from app.core.errors import NotFoundError
from app.core.geo import Coordinate, coordinate_from_wkb
from app.core.geojson import LineStringGeometry, PointGeometry
from app.core.pagination import Page, PageParams
from app.modules.trips import repository
from app.modules.trips.repository import TripFilters, TripRow
from app.modules.trips.schemas import (
    TrackEventFeature,
    TrackEventProperties,
    TrackPathFeature,
    TrackPathProperties,
    TripDetailOut,
    TripOut,
    TripTrackOut,
)
from app.modules.users.models import User


def _required_point(value: Coordinate | None) -> Coordinate:
    assert value is not None  # NOT NULL column
    return value


def _fields(row: TripRow) -> dict[str, object]:
    trip = row.trip
    return {
        "id": trip.id,
        "external_trip_id": trip.external_trip_id,
        "vehicle_id": trip.vehicle_id,
        "anonymized_vehicle_id": row.anonymized_vehicle_id,
        "software_version": row.software_version,
        "origin": _required_point(coordinate_from_wkb(trip.origin)),
        "requested_destination_id": trip.requested_destination_id,
        "requested_destination_text": trip.requested_destination_text,
        "requested_point": _required_point(coordinate_from_wkb(trip.requested_point)),
        "planned_endpoint": coordinate_from_wkb(trip.planned_endpoint),
        "actual_arrival": coordinate_from_wkb(trip.actual_arrival),
        "arrival_accuracy_m": trip.arrival_accuracy_m,
        "started_at": trip.started_at,
        "ended_at": trip.ended_at,
        "status": trip.status,
        "is_simulated": trip.is_simulated,
        "simulation_label": trip.simulation_label,
        "created_at": trip.created_at,
    }


def _owner_scope(viewer: User) -> uuid.UUID | None:
    """Owners see only trips by their own vehicles; engineers and managers see every trip."""
    return viewer.id if viewer.role == UserRole.VEHICLE_OWNER else None


def list_trips(
    db: Session, viewer: User, filters: TripFilters, params: PageParams
) -> Page[TripOut]:
    scoped = replace(filters, owner_id=_owner_scope(viewer))
    rows, total = repository.list_trips(
        db, scoped, offset=params.offset, limit=params.page_size
    )
    return Page[TripOut](
        items=[TripOut.model_validate(_fields(row)) for row in rows],
        page=params.page,
        page_size=params.page_size,
        total=total,
    )


def visible_trip(db: Session, viewer: User, trip_id: uuid.UUID) -> TripRow:
    """Someone else's trip returns 404, not 403, so its existence isn't confirmed."""
    row = repository.get_trip(db, trip_id)
    owner = _owner_scope(viewer)
    if row is None or (owner is not None and row.vehicle_owner_id != owner):
        raise NotFoundError("Trip not found.", code="TRIP_NOT_FOUND")
    return row


def get_trip(db: Session, viewer: User, trip_id: uuid.UUID) -> TripDetailOut:
    row = visible_trip(db, viewer, trip_id)
    return TripDetailOut.model_validate(
        _fields(row) | {"event_count": repository.count_events(db, trip_id)}
    )


def get_track(db: Session, viewer: User, trip_id: uuid.UUID) -> TripTrackOut:
    visible_trip(db, viewer, trip_id)
    events = repository.list_events(db, trip_id)

    features: list[TrackPathFeature | TrackEventFeature] = []
    points: list[tuple[float, float]] = []
    event_features: list[TrackPathFeature | TrackEventFeature] = []
    for event in events:
        location = _required_point(coordinate_from_wkb(event.location))
        position = (location.lon, location.lat)
        points.append(position)
        event_features.append(
            TrackEventFeature(
                geometry=PointGeometry(coordinates=position),
                properties=TrackEventProperties(
                    sequence_no=event.sequence_no,
                    recorded_at=event.recorded_at,
                    event_type=event.event_type,
                    speed_mps=event.speed_mps,
                    heading_deg=event.heading_deg,
                    accuracy_m=event.accuracy_m,
                ),
            )
        )
    if len(points) >= 2:  # a GeoJSON LineString needs at least two positions
        features.append(
            TrackPathFeature(
                geometry=LineStringGeometry(coordinates=points),
                properties=TrackPathProperties(event_count=len(points)),
            )
        )
    features.extend(event_features)
    return TripTrackOut(trip_id=trip_id, features=features)
