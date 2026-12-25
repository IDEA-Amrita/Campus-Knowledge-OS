from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID, uuid4

import jwt
from pwdlib import PasswordHash

from app.core.config import get_settings
from app.core.exceptions import unauthorized
from app.core.redis import get_redis

TokenType = Literal["access", "refresh"]
_hasher = PasswordHash.recommended()
# Checked when an account does not exist, so both cases take the same time.
_UNKNOWN_ACCOUNT_HASH = _hasher.hash(uuid4().hex)


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, hashed: str | None) -> bool:
    return _hasher.verify(password, hashed or _UNKNOWN_ACCOUNT_HASH) and hashed is not None


@dataclass(frozen=True)
class Token:
    user_id: UUID
    jti: str
    expires_at: datetime

    @property
    def seconds_left(self) -> int:
        return max(1, int((self.expires_at - datetime.now(UTC)).total_seconds()) + 1)


def create_token(user_id: UUID, kind: TokenType) -> str:
    settings, now = get_settings(), datetime.now(UTC)
    lifetime = (
        timedelta(minutes=settings.jwt_access_token_expire_minutes)
        if kind == "access"
        else timedelta(days=settings.jwt_refresh_token_expire_days)
    )
    claims = {"sub": str(user_id), "type": kind, "jti": uuid4().hex, "iat": now, "exp": now + lifetime}
    return jwt.encode(claims, settings.jwt_secret_key.get_secret_value(), algorithm=settings.jwt_algorithm)


def read_token(encoded: str, kind: TokenType) -> Token:
    settings = get_settings()
    try:
        claims = jwt.decode(
            encoded,
            settings.jwt_secret_key.get_secret_value(),
            algorithms=[settings.jwt_algorithm],
            options={"require": ["sub", "type", "jti", "iat", "exp"]},
        )
        if claims["type"] != kind:
            raise ValueError("wrong token type")
        return Token(UUID(claims["sub"]), str(claims["jti"]), datetime.fromtimestamp(claims["exp"], UTC))
    except (jwt.PyJWTError, ValueError) as exc:
        raise unauthorized("Your session has expired. Sign in again.") from exc


async def revoke(token: Token) -> bool:
    """Block a token until it expires. False when it was already blocked."""
    return bool(await get_redis().set(f"revoked:{token.jti}", "1", ex=token.seconds_left, nx=True))


async def is_revoked(token: Token) -> bool:
    return bool(await get_redis().exists(f"revoked:{token.jti}"))
