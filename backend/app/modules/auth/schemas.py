from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.core.security import check_password_policy
from app.modules.users.schemas import UserOut


class RegisterRequest(BaseModel):
    # Unknown fields (e.g. "role") are rejected, so nobody can sign themselves up as an engineer.
    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    password: str
    full_name: str = Field(min_length=1, max_length=200)

    @field_validator("password")
    @classmethod
    def _password_policy(cls, value: str) -> str:
        check_password_policy(value)
        return value

    @field_validator("full_name")
    @classmethod
    def _strip_name(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("Full name must not be blank")
        return stripped


class TokenResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int = Field(description="Seconds until the token expires")
    user: UserOut
