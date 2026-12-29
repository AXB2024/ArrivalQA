import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Response, status

from app.api.deps import DbSession, require_roles
from app.core.enums import RoutingEngine, UserRole
from app.core.pagination import Page, PageParams, page_params
from app.modules.routing import service
from app.modules.routing.schemas import (
    ReplayOut,
    ReplayRequest,
    RouteComputationOut,
    RoutingConfigurationCreate,
    RoutingConfigurationOut,
)
from app.modules.users.models import User

router = APIRouter(tags=["routing"])

QaEngineer = Annotated[User, Depends(require_roles(UserRole.QA_ENGINEER))]
Engineer = Annotated[
    User, Depends(require_roles(UserRole.NAVIGATION_ENGINEER, UserRole.QA_ENGINEER))
]
Staff = Annotated[
    User,
    Depends(
        require_roles(
            UserRole.NAVIGATION_ENGINEER, UserRole.QA_ENGINEER, UserRole.ENGINEERING_MANAGER
        )
    ),
]

_AUTH: dict[int | str, dict[str, Any]] = {
    401: {"description": "Not authenticated"},
    403: {"description": "Role not allowed"},
}
_NOT_FOUND: dict[int | str, dict[str, Any]] = {404: {"description": "Not found"}}


@router.post(
    "/routing/configurations",
    response_model=RoutingConfigurationOut,
    status_code=status.HTTP_201_CREATED,
    summary="Create a versioned routing configuration (QA engineers)",
    description=(
        "Configurations are immutable: a change is a new version. A Valhalla configuration "
        "sets costing, costing options and a side-of-street preference; a fixture "
        "configuration names a file in the routing fixtures folder. The same request again "
        "returns the stored configuration with 200; a clash on name and version, or on "
        "identical routing settings, returns 409."
    ),
    responses=_AUTH
    | {
        200: {"model": RoutingConfigurationOut, "description": "Identical configuration exists"},
        409: {"description": "Name and version or routing settings already used"},
    },
)
def create_configuration(
    body: RoutingConfigurationCreate, db: DbSession, user: QaEngineer, response: Response
) -> RoutingConfigurationOut:
    config, created = service.create_config(db, user, body)
    if not created:
        response.status_code = status.HTTP_200_OK
    return config


@router.get(
    "/routing/configurations",
    response_model=Page[RoutingConfigurationOut],
    summary="Routing configurations by name and version (engineers and managers)",
    responses=_AUTH,
)
def list_configurations(
    db: DbSession,
    _: Staff,
    params: Annotated[PageParams, Depends(page_params)],
    engine: RoutingEngine | None = None,
) -> Page[RoutingConfigurationOut]:
    return service.list_configs(db, params, engine)


@router.get(
    "/routing/configurations/{configuration_id}",
    response_model=RoutingConfigurationOut,
    summary="One routing configuration",
    responses=_AUTH | _NOT_FOUND,
)
def get_configuration(
    configuration_id: uuid.UUID, db: DbSession, _: Staff
) -> RoutingConfigurationOut:
    return service.get_config(db, configuration_id)


@router.post(
    "/trips/{trip_id}/replays",
    response_model=ReplayOut,
    status_code=status.HTTP_201_CREATED,
    summary="Recompute a trip's route with a routing configuration (engineers)",
    description=(
        "Routes from the trip's stored origin to its requested point and judges where a car "
        "following the route would stop. This is a new computation, separate from the "
        "trip's recorded GPS track. An identical earlier computation is returned with 200 "
        "and `created: false`. When the routing engine is down the attempt is recorded and "
        "503 `ROUTING_ENGINE_UNAVAILABLE` is returned; an engine error returns 502."
    ),
    responses=_AUTH
    | _NOT_FOUND
    | {
        200: {"model": ReplayOut, "description": "Identical route already computed"},
        502: {"description": "Routing engine error"},
        503: {"description": "Routing engine unavailable"},
    },
)
def replay_trip(
    trip_id: uuid.UUID, body: ReplayRequest, db: DbSession, user: Engineer, response: Response
) -> ReplayOut:
    result = service.replay_trip(db, user, trip_id, body)
    if not result.created:
        response.status_code = status.HTTP_200_OK
    return result


@router.get(
    "/trips/{trip_id}/replays",
    response_model=Page[RouteComputationOut],
    summary="A trip's recomputed routes, newest first (engineers and managers)",
    responses=_AUTH | _NOT_FOUND,
)
def list_replays(
    trip_id: uuid.UUID,
    db: DbSession,
    user: Staff,
    params: Annotated[PageParams, Depends(page_params)],
) -> Page[RouteComputationOut]:
    return service.list_trip_replays(db, user, trip_id, params)


@router.get(
    "/route-computations/{computation_id}",
    response_model=RouteComputationOut,
    summary="One recomputed route with its geometry (engineers and managers)",
    responses=_AUTH | _NOT_FOUND,
)
def get_computation(
    computation_id: uuid.UUID, db: DbSession, _: Staff
) -> RouteComputationOut:
    return service.get_computation(db, computation_id)
