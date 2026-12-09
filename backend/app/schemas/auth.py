from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.models.user import AuthSource, UserRole


class LoginRequest(BaseModel):
    username: str = Field(..., min_length=2, max_length=120)
    password: str = Field(..., min_length=1, max_length=256)


class UserProfile(BaseModel):
    id: str
    username: str
    full_name: str
    email: str | None
    role: UserRole
    auth_source: AuthSource
    preferred_locale: str
    transfer_code: str | None = None
    is_active: bool
    created_at: datetime
    last_login_at: datetime | None

    model_config = {"from_attributes": True}


class LoginResponse(BaseModel):
    user: UserProfile
    csrf_token: str


class LocaleUpdateRequest(BaseModel):
    locale: Literal["az", "en", "ru"]


class PasswordChangeRequest(BaseModel):
    current_password: str = Field(..., min_length=1, max_length=256)
    new_password: str = Field(..., min_length=10, max_length=256)
