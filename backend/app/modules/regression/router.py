import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, status

from app.api.deps import DbSession, require_roles
from app.core.enums import RegressionChange, UserRole
from app.core.pagination import Page, PageParams, page_params
from app.modules.regression import service
from app.modules.regression.schemas import (
    ComparisonOut,
    RegressionRunCreate,
    RegressionRunOut,
    RegressionTestCreate,
    RegressionTestDetailOut,
    RegressionTestOut,
    RegressionTestUpdate,
)
from app.modules.users.models import User

router = APIRouter(prefix="/regression", tags=["regression"])

QaEngineer = Annotated[User, Depends(require_roles(UserRole.QA_ENGINEER))]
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
    "/tests",
    response_model=RegressionTestDetailOut,
    status_code=status.HTTP_201_CREATED,
    summary="Create a navigation test case, optionally from an incident (QA engineers)",
    description=(
        "From an incident, the destination and origin default to the incident's destination "
        "and its trip's origin. The test routes to the destination's primary arrival point "
        "and freezes the destination's active arrival points and the thresholds, so later "
        "data changes don't change what it checks."
    ),
    responses=_AUTH | {409: {"description": "Name already used"}},
)
def create_test(
    body: RegressionTestCreate, db: DbSession, user: QaEngineer
) -> RegressionTestDetailOut:
    return service.create_test(db, user, body)


@router.get(
    "/tests",
    response_model=Page[RegressionTestOut],
    summary="Regression tests by name (engineers and managers)",
    responses=_AUTH,
)
def list_tests(
    db: DbSession,
    _: Staff,
    params: Annotated[PageParams, Depends(page_params)],
    destination_id: uuid.UUID | None = None,
    incident_id: uuid.UUID | None = None,
    is_active: bool | None = None,
) -> Page[RegressionTestOut]:
    return service.list_tests(
        db, params, destination_id=destination_id, incident_id=incident_id, is_active=is_active
    )


@router.get(
    "/tests/{test_id}",
    response_model=RegressionTestDetailOut,
    summary="One regression test with its frozen arrival points",
    responses=_AUTH | _NOT_FOUND,
)
def get_test(test_id: uuid.UUID, db: DbSession, _: Staff) -> RegressionTestDetailOut:
    return service.get_test(db, test_id)


@router.patch(
    "/tests/{test_id}",
    response_model=RegressionTestDetailOut,
    summary="Retire or reactivate a regression test (QA engineers)",
    responses=_AUTH | _NOT_FOUND,
)
def update_test(
    test_id: uuid.UUID, body: RegressionTestUpdate, db: DbSession, _: QaEngineer
) -> RegressionTestDetailOut:
    return service.update_test(db, test_id, body)


@router.post(
    "/runs",
    response_model=RegressionRunOut,
    status_code=status.HTTP_201_CREATED,
    summary="Run tests with a baseline and a candidate configuration (QA engineers)",
    description=(
        "Routes every chosen test (default: all active) with both configurations and judges "
        "each route's modelled stop. Runs synchronously. If the routing engine is down or "
        "fails, a failed run is recorded without partial results and 503 or 502 is returned."
    ),
    responses=_AUTH
    | {502: {"description": "Routing engine error"}, 503: {"description": "Engine unavailable"}},
)
def execute_run(body: RegressionRunCreate, db: DbSession, user: QaEngineer) -> RegressionRunOut:
    return service.execute_run(db, user, body)


@router.get(
    "/runs",
    response_model=Page[RegressionRunOut],
    summary="Regression runs, newest first (engineers and managers)",
    responses=_AUTH,
)
def list_runs(
    db: DbSession, _: Staff, params: Annotated[PageParams, Depends(page_params)]
) -> Page[RegressionRunOut]:
    return service.list_runs(db, params)


@router.get(
    "/runs/{run_id}",
    response_model=RegressionRunOut,
    summary="One regression run with its summary",
    responses=_AUTH | _NOT_FOUND,
)
def get_run(run_id: uuid.UUID, db: DbSession, _: Staff) -> RegressionRunOut:
    return service.get_run(db, run_id)


@router.get(
    "/runs/{run_id}/comparisons",
    response_model=Page[ComparisonOut],
    summary="Baseline and candidate results per test, new failures first",
    responses=_AUTH | _NOT_FOUND,
)
def list_comparisons(
    run_id: uuid.UUID,
    db: DbSession,
    _: Staff,
    params: Annotated[PageParams, Depends(page_params)],
    change: RegressionChange | None = None,
) -> Page[ComparisonOut]:
    return service.list_comparisons(db, run_id, params, change)
