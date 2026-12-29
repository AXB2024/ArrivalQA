import uuid
from datetime import UTC, datetime, timedelta

import jwt
import pytest

from app.core.config import get_settings
from app.core.enums import UserRole
from app.core.security import (
    InvalidTokenError,
    check_password_policy,
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)

# --- passwords -------------------------------------------------------------------------


def test_hash_then_verify_round_trip() -> None:
    password_hash = hash_password("correct horse battery")

    assert password_hash != "correct horse battery"
    assert verify_password("correct horse battery", password_hash)
    assert not verify_password("wrong horse battery", password_hash)


def test_hash_uses_configured_bcrypt_cost() -> None:
    # Format is $2b$<cost>$...; tests run with cost 4 (see tests/conftest.py).
    assert hash_password("correct horse battery").startswith("$2b$04$")


def test_same_password_hashes_differently_each_time() -> None:
    assert hash_password("correct horse battery") != hash_password("correct horse battery")


def test_verify_against_malformed_hash_is_false_not_an_error() -> None:
    assert not verify_password("anything at all", "not-a-bcrypt-hash")


@pytest.mark.parametrize(
    ("password", "message"),
    [
        ("short", "at least 12"),
        ("é" * 37, "at most 72 bytes"),  # 37 characters but 74 UTF-8 bytes
    ],
)
def test_password_policy_rejects(password: str, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        check_password_policy(password)


def test_password_policy_accepts_twelve_characters() -> None:
    check_password_policy("twelve chars")


# --- tokens ----------------------------------------------------------------------------


def test_token_round_trip_preserves_claims() -> None:
    user_id = uuid.uuid4()

    token, expires_in = create_access_token(user_id, UserRole.QA_ENGINEER)
    claims = decode_access_token(token)

    assert claims.user_id == user_id
    assert claims.role is UserRole.QA_ENGINEER
    assert expires_in == 30 * 60
    assert claims.token_id


def test_each_token_has_a_unique_id() -> None:
    user_id = uuid.uuid4()
    first, _ = create_access_token(user_id, UserRole.QA_ENGINEER)
    second, _ = create_access_token(user_id, UserRole.QA_ENGINEER)

    assert decode_access_token(first).token_id != decode_access_token(second).token_id


def test_expired_token_is_rejected() -> None:
    long_ago = datetime.now(UTC) - timedelta(hours=2)
    token, _ = create_access_token(uuid.uuid4(), UserRole.VEHICLE_OWNER, now=long_ago)

    with pytest.raises(InvalidTokenError):
        decode_access_token(token)


def test_token_signed_with_another_key_is_rejected() -> None:
    forged = jwt.encode(
        {"sub": str(uuid.uuid4()), "role": "engineering_manager", "iat": 0,
         "exp": datetime.now(UTC) + timedelta(minutes=5), "jti": "x"},
        "some-other-secret-that-is-at-least-32-chars",
        algorithm="HS256",
    )

    with pytest.raises(InvalidTokenError):
        decode_access_token(forged)


def test_unsigned_alg_none_token_is_rejected() -> None:
    unsigned = jwt.encode(
        {"sub": str(uuid.uuid4()), "role": "engineering_manager", "iat": 0,
         "exp": datetime.now(UTC) + timedelta(minutes=5), "jti": "x"},
        key=None,
        algorithm="none",
    )

    with pytest.raises(InvalidTokenError):
        decode_access_token(unsigned)


def test_tampered_payload_is_rejected() -> None:
    token, _ = create_access_token(uuid.uuid4(), UserRole.VEHICLE_OWNER)
    header, payload, signature = token.split(".")
    other_token, _ = create_access_token(uuid.uuid4(), UserRole.ENGINEERING_MANAGER)
    other_payload = other_token.split(".")[1]

    with pytest.raises(InvalidTokenError):
        decode_access_token(f"{header}.{other_payload}.{signature}")


@pytest.mark.parametrize("missing", ["sub", "role", "exp", "jti"])
def test_token_missing_a_required_claim_is_rejected(missing: str) -> None:
    claims = {"sub": str(uuid.uuid4()), "role": "qa_engineer", "iat": datetime.now(UTC),
              "exp": datetime.now(UTC) + timedelta(minutes=5), "jti": "x"}
    del claims[missing]
    token = jwt.encode(claims, get_settings().jwt_secret_key.get_secret_value(), "HS256")

    with pytest.raises(InvalidTokenError):
        decode_access_token(token)


def test_token_with_unknown_role_is_rejected() -> None:
    claims = {"sub": str(uuid.uuid4()), "role": "superuser", "iat": datetime.now(UTC),
              "exp": datetime.now(UTC) + timedelta(minutes=5), "jti": "x"}
    token = jwt.encode(claims, get_settings().jwt_secret_key.get_secret_value(), "HS256")

    with pytest.raises(InvalidTokenError):
        decode_access_token(token)


def test_garbage_string_is_rejected() -> None:
    with pytest.raises(InvalidTokenError):
        decode_access_token("not.a.token")
