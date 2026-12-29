"""Password hashing and JWT access tokens.

Nothing here touches the database or HTTP; `app/api/deps.py` builds the request-level
authentication on top of these functions.
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import lru_cache

import bcrypt
import jwt

from app.core.config import get_settings
from app.core.enums import UserRole

MIN_PASSWORD_LENGTH = 12
# bcrypt only looks at the first 72 bytes of a password; longer ones are rejected outright
# rather than silently truncated, so two different long passwords can't share a hash.
MAX_PASSWORD_BYTES = 72

_REQUIRED_CLAIMS = ["sub", "role", "iat", "exp", "jti"]


def check_password_policy(password: str) -> None:
    """Raise ValueError if the password is unacceptable. Used by API schemas and seeding."""
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"Password must be at least {MIN_PASSWORD_LENGTH} characters long")
    if len(password.encode("utf-8")) > MAX_PASSWORD_BYTES:
        raise ValueError(f"Password must be at most {MAX_PASSWORD_BYTES} bytes long")


def hash_password(password: str) -> str:
    salt = bcrypt.gensalt(rounds=get_settings().password_bcrypt_rounds)
    return bcrypt.hashpw(password.encode("utf-8"), salt).decode("ascii")


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("ascii"))
    except ValueError:  # malformed stored hash, or an over-long password
        return False


@lru_cache
def _dummy_hash() -> str:
    return hash_password("dummy-password-for-timing")


def spend_password_check_time(password: str) -> None:
    """Run a bcrypt check whose result is ignored.

    Called when a login names an unknown e-mail, so that case takes as long as a wrong
    password and response timing doesn't reveal which addresses have accounts.
    """
    verify_password(password, _dummy_hash())


class InvalidTokenError(Exception):
    """The token is malformed, expired, wrongly signed or missing claims."""


@dataclass(frozen=True)
class AccessTokenClaims:
    user_id: uuid.UUID
    role: UserRole
    expires_at: datetime
    token_id: str


def create_access_token(
    user_id: uuid.UUID, role: UserRole, *, now: datetime | None = None
) -> tuple[str, int]:
    """Return (token, lifetime in seconds)."""
    settings = get_settings()
    issued_at = now or datetime.now(UTC)
    lifetime = timedelta(minutes=settings.jwt_access_token_expire_minutes)
    payload = {
        "sub": str(user_id),
        "role": role.value,
        "iat": issued_at,
        "exp": issued_at + lifetime,
        # Unique per token, so a revocation list can be added later without a format change.
        "jti": uuid.uuid4().hex,
    }
    token = jwt.encode(
        payload, settings.jwt_secret_key.get_secret_value(), algorithm=settings.jwt_algorithm
    )
    return token, int(lifetime.total_seconds())


def decode_access_token(token: str) -> AccessTokenClaims:
    settings = get_settings()
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret_key.get_secret_value(),
            # An explicit allow-list: PyJWT refuses any other algorithm, including "none".
            algorithms=[settings.jwt_algorithm],
            options={"require": _REQUIRED_CLAIMS},
        )
        return AccessTokenClaims(
            user_id=uuid.UUID(payload["sub"]),
            role=UserRole(payload["role"]),
            expires_at=datetime.fromtimestamp(payload["exp"], UTC),
            token_id=str(payload["jti"]),
        )
    except (jwt.PyJWTError, ValueError, TypeError, KeyError) as exc:
        raise InvalidTokenError from exc
