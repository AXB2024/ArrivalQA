import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from pydantic import AwareDatetime

from app.api.deps import CurrentUser, DbSession
from app.core.enums import SimulationLabel, TripStatus
from app.core.pagination import Page, PageParams, page_params
from app.modules.trips import service
from app.modules.trips.repository import TripFilters
from app.modules.trips.schemas import TripDetailOut, TripOut, TripTrackOut

router = APIRouter(prefix="/trips", tags=["trips"])

_ERRORS: dict[int | str, dict[str, Any]] = {
    401: {"description": "Not authenticated"},
    404: {"description": "Not found"},
}


def trip_filters(
    vehicle_id: uuid.UUID | None = None,
    software_version: Annotated[str | None, Query(max_length=32)] = None,
    destination_id: uuid.UUID | None = None,
    status: TripStatus | None = None,
    is_simulated: bool | None = None,
    simulation_label: SimulationLabel | None = None,
    started_from: Annotated[
        AwareDatetime | None, Query(description="Trips that started at or after this time")
    ] = None,
    started_to: Annotated[
        AwareDatetime | None, Query(description="Trips that started before this time")
    ] = None,
) -> TripFilters:
    return TripFilters(
        vehicle_id=vehicle_id,
        software_version=software_version,
        destination_id=destination_id,
        status=status,
        is_simulated=is_simulated,
        simulation_label=simulation_label,
        started_from=started_from,
        started_to=started_to,
    )


@router.get(
    "",
    response_model=Page[TripOut],
    summary="List trips, newest first (owners see only their own vehicles' trips)",
    responses={401: {"description": "Not authenticated"}},
)
def list_trips(
    db: DbSession,
    viewer: CurrentUser,
    params: Annotated[PageParams, Depends(page_params)],
    filters: Annotated[TripFilters, Depends(trip_filters)],
) -> Page[TripOut]:
    return service.list_trips(db, viewer, filters, params)


@router.get(
    "/{trip_id}",
    response_model=TripDetailOut,
    summary="Trip metadata, coordinates and software version",
    responses=_ERRORS,
)
def get_trip(trip_id: uuid.UUID, db: DbSession, viewer: CurrentUser) -> TripDetailOut:
    return service.get_trip(db, viewer, trip_id)


@router.get(
    "/{trip_id}/track",
    response_model=TripTrackOut,
    summary="The trip's GPS track as a GeoJSON FeatureCollection",
    responses=_ERRORS,
)
def get_track(trip_id: uuid.UUID, db: DbSession, viewer: CurrentUser) -> TripTrackOut:
    return service.get_track(db, viewer, trip_id)
