from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.schemas.common import Envelope

Role = Literal["student", "faculty", "department_admin", "platform_admin"]


class CurrentUser(BaseModel):
    """The signed-in account, read from the database on every request."""

    model_config = ConfigDict(from_attributes=True, frozen=True)

    id: UUID
    email: str
    full_name: str
    role: Role
    department_code: str | None
    regulation_year: str | None
    batch_year: int | None
    section: str | None = None
    is_class_rep: bool = False


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=200)


class RefreshRequest(BaseModel):
    refresh_token: str = Field(max_length=4096)


class PasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=200)
    new_password: str = Field(min_length=10, max_length=200)


class SectionRequest(BaseModel):
    section: str = Field(pattern=r"^[A-Z]$")


class LogoutRequest(BaseModel):
    refresh_token: str | None = Field(default=None, max_length=4096)


class TokenResponse(Envelope):
    access_token: str
    refresh_token: str
    token_type: Literal["bearer"] = "bearer"  # noqa: S105
    expires_in: int
    user: CurrentUser


class ProfileResponse(Envelope):
    user: CurrentUser
