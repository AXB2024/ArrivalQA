import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query

from app.api.deps import CurrentUser, DbSession, require_roles
from app.core.enums import UserRole
from app.core.pagination import Page, PageParams, page_params
from app.modules.users import service
from app.modules.users.models import User
from app.modules.users.schemas import EngineerOut, UserOut

router = APIRouter(prefix="/users", tags=["users"])

_ERRORS: dict[int | str, dict[str, Any]] = {
    401: {"description": "Not authenticated"},
    403: {"description": "Role not allowed"},
}


@router.get(
    "",
    response_model=Page[UserOut],
    summary="List users (engineering managers only)",
    responses=_ERRORS,
)
def list_users(
    db: DbSession,
    _: Annotated[User, Depends(require_roles(UserRole.ENGINEERING_MANAGER))],
    params: Annotated[PageParams, Depends(page_params)],
    role: Annotated[UserRole | None, Query(description="Only users with this role")] = None,
) -> Page[UserOut]:
    return service.list_users(db, role=role, params=params)


# Declared before /{user_id}, which would otherwise try to read "engineers" as an id.
@router.get(
    "/engineers",
    response_model=Page[EngineerOut],
    summary="Navigation and QA engineers by name (engineers and managers)",
    description=(
        "Names and roles only, for assigning incidents and showing who changed them. "
        "Deactivated engineers are included with `is_active: false`, because old history "
        "still refers to them; they can't be assigned."
    ),
    responses=_ERRORS,
)
def list_engineers(
    db: DbSession,
    _: Annotated[
        User,
        Depends(
            require_roles(
                UserRole.NAVIGATION_ENGINEER,
                UserRole.QA_ENGINEER,
                UserRole.ENGINEERING_MANAGER,
            )
        ),
    ],
    params: Annotated[PageParams, Depends(page_params)],
) -> Page[EngineerOut]:
    return service.list_engineers(db, params)


@router.get(
    "/{user_id}",
    response_model=UserOut,
    summary="Get a user (yourself, or anyone if you are an engineering manager)",
    responses={401: {"description": "Not authenticated"}, 404: {"description": "Not found"}},
)
def get_user(user_id: uuid.UUID, db: DbSession, current_user: CurrentUser) -> User:
    return service.get_user_visible_to(db, current_user, user_id)
