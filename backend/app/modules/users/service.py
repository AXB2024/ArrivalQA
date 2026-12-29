import uuid

from sqlalchemy.orm import Session

from app.core.enums import UserRole
from app.core.errors import NotFoundError
from app.core.pagination import Page, PageParams
from app.modules.users import repository
from app.modules.users.models import User
from app.modules.users.schemas import EngineerOut, UserOut


def list_users(db: Session, *, role: UserRole | None, params: PageParams) -> Page[UserOut]:
    users, total = repository.list_users(
        db, role=role, offset=params.offset, limit=params.page_size
    )
    return Page[UserOut](
        items=[UserOut.model_validate(user) for user in users],
        page=params.page,
        page_size=params.page_size,
        total=total,
    )


def list_engineers(db: Session, params: PageParams) -> Page[EngineerOut]:
    users, total = repository.list_engineers(db, offset=params.offset, limit=params.page_size)
    return Page[EngineerOut](
        items=[EngineerOut.model_validate(user) for user in users],
        page=params.page,
        page_size=params.page_size,
        total=total,
    )


def get_user_visible_to(db: Session, viewer: User, user_id: uuid.UUID) -> User:
    """Managers can look up anyone; everyone else only themselves.

    Other people's ids return 404 rather than 403 so the response doesn't confirm the
    account exists.
    """
    if viewer.role != UserRole.ENGINEERING_MANAGER and viewer.id != user_id:
        raise NotFoundError("User not found.", code="USER_NOT_FOUND")
    user = repository.get_by_id(db, user_id)
    if user is None:
        raise NotFoundError("User not found.", code="USER_NOT_FOUND")
    return user
