import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, status

from app.api.deps import CurrentUser, DbSession, require_roles
from app.core.enums import UserRole, VehicleModel
from app.core.pagination import Page, PageParams, page_params
from app.modules.users.models import User
from app.modules.vehicles import service
from app.modules.vehicles.schemas import VehicleCreate, VehicleOut, VehicleUpdate

router = APIRouter(prefix="/vehicles", tags=["vehicles"])

OwnerOnly = Annotated[User, Depends(require_roles(UserRole.VEHICLE_OWNER))]

_AUTH_ERRORS: dict[int | str, dict[str, Any]] = {
    401: {"description": "Not authenticated"},
    403: {"description": "Role not allowed"},
}


@router.post(
    "",
    response_model=VehicleOut,
    status_code=status.HTTP_201_CREATED,
    summary="Register your vehicle (vehicle owners only)",
    responses=_AUTH_ERRORS | {409: {"description": "Vehicle already registered"}},
)
def register_vehicle(request: VehicleCreate, db: DbSession, owner: OwnerOnly) -> VehicleOut:
    return service.register_vehicle(db, owner, request)


@router.get(
    "",
    response_model=Page[VehicleOut],
    summary="List vehicles (owners see only their own)",
    responses={401: {"description": "Not authenticated"}},
)
def list_vehicles(
    db: DbSession,
    viewer: CurrentUser,
    params: Annotated[PageParams, Depends(page_params)],
    model: VehicleModel | None = None,
    software_version: Annotated[
        str | None, Query(max_length=32, description="Current software version")
    ] = None,
    is_simulated: bool | None = None,
) -> Page[VehicleOut]:
    return service.list_vehicles(
        db,
        viewer,
        model=model,
        software_version=software_version,
        is_simulated=is_simulated,
        params=params,
    )


@router.get(
    "/{vehicle_id}",
    response_model=VehicleOut,
    summary="Get a vehicle (owners: only their own)",
    responses={401: {"description": "Not authenticated"}, 404: {"description": "Not found"}},
)
def get_vehicle(vehicle_id: uuid.UUID, db: DbSession, viewer: CurrentUser) -> VehicleOut:
    return service.get_vehicle_visible_to(db, viewer, vehicle_id)


@router.patch(
    "/{vehicle_id}",
    response_model=VehicleOut,
    summary="Update your vehicle's model or software version (owners only)",
    responses=_AUTH_ERRORS | {404: {"description": "Not found"}},
)
def update_vehicle(
    vehicle_id: uuid.UUID, request: VehicleUpdate, db: DbSession, owner: OwnerOnly
) -> VehicleOut:
    return service.update_vehicle(db, owner, vehicle_id, request)
