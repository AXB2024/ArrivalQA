import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends

from app.api.deps import CurrentUser, DbSession, require_roles
from app.core.enums import (
    FailureAttribution,
    FailureCategory,
    SimulationLabel,
    UserRole,
    ValidationOutcome,
    ValidationSubject,
)
from app.core.pagination import Page, PageParams, page_params
from app.modules.users.models import User
from app.modules.validation import detection, service
from app.modules.validation.engine import Reason
from app.modules.validation.repository import ValidationFilters
from app.modules.validation.schemas import (
    SimulationAgreementOut,
    ThresholdsOut,
    TripValidationRun,
    ValidationListItem,
    ValidationOut,
)
from app.modules.validation.thresholds import DEFAULT_THRESHOLDS, ValidationThresholds

router = APIRouter(tags=["arrival validation"])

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


@router.get(
    "/trips/{trip_id}/validation",
    response_model=ValidationOut,
    summary="The trip's current arrival verdict, with its explanation and measurements",
    responses={401: {"description": "Not authenticated"}, 404: {"description": "Not found"}},
)
def get_trip_validation(trip_id: uuid.UUID, db: DbSession, viewer: CurrentUser) -> ValidationOut:
    return service.get_trip_validation(db, viewer, trip_id)


@router.post(
    "/trips/{trip_id}/validation",
    response_model=TripValidationRun,
    summary="Validate the trip again, optionally with other thresholds (engineers)",
    description=(
        "Omitted thresholds take their defaults (see `GET /validations/thresholds`). The "
        "result becomes the trip's current verdict. Repeating a run returns the stored "
        "verdict, unless the engine version or the destination data has changed since. Only "
        "default-threshold runs open auto-detected incidents."
    ),
    responses=_AUTH | {404: {"description": "Not found"}},
)
def revalidate_trip(
    trip_id: uuid.UUID,
    db: DbSession,
    engineer: Engineer,
    thresholds: Annotated[ValidationThresholds | None, Body()] = None,
) -> TripValidationRun:
    return detection.revalidate_trip(db, engineer, trip_id, thresholds or DEFAULT_THRESHOLDS)


@router.get(
    "/validations/thresholds",
    response_model=ThresholdsOut,
    summary="The engine version and its default thresholds",
    responses={401: {"description": "Not authenticated"}},
)
def get_thresholds(_: CurrentUser) -> ThresholdsOut:
    return service.default_thresholds()


@router.get(
    "/validations/simulation-agreement",
    response_model=SimulationAgreementOut,
    summary="Default-threshold verdicts compared with the simulator's ground-truth labels",
    responses=_AUTH,
)
def get_simulation_agreement(db: DbSession, _: Staff) -> SimulationAgreementOut:
    return service.simulation_agreement(db)


def validation_filters(
    outcome: ValidationOutcome | None = None,
    reason_code: Reason | None = None,
    subject_type: ValidationSubject | None = None,
    destination_id: uuid.UUID | None = None,
    attribution: FailureAttribution | None = None,
    inferred_category: FailureCategory | None = None,
    is_simulated: bool | None = None,
    simulation_label: SimulationLabel | None = None,
) -> ValidationFilters:
    return ValidationFilters(
        outcome=outcome,
        reason_code=None if reason_code is None else reason_code.value,
        subject_type=subject_type,
        destination_id=destination_id,
        attribution=attribution,
        inferred_category=inferred_category,
        is_simulated=is_simulated,
        simulation_label=simulation_label,
    )


@router.get(
    "/validations",
    response_model=Page[ValidationListItem],
    summary="Current verdicts, newest first (engineers and managers)",
    responses=_AUTH,
)
def list_validations(
    db: DbSession,
    _: Staff,
    params: Annotated[PageParams, Depends(page_params)],
    filters: Annotated[ValidationFilters, Depends(validation_filters)],
) -> Page[ValidationListItem]:
    return service.list_validations(db, filters, params)


@router.get(
    "/validations/{validation_id}",
    response_model=ValidationOut,
    summary="One stored verdict, current or not (engineers and managers)",
    responses=_AUTH | {404: {"description": "Not found"}},
)
def get_validation(validation_id: uuid.UUID, db: DbSession, _: Staff) -> ValidationOut:
    return service.get_validation(db, validation_id)
