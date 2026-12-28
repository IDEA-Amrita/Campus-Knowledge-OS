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

PUBLISHED_PASSWORD = "CampusOS@123"  # noqa: S105 - of the development accounts, printed in the repository


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, hashed: str | None) -> bool:
    return _hasher.verify(password, hashed or _UNKNOWN_ACCOUNT_HASH) and hashed is not None


@dataclass(frozen=True)
class Token:
    user_id: UUID
    jti: str
    issued_at: datetime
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
    claims = {"sub": str(user_id), "type": kind, "jti": uuid4().hex, "iat": now.timestamp(), "exp": now + lifetime}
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
        issued, expires = (datetime.fromtimestamp(claims[name], UTC) for name in ("iat", "exp"))
        return Token(UUID(claims["sub"]), str(claims["jti"]), issued, expires)
    except (jwt.PyJWTError, ValueError) as exc:
        raise unauthorized("Your session has expired. Sign in again.") from exc


async def revoke(token: Token) -> bool:
    """Block a token until it expires. False when it was already blocked."""
    return bool(await get_redis().set(f"revoked:{token.jti}", "1", ex=token.seconds_left, nx=True))


async def end_sessions(user_id: UUID) -> None:
    """Refuse every token this account has been given so far."""
    lifetime = timedelta(days=get_settings().jwt_refresh_token_expire_days)
    await get_redis().set(f"sessions_ended:{user_id}", str(datetime.now(UTC).timestamp()), ex=lifetime)


async def is_revoked(token: Token) -> bool:
    revoked, ended = await get_redis().mget(f"revoked:{token.jti}", f"sessions_ended:{token.user_id}")
    return revoked is not None or (ended is not None and token.issued_at.timestamp() <= float(ended))
