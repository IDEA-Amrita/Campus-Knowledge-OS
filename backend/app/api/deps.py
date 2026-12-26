from collections.abc import Awaitable, Callable
from typing import Annotated

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.exceptions import AppError, unauthorized
from app.schemas.auth import CurrentUser, Role
from app.services import auth_service

DB = Annotated[AsyncSession, Depends(get_db)]
_bearer = HTTPBearer(auto_error=False)


def get_access_token(credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)]) -> str:
    if credentials is None:
        raise unauthorized()
    return credentials.credentials


AccessToken = Annotated[str, Depends(get_access_token)]


async def get_current_user(db: DB, token: AccessToken) -> CurrentUser:
    return await auth_service.authenticate(db, token)


User = Annotated[CurrentUser, Depends(get_current_user)]


def require_roles(*roles: Role) -> Callable[[CurrentUser], Awaitable[CurrentUser]]:
    async def check(user: User) -> CurrentUser:
        if user.role not in roles:
            raise AppError(403, "FORBIDDEN", "Your account does not have access to this")
        return user

    return check


Admin = Annotated[CurrentUser, Depends(require_roles("department_admin", "platform_admin"))]
Staff = Annotated[CurrentUser, Depends(require_roles("faculty", "department_admin", "platform_admin"))]
PlatformAdmin = Annotated[CurrentUser, Depends(require_roles("platform_admin"))]
