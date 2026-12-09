from pydantic import BaseModel, Field

from app.models.user import UserRole


class AdminCreateUserRequest(BaseModel):
    username: str = Field(..., min_length=2, max_length=120, pattern=r"^[a-zA-Z0-9._-]+$")
    full_name: str = Field(default="", max_length=200)
    email: str | None = Field(default=None, max_length=255)
    password: str = Field(..., min_length=10, max_length=256)
    role: UserRole = UserRole.USER


class AdminUpdateUserRequest(BaseModel):
    full_name: str | None = Field(default=None, max_length=200)
    email: str | None = Field(default=None, max_length=255)
    role: UserRole | None = None
    is_active: bool | None = None
    new_password: str | None = Field(default=None, min_length=10, max_length=256)
