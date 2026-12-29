import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.core.enums import UserRole


class UserOut(BaseModel):
    """Public view of a user. Never includes the password hash."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str
    full_name: str
    role: UserRole
    is_active: bool
    created_at: datetime


class EngineerOut(BaseModel):
    """An engineer as colleagues see them: enough to assign work and read a history."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    full_name: str
    role: UserRole
    is_active: bool
