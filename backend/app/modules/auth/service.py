import logging

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.enums import UserRole
from app.core.errors import AuthenticationError, ConflictError
from app.core.security import (
    create_access_token,
    hash_password,
    spend_password_check_time,
    verify_password,
)
from app.modules.auth.schemas import RegisterRequest, TokenResponse
from app.modules.users import repository as users
from app.modules.users.models import User
from app.modules.users.schemas import UserOut

logger = logging.getLogger(__name__)

# One message for every login failure, so callers can't probe which e-mails exist.
_LOGIN_FAILED = "Incorrect email or password."


def register_vehicle_owner(db: Session, request: RegisterRequest) -> User:
    """Public sign-up always creates a vehicle owner; other roles come from seeding."""
    user = User(
        email=request.email,
        password_hash=hash_password(request.password),
        full_name=request.full_name,
        role=UserRole.VEHICLE_OWNER,
    )
    try:
        users.add(db, user)
        db.commit()
    except IntegrityError:
        # The unique (case-insensitive) index decides, so two simultaneous sign-ups with the
        # same address can't both succeed.
        db.rollback()
        raise ConflictError(
            "An account with this email already exists.", code="EMAIL_ALREADY_REGISTERED"
        ) from None

    logger.info("user_registered", extra={"user_id": str(user.id)})
    return user


def authenticate(db: Session, email: str, password: str) -> User:
    user = users.get_by_email(db, email)
    if user is None:
        spend_password_check_time(password)
        logger.info("login_failed", extra={"reason": "unknown_email"})
        raise AuthenticationError(_LOGIN_FAILED, code="INVALID_CREDENTIALS")

    if not verify_password(password, user.password_hash) or not user.is_active:
        logger.info("login_failed", extra={"user_id": str(user.id)})
        raise AuthenticationError(_LOGIN_FAILED, code="INVALID_CREDENTIALS")

    logger.info("login_succeeded", extra={"user_id": str(user.id)})
    return user


def issue_access_token(user: User) -> TokenResponse:
    token, expires_in = create_access_token(user.id, user.role)
    return TokenResponse(
        access_token=token, expires_in=expires_in, user=UserOut.model_validate(user)
    )
