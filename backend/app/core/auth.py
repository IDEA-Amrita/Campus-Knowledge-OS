import base64
import hashlib
import hmac
import json
import secrets
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_session

bearer = HTTPBearer(auto_error=False)


def _b64(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode()


def _b64decode(value: str) -> bytes:
    if not value or any(char not in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-" for char in value):
        raise ValueError("invalid base64url segment")
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    key = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 310_000)
    return f"pbkdf2_sha256$310000${_b64(salt)}${_b64(key)}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        scheme, rounds, salt, expected = encoded.split("$")
        if scheme != "pbkdf2_sha256":
            return False
        actual = _b64(hashlib.pbkdf2_hmac("sha256", password.encode(), base64.urlsafe_b64decode(salt + "=="), int(rounds)))
        return hmac.compare_digest(actual, expected)
    except (ValueError, TypeError):
        return False


def create_access_token(user_id: UUID, role: str, department_code: str | None, regulation_year: str | None) -> tuple[str, UUID, datetime]:
    settings = get_settings()
    if len(settings.jwt_secret_key) < 32:
        raise RuntimeError("JWT_SECRET_KEY must contain at least 32 characters")
    now = datetime.now(UTC)
    expires = now + timedelta(minutes=settings.jwt_access_token_expire_minutes)
    jti = uuid4()
    header = _b64(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode())
    payload = _b64(json.dumps({"sub": str(user_id), "role": role, "department_code": department_code,
                               "regulation_year": regulation_year, "iat": int(now.timestamp()),
                               "exp": int(expires.timestamp()), "jti": str(jti)}, separators=(",", ":")).encode())
    signing_input = f"{header}.{payload}"
    signature = _b64(hmac.new(settings.jwt_secret_key.encode(), signing_input.encode(), hashlib.sha256).digest())
    return f"{signing_input}.{signature}", jti, expires


def decode_access_token(token: str) -> dict:
    settings = get_settings()
    if len(settings.jwt_secret_key) < 32:
        raise HTTPException(status_code=503, detail={"code": "AUTH_NOT_CONFIGURED", "message": "JWT authentication is not configured"})
    try:
        if len(token) > 8192:
            raise ValueError("oversized token")
        header, payload, signature = token.split(".")
        decoded_header = json.loads(_b64decode(header))
        if not isinstance(decoded_header, dict) or decoded_header.get("alg") != "HS256" or decoded_header.get("typ") != "JWT":
            raise ValueError("unsupported JWT header")
        expected = _b64(hmac.new(settings.jwt_secret_key.encode(), f"{header}.{payload}".encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(signature, expected):
            raise ValueError("signature")
        decoded = json.loads(_b64decode(payload))
        if not isinstance(decoded, dict):
            raise ValueError("invalid JWT payload")
        issued_at, expires_at = decoded.get("iat"), decoded.get("exp")
        if type(issued_at) is not int or type(expires_at) is not int:
            raise ValueError("invalid JWT timestamps")
        now = int(datetime.now(UTC).timestamp())
        maximum_lifetime = settings.jwt_access_token_expire_minutes * 60 + 60
        if issued_at > now + 60 or expires_at <= now or expires_at <= issued_at or expires_at - issued_at > maximum_lifetime:
            raise ValueError("expired")
        if not isinstance(decoded.get("sub"), str) or not isinstance(decoded.get("jti"), str):
            raise ValueError("invalid JWT identifiers")
        decoded["sub"] = UUID(decoded["sub"])
        decoded["jti"] = UUID(decoded["jti"])
        return decoded
    except (ValueError, TypeError, KeyError, json.JSONDecodeError, UnicodeDecodeError, OverflowError) as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail={"code": "INVALID_TOKEN", "message": "Invalid or expired bearer token"}) from exc


async def current_user(credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
                       session: AsyncSession = Depends(get_session)) -> dict:
    if credentials is None:
        raise HTTPException(401, detail={"code": "AUTH_REQUIRED", "message": "Bearer token required"})
    claims = decode_access_token(credentials.credentials)
    row = (await session.execute(text("""
        SELECT u.id, u.email, u.role, u.department_code, u.regulation_year, u.is_active
        FROM auth_sessions s JOIN users u ON u.id = s.user_id
        WHERE s.jti = :jti AND s.user_id = :user_id AND s.revoked_at IS NULL
          AND s.expires_at > now() AND u.is_active = true
    """), {"jti": claims["jti"], "user_id": claims["sub"]})).mappings().first()
    if row is None:
        raise HTTPException(401, detail={"code": "INVALID_SESSION", "message": "Session is no longer active"})
    user = dict(row)
    user["_jti"] = claims["jti"]
    return user


async def optional_user(credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
                        session: AsyncSession = Depends(get_session)) -> dict | None:
    if credentials is None:
        return None
    return await current_user(credentials, session)


PUBLIC_USER = {"id": None, "role": "public", "email": None, "department_code": None, "regulation_year": None, "is_active": True}


async def discovery_user(user: dict | None = Depends(optional_user)) -> dict:
    """The signed-in user, or a visitor who may read only documents published to `public`.

    An invalid or expired token is still rejected, never downgraded to a visitor.
    """
    return user or dict(PUBLIC_USER)


def require_roles(*roles: str):
    async def dependency(user: dict = Depends(current_user)) -> dict:
        if user["role"] not in roles:
            raise HTTPException(403, detail={"code": "FORBIDDEN", "message": "Insufficient role"})
        return user
    return dependency
