from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import AwareDatetime

from app.api.deps import DbSession, require_roles
from app.core.enums import UserRole
from app.modules.analytics import service
from app.modules.analytics.repository import OverviewFilters
from app.modules.analytics.schemas import OverviewOut
from app.modules.users.models import User

router = APIRouter(prefix="/analytics", tags=["analytics"])

Staff = Annotated[
    User,
    Depends(
        require_roles(
            UserRole.NAVIGATION_ENGINEER, UserRole.QA_ENGINEER, UserRole.ENGINEERING_MANAGER
        )
    ),
]


@router.get(
    "/overview",
    response_model=OverviewOut,
    summary="Navigation reliability metrics (engineers and managers)",
    description=(
        "Completed trips by verdict, the failure rate with its denominator, incidents by "
        "status, and the same trip counts per software version. Trips are counted by their "
        "default-threshold verdict from the current engine version, so re-running a trip "
        "with other thresholds doesn't change the metrics. The period filters trips by "
        "start time and incidents by when they occurred. Recurring failure clusters come "
        "from `GET /clustering/runs/latest`."
    ),
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Role not allowed"},
    },
)
def get_overview(
    db: DbSession,
    _: Staff,
    period_from: Annotated[
        AwareDatetime | None, Query(description="Trips and incidents at or after this time")
    ] = None,
    period_to: Annotated[
        AwareDatetime | None, Query(description="Trips and incidents before this time")
    ] = None,
    is_simulated: bool | None = None,
) -> OverviewOut:
    return service.overview(
        db,
        OverviewFilters(period_from=period_from, period_to=period_to, is_simulated=is_simulated),
    )
