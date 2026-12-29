"""Application settings, loaded exclusively from environment variables (or a local .env file).

Secrets have no defaults on purpose: the app refuses to start without them rather than
silently running with a well-known value.
"""

from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: Literal["development", "test", "production"] = "development"
    log_level: str = "INFO"

    database_url: str = Field(
        description="SQLAlchemy URL, e.g. postgresql+psycopg://user:pass@db:5432/arrival_qa"
    )

    jwt_secret_key: SecretStr
    # Restricted to HMAC algorithms so a token can never be accepted with "alg": "none".
    jwt_algorithm: Literal["HS256", "HS384", "HS512"] = "HS256"
    jwt_access_token_expire_minutes: int = Field(default=30, ge=1, le=24 * 60)
    # bcrypt work factor: each +1 doubles hashing time. Tests lower it to keep the suite fast.
    password_bcrypt_rounds: int = Field(default=12, ge=4, le=16)

    # Shared secret the telemetry simulator sends in the X-Ingest-Key header.
    telemetry_ingest_key: SecretStr
    # Key for HMAC-based anonymization of vehicle identifiers (raw VINs are never stored).
    vehicle_id_hmac_secret: SecretStr

    # Routing engine. Empty means "not configured": replay falls back to fixture configurations.
    valhalla_url: str | None = None
    routing_timeout_seconds: float = Field(default=10.0, gt=0)

    # Comma-separated list, kept as a plain string so it is easy to set from a shell.
    cors_origins: str = "http://localhost:5173"

    @field_validator("jwt_secret_key")
    @classmethod
    def _jwt_secret_long_enough(cls, value: SecretStr) -> SecretStr:
        # HS256 keys shorter than the 256-bit hash output make brute-forcing tokens easier.
        if len(value.get_secret_value()) < 32:
            raise ValueError("JWT_SECRET_KEY must be at least 32 characters long")
        return value

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()  # required values come from the environment
