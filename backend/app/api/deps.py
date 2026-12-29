"""Request-level dependencies: database session, current user and role checks.

Every protected route declares `CurrentUser` or `require_roles(...)`; permissions are never
left to the frontend.
"""

import hmac
from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, status
from fastapi.security import APIKeyHeader, OAuth2PasswordBearer
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.core.enums import UserRole
from app.core.errors import AppError, AuthenticationError, PermissionDeniedError
from app.core.security import InvalidTokenError, decode_access_token
from app.modules.users.models import User

# auto_error=False so a missing token goes through our error envelope, not FastAPI's default.
# tokenUrl makes Swagger UI's "Authorize" button log in through the real endpoint.
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login", auto_error=False)

DbSession = Annotated[Session, Depends(get_db)]


def get_current_user(
    db: DbSession, token: Annotated[str | None, Depends(oauth2_scheme)]
) -> User:
    if token is None:
        raise AuthenticationError("Not authenticated.", code="NOT_AUTHENTICATED")
    try:
        claims = decode_access_token(token)
    except InvalidTokenError:
        raise AuthenticationError("Invalid or expired token.", code="INVALID_TOKEN") from None

    user = db.get(User, claims.user_id)
    # A role change or deactivation takes effect immediately: older tokens stop working
    # instead of carrying stale permissions until they expire.
    if user is None or not user.is_active or user.role != claims.role:
        raise AuthenticationError("Invalid or expired token.", code="INVALID_TOKEN")
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def require_roles(*roles: UserRole) -> Callable[[User], User]:
    """Dependency factory: `user: User = Depends(require_roles(UserRole.QA_ENGINEER))`."""
    allowed = frozenset(roles)

    def check_role(user: CurrentUser) -> User:
        if user.role not in allowed:
            raise PermissionDeniedError(
                "Your role is not allowed to perform this action.",
                code="ROLE_NOT_ALLOWED",
                details={"allowed_roles": sorted(role.value for role in allowed)},
            )
        return user

    return check_role


# Telemetry ingest is machine-to-machine: vehicles and the simulator send a shared key
# instead of a user's JWT.
ingest_key_header = APIKeyHeader(name="X-Ingest-Key", auto_error=False)


class IngestKeyError(AppError):
    status_code = status.HTTP_401_UNAUTHORIZED
    code = "INVALID_INGEST_KEY"
    headers = {"WWW-Authenticate": 'ApiKey header="X-Ingest-Key"'}


def require_ingest_key(key: Annotated[str | None, Depends(ingest_key_header)]) -> None:
    expected = get_settings().telemetry_ingest_key.get_secret_value().encode("utf-8")
    # compare_digest takes the same time wherever the first difference is, so response
    # timing doesn't leak the key one character at a time.
    if key is None or not hmac.compare_digest(key.encode("utf-8"), expected):
        raise IngestKeyError("Missing or invalid ingest key.")
