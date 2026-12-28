from fastapi import Request
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.exceptions import AppError, unauthorized
from app.core.redis import get_redis
from app.core.security import (
    create_token,
    end_sessions,
    hash_password,
    is_revoked,
    read_token,
    revoke,
    verify_password,
)
from app.models import User
from app.schemas.auth import CurrentUser, TokenResponse
from app.services import audit
from scripts.seed import PASSWORD as published


def _tokens(user: User, request: Request) -> TokenResponse:
    return TokenResponse(
        access_token=create_token(user.id, "access"),
        refresh_token=create_token(user.id, "refresh"),
        expires_in=get_settings().jwt_access_token_expire_minutes * 60,
        user=CurrentUser.model_validate(user),
        request_id=request.state.request_id,
    )


async def _limit_guesses(key: str, message: str) -> None:
    settings, redis = get_settings(), get_redis()
    # Counted before the check, so parallel guesses cannot slip past the limit.
    attempts = await redis.incr(key)
    if attempts == 1:
        await redis.expire(key, settings.login_failure_window_minutes * 60)
    if attempts > settings.login_max_failures:
        wait = max(1, await redis.ttl(key))
        raise AppError(429, "TOO_MANY_ATTEMPTS", message, {"Retry-After": str(wait)})


async def login(db: AsyncSession, request: Request, email: str, password: str) -> TokenResponse:
    if password == published and "x-public-site" in request.headers:
        # Everyone can read this password, so it opens nothing on an address that everyone can reach.
        raise AppError(403, "FORBIDDEN", "This password is published and works only on the development computer")
    address = request.client.host if request.client else "unknown"
    key = f"login:{email.lower()}:{address}"
    await _limit_guesses(key, "Too many sign-in attempts. Try again later.")
    user = await db.scalar(select(User).where(func.lower(User.email) == email.lower()))
    valid = verify_password(password, user.hashed_password if user else None)
    if user is None or not valid or not user.is_active:
        audit.record(db, request, "auth.login_failed", user.id if user else None)
        await db.commit()
        raise unauthorized("The email or password is not correct")
    await get_redis().delete(key)
    audit.record(db, request, "auth.login", user.id, "user", user.id)
    response = _tokens(user, request)
    await db.commit()
    return response


async def refresh(db: AsyncSession, request: Request, encoded: str) -> TokenResponse:
    """Exchange a refresh token. Each one works once."""
    token = read_token(encoded, "refresh")
    user = await db.get(User, token.user_id)
    if user is None or not user.is_active or await is_revoked(token) or not await revoke(token):
        raise unauthorized("Your session has expired. Sign in again.")
    return _tokens(user, request)


async def change_password(
    db: AsyncSession, request: Request, user: CurrentUser, current: str, new: str
) -> TokenResponse:
    """Every other device is signed out. This one continues with new tokens."""
    key = f"password:{user.id}"
    await _limit_guesses(key, "Too many attempts. Try again later.")
    account = await db.get(User, user.id)
    if account is None or not verify_password(current, account.hashed_password):
        raise AppError(422, "VALIDATION_ERROR", "The current password is not correct")
    if new == current:
        raise AppError(422, "VALIDATION_ERROR", "The new password is the same as the current one")
    account.hashed_password = hash_password(new)
    audit.record(db, request, "auth.password_changed", user.id, "user", user.id)
    await db.commit()
    await db.refresh(account)
    await end_sessions(user.id)
    await get_redis().delete(key)
    return _tokens(account, request)


async def logout(db: AsyncSession, request: Request, user: CurrentUser, access: str, refresh: str | None) -> None:
    await revoke(read_token(access, "access"))
    if refresh:
        try:
            token = read_token(refresh, "refresh")
        except AppError:
            token = None  # Already expired, so there is nothing left to block.
        if token and token.user_id == user.id:
            await revoke(token)
    audit.record(db, request, "auth.logout", user.id, "user", user.id)
    await db.commit()


async def authenticate(db: AsyncSession, encoded: str) -> CurrentUser:
    token = read_token(encoded, "access")
    if await is_revoked(token):
        raise unauthorized("Your session has expired. Sign in again.")
    user = await db.get(User, token.user_id)
    if user is None or not user.is_active:
        raise unauthorized("Your session has expired. Sign in again.")
    return CurrentUser.model_validate(user)


async def choose_section(db: AsyncSession, request: Request, user: CurrentUser, section: str) -> CurrentUser:
    """Students say which section they are in. A class representative speaks for one, so that one is fixed."""
    if user.role != "student":
        raise AppError(403, "FORBIDDEN", "Only students belong to a section")
    if user.is_class_rep:
        raise AppError(409, "CONFLICT", "You represent this section. Ask a teacher of your department to change it")
    account = await db.get_one(User, user.id)
    account.section = section
    audit.record(db, request, "account.section_changed", user.id, "user", user.id, section=section)
    await db.commit()
    return user.model_copy(update={"section": section})
