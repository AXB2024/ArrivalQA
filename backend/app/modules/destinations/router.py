import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.api.deps import CurrentUser, DbSession
from app.core.enums import DestinationCategory
from app.core.pagination import Page, PageParams, page_params
from app.modules.destinations import service
from app.modules.destinations.schemas import DestinationDetailOut, DestinationOut

router = APIRouter(prefix="/destinations", tags=["destinations"])


@router.get(
    "",
    response_model=Page[DestinationOut],
    summary="List destinations, by name",
    responses={401: {"description": "Not authenticated"}},
)
def list_destinations(
    db: DbSession,
    _: CurrentUser,
    params: Annotated[PageParams, Depends(page_params)],
    category: DestinationCategory | None = None,
    q: Annotated[
        str | None, Query(min_length=1, max_length=100, description="Name contains (any case)")
    ] = None,
) -> Page[DestinationOut]:
    return service.list_destinations(db, category=category, name_contains=q, params=params)


@router.get(
    "/{destination_id}",
    response_model=DestinationDetailOut,
    summary="A destination with its footprint and arrival points (GeoJSON geometries)",
    responses={401: {"description": "Not authenticated"}, 404: {"description": "Not found"}},
)
def get_destination(
    destination_id: uuid.UUID,
    db: DbSession,
    _: CurrentUser,
    include_inactive: Annotated[
        bool, Query(description="Also return deactivated arrival points")
    ] = False,
) -> DestinationDetailOut:
    return service.get_destination(db, destination_id, include_inactive=include_inactive)
