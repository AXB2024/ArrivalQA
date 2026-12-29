import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.enums import UserRole
from app.modules.users.models import User


def get_by_id(db: Session, user_id: uuid.UUID) -> User | None:
    return db.get(User, user_id)


def get_by_email(db: Session, email: str) -> User | None:
    # The column is citext, so this comparison is case-insensitive.
    return db.scalar(select(User).where(User.email == email))


def list_users(
    db: Session, *, role: UserRole | None, offset: int, limit: int
) -> tuple[list[User], int]:
    query = select(User)
    if role is not None:
        query = query.where(User.role == role)

    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = db.scalars(query.order_by(User.created_at, User.id).offset(offset).limit(limit)).all()
    return list(rows), total


def list_engineers(db: Session, *, offset: int, limit: int) -> tuple[list[User], int]:
    query = select(User).where(
        User.role.in_([UserRole.NAVIGATION_ENGINEER, UserRole.QA_ENGINEER])
    )
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = db.scalars(query.order_by(User.full_name, User.id).offset(offset).limit(limit)).all()
    return list(rows), total


def add(db: Session, user: User) -> User:
    db.add(user)
    db.flush()
    return user
