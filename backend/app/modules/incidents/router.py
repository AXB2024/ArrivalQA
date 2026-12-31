import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Query, Response, status
from pydantic import AwareDatetime

from app.api.deps import CurrentUser, DbSession, require_roles
from app.core.enums import FailureCategory, IncidentSource, IncidentStatus, UserRole
from app.core.pagination import Page, PageParams, page_params
from app.modules.incidents import service
from app.modules.incidents.repository import IncidentFilters
from app.modules.incidents.schemas import (
    IncidentCreate,
    IncidentDetailOut,
    IncidentOut,
    IncidentUpdate,
)
from app.modules.users.models import User

router = APIRouter(prefix="/incidents", tags=["incidents"])

OwnerOnly = Annotated[User, Depends(require_roles(UserRole.VEHICLE_OWNER))]
Engineer = Annotated[
    User, Depends(require_roles(UserRole.NAVIGATION_ENGINEER, UserRole.QA_ENGINEER))
]

_AUTH: dict[int | str, dict[str, Any]] = {
    401: {"description": "Not authenticated"},
    403: {"description": "Role not allowed"},
}


@router.post(
    "",
    response_model=IncidentDetailOut,
    status_code=status.HTTP_201_CREATED,
    summary="Report a navigation incident for your vehicle (vehicle owners)",
    description=(
        "The report is validated by the arrival engine straight away; its verdict is in "
        "`validation`. Send an `Idempotency-Key` header to make retries safe: the same key "
        "and body return the stored report with 200, the same key with a different body "
        "returns 409 `IDEMPOTENCY_KEY_REUSED`."
    ),
    responses=_AUTH
    | {
        200: {"model": IncidentDetailOut, "description": "Replayed request; nothing changed"},
        404: {"description": "Vehicle or trip not found"},
        409: {"description": "Idempotency-Key reused with a different body"},
        422: {"description": "Invalid report or unknown destination"},
    },
)
def report_incident(
    payload: IncidentCreate,
    db: DbSession,
    owner: OwnerOnly,
    response: Response,
    idempotency_key: Annotated[
        str | None,
        Header(min_length=1, max_length=100, pattern=r"^[\x21-\x7e]+$"),
    ] = None,
) -> IncidentDetailOut:
    incident, created = service.report_incident(db, owner, payload, idempotency_key)
    if not created:
        response.status_code = status.HTTP_200_OK
    return incident


def incident_filters(
    status: IncidentStatus | None = None,
    category: FailureCategory | None = None,
    source: IncidentSource | None = None,
    destination_id: uuid.UUID | None = None,
    vehicle_id: uuid.UUID | None = None,
    trip_id: uuid.UUID | None = None,
    software_version: Annotated[str | None, Query(max_length=32)] = None,
    assigned_to: uuid.UUID | None = None,
    is_simulated: bool | None = None,
    occurred_from: Annotated[
        AwareDatetime | None, Query(description="Incidents at or after this time")
    ] = None,
    occurred_to: Annotated[
        AwareDatetime | None, Query(description="Incidents before this time")
    ] = None,
) -> IncidentFilters:
    return IncidentFilters(
        status=status,
        category=category,
        source=source,
        destination_id=destination_id,
        vehicle_id=vehicle_id,
        trip_id=trip_id,
        software_version=software_version,
        assigned_to=assigned_to,
        is_simulated=is_simulated,
        occurred_from=occurred_from,
        occurred_to=occurred_to,
    )


@router.get(
    "",
    response_model=Page[IncidentOut],
    summary="List incidents, newest first",
    description=(
        "Owners see the incidents they reported and those detected automatically on their own "
        "vehicles; engineers and managers see all."
    ),
    responses={401: {"description": "Not authenticated"}},
)
def list_incidents(
    db: DbSession,
    viewer: CurrentUser,
    params: Annotated[PageParams, Depends(page_params)],
    filters: Annotated[IncidentFilters, Depends(incident_filters)],
) -> Page[IncidentOut]:
    return service.list_incidents(db, viewer, filters, params)


@router.get(
    "/{incident_id}",
    response_model=IncidentDetailOut,
    summary="An incident with its status history and validation verdicts",
    responses={401: {"description": "Not authenticated"}, 404: {"description": "Not found"}},
)
def get_incident(incident_id: uuid.UUID, db: DbSession, viewer: CurrentUser) -> IncidentDetailOut:
    return service.get_incident(db, viewer, incident_id)


@router.patch(
    "/{incident_id}",
    response_model=IncidentDetailOut,
    summary="Change status, assignee or resolution (navigation and QA engineers)",
    description=(
        "Send the `lock_version` you read; if someone changed the incident since, the "
        "answer is 409 `INCIDENT_VERSION_CONFLICT`. Allowed moves: reported → under "
        "investigation or resolved; under investigation → confirmed or resolved; confirmed "
        "→ pending validation, under investigation or resolved; pending validation → "
        "resolved or under investigation; resolved → under investigation (reopen). "
        "Resolving needs a `resolution_reason`, and `fixed` only from pending validation."
    ),
    responses=_AUTH
    | {
        404: {"description": "Not found"},
        409: {"description": "Stale lock_version or a status move that isn't allowed"},
        422: {"description": "Invalid change"},
    },
)
def update_incident(
    incident_id: uuid.UUID, payload: IncidentUpdate, db: DbSession, engineer: Engineer
) -> IncidentDetailOut:
    return service.update_incident(db, engineer, incident_id, payload)
