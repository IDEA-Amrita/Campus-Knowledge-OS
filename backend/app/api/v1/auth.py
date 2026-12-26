from fastapi import APIRouter, Request, Response

from app.api.deps import DB, AccessToken, User
from app.schemas.auth import (
    LoginRequest,
    LogoutRequest,
    PasswordRequest,
    ProfileResponse,
    RefreshRequest,
    TokenResponse,
)
from app.services import auth_service

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/login")
async def login(body: LoginRequest, request: Request, db: DB) -> TokenResponse:
    return await auth_service.login(db, request, body.email, body.password)


@router.post("/refresh")
async def refresh(body: RefreshRequest, request: Request, db: DB) -> TokenResponse:
    return await auth_service.refresh(db, request, body.refresh_token)


@router.post("/logout", status_code=204)
async def logout(body: LogoutRequest, request: Request, db: DB, user: User, token: AccessToken) -> Response:
    await auth_service.logout(db, request, user, token, body.refresh_token)
    return Response(status_code=204)


@router.post("/password")
async def password(body: PasswordRequest, request: Request, db: DB, user: User) -> TokenResponse:
    return await auth_service.change_password(db, request, user, body.current_password, body.new_password)


@router.get("/me")
async def me(request: Request, user: User) -> ProfileResponse:
    return ProfileResponse(user=user, request_id=request.state.request_id)
