import asyncio
from datetime import UTC, datetime
import hashlib
import json
import re
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, EmailStr, Field, TypeAdapter, field_validator
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import create_access_token, current_user, hash_password, require_roles, verify_password
from app.core.config import get_settings
from app.core.database import get_session

router = APIRouter(prefix="/auth", tags=["authentication"])


_UNKNOWN_ACCOUNT_HASH = hash_password("unused-account-placeholder")


class LoginRequest(BaseModel):
    # `campus.local` is used by some existing local seed databases. Keep normal
    # email validation for other addresses while allowing that one internal domain.
    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=1, max_length=256)

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str) -> str:
        value = value.strip().lower()
        if value.endswith("@campus.local"):
            local_part = value.removesuffix("@campus.local")
            if not re.fullmatch(r"[a-z0-9!#$%&'*+/=?^_`{|}~-]+(?:\.[a-z0-9!#$%&'*+/=?^_`{|}~-]+)*", local_part):
                raise ValueError("Invalid campus.local email address")
            return value
        return str(TypeAdapter(EmailStr).validate_python(value))


@router.post("/login")
async def login(body: LoginRequest, request: Request, session: AsyncSession = Depends(get_session)):
    settings = get_settings()
    address = request.client.host if request.client else None
    # The audit log must not become a list of mistyped email addresses.
    account = hashlib.sha256(body.email.encode()).hexdigest()
    failures = (await session.execute(text("""
        SELECT count(*) FILTER (WHERE context->>'account'=:account) AS by_account,
               count(*) FILTER (WHERE ip_address=CAST(:ip AS inet)) AS by_address
        FROM audit_log WHERE action='auth.login_failed' AND created_at>now()-make_interval(mins=>:window)
          AND created_at>COALESCE((SELECT max(l.created_at) FROM audit_log l JOIN users u ON u.id=l.user_id
                                   WHERE l.action='auth.login' AND lower(u.email)=:email
                                     AND l.created_at>now()-make_interval(mins=>:window)),'-infinity')
    """), {"account": account, "ip": address, "email": body.email,
           "window": settings.login_failure_window_minutes})).mappings().one()
    if failures["by_account"] >= settings.login_max_failures or failures["by_address"] >= settings.login_max_failures * 5:
        raise HTTPException(429, detail={"code": "TOO_MANY_ATTEMPTS", "message": "Too many failed sign-ins. Wait a few minutes and try again"},
                            headers={"Retry-After": str(settings.login_failure_window_minutes * 60)})
    row = (await session.execute(text("SELECT id,email,hashed_password,role,department_code,regulation_year,is_active FROM users WHERE lower(email)=lower(:email)"),
                                 {"email": body.email})).mappings().first()
    # Hash even for unknown accounts, so response time does not reveal which exist.
    valid = await asyncio.to_thread(verify_password, body.password, row["hashed_password"] if row else _UNKNOWN_ACCOUNT_HASH)
    if row is None or not row["is_active"] or not valid:
        await session.execute(text("INSERT INTO audit_log(id,action,entity_type,context,request_id,ip_address) VALUES(:id,'auth.login_failed','user',CAST(:context AS jsonb),:request,CAST(:ip AS inet))"),
                              {"id": uuid4(), "context": json.dumps({"account": account}), "request": request.state.request_id, "ip": address})
        await session.commit()
        raise HTTPException(401, detail={"code": "INVALID_CREDENTIALS", "message": "Invalid email or password"})
    try:
        token, jti, expires = create_access_token(row["id"], row["role"], row["department_code"], row["regulation_year"])
    except RuntimeError as exc:
        raise HTTPException(503, detail={"code": "AUTH_NOT_CONFIGURED", "message": str(exc)}) from exc
    await session.execute(text("INSERT INTO auth_sessions(jti,user_id,expires_at) VALUES(:jti,:user_id,:expires)"),
                          {"jti": jti, "user_id": row["id"], "expires": expires})
    await session.execute(text("INSERT INTO audit_log(id,user_id,action,entity_type,entity_id,context,request_id,ip_address) VALUES(:id,:user,'auth.login','user',:entity,'{}'::jsonb,:request,:ip)"),
                          {"id":uuid4(),"user":row["id"],"entity":row["id"],"request":request.state.request_id,
                           "ip":request.client.host if request.client else None})
    await session.commit()
    request_id = getattr(request.state, "request_id", uuid4())
    return {"access_token": token, "token_type": "bearer",
            "expires_in": int((expires - datetime.now(UTC)).total_seconds()),
            "user": {"id": str(row["id"]), "role": row["role"], "department_code": row["department_code"],
                     "regulation_year": row["regulation_year"]}, "request_id": str(request_id)}


@router.post("/logout")
async def logout(request: Request, user: dict = Depends(current_user), session: AsyncSession = Depends(get_session)):
    await session.execute(text("UPDATE auth_sessions SET revoked_at=now() WHERE jti=:jti AND revoked_at IS NULL"), {"jti": user["_jti"]})
    await session.execute(text("INSERT INTO audit_log(id,user_id,action,entity_type,entity_id,request_id,ip_address) VALUES(:id,:user,'auth.logout','user',:entity,:request,:ip)"),
                          {"id":uuid4(),"user":user["id"],"entity":user["id"],"request":request.state.request_id,
                           "ip":request.client.host if request.client else None})
    await session.commit()
    return {"message": "Session revoked", "request_id": str(getattr(request.state,"request_id",uuid4()))}


@router.post("/refresh")
async def refresh(request: Request, user: dict = Depends(current_user), session: AsyncSession = Depends(get_session)):
    settings = get_settings()
    consumed = (await session.execute(text("""
        UPDATE auth_sessions SET revoked_at=now()
        WHERE jti=:jti AND user_id=:user_id AND revoked_at IS NULL AND expires_at>now()
        RETURNING jti
    """), {"jti":user["_jti"], "user_id":user["id"]})).first()
    if consumed is None:
        raise HTTPException(401, detail={"code":"INVALID_SESSION", "message":"Session is no longer active"})
    token,jti,expires=create_access_token(user["id"],user["role"],user["department_code"],user["regulation_year"])
    await session.execute(text("INSERT INTO auth_sessions(jti,user_id,expires_at) VALUES(:jti,:user_id,:expires)"),{"jti":jti,"user_id":user["id"],"expires":expires})
    await session.execute(text("INSERT INTO audit_log(id,user_id,action,entity_type,entity_id,request_id) VALUES(:id,:user,'auth.refresh','user',:entity,:request)"),
                          {"id":uuid4(),"user":user["id"],"entity":user["id"],"request":request.state.request_id})
    await session.commit()
    return {"access_token":token,"token_type":"bearer","expires_in":settings.jwt_access_token_expire_minutes*60,
            "request_id":str(getattr(request.state,"request_id",uuid4()))}


class PasswordChange(BaseModel):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=12, max_length=256)


@router.post("/password")
async def change_password(body: PasswordChange, request: Request, user: dict = Depends(current_user),
                          session: AsyncSession = Depends(get_session)):
    """Change your own password and sign out every other session."""
    encoded = await session.scalar(text("SELECT hashed_password FROM users WHERE id=:id FOR UPDATE"), {"id": user["id"]})
    if not await asyncio.to_thread(verify_password, body.current_password, encoded):
        raise HTTPException(403, detail={"code": "INVALID_CREDENTIALS", "message": "The current password is not correct"})
    if body.new_password == body.current_password:
        raise HTTPException(422, detail={"code": "PASSWORD_UNCHANGED", "message": "Choose a different password"})
    await session.execute(text("UPDATE users SET hashed_password=:password,updated_at=now() WHERE id=:id"),
                          {"password": await asyncio.to_thread(hash_password, body.new_password), "id": user["id"]})
    await session.execute(text("UPDATE auth_sessions SET revoked_at=now() WHERE user_id=:id AND jti<>:jti AND revoked_at IS NULL"),
                          {"id": user["id"], "jti": user["_jti"]})
    await session.execute(text("INSERT INTO audit_log(id,user_id,action,entity_type,entity_id,request_id) VALUES(:id,:user,'auth.password_changed','user',:user,:request)"),
                          {"id": uuid4(), "user": user["id"], "request": request.state.request_id})
    await session.commit()
    return {"message": "Password changed", "request_id": str(request.state.request_id)}


@router.get("/me")
async def me(user: dict = Depends(current_user)):
    return {"user": {key: str(value) if key == "id" else value for key, value in user.items() if not key.startswith("_")}}


users_router=APIRouter(prefix="/admin/users",tags=["administration"])
admin_user=require_roles("department_admin","platform_admin")


class UserCreate(BaseModel):
    email: EmailStr
    password: str = Field(min_length=12,max_length=256)
    role: str
    department_code: str | None = None
    regulation_year: str | None = None


@users_router.get("", dependencies=[Depends(admin_user)])
async def list_users(request: Request, q: str | None = Query(None, max_length=200), page: int = Query(1, ge=1),
                     limit: int = Query(25, ge=1, le=100), actor: dict = Depends(admin_user),
                     session: AsyncSession = Depends(get_session)):
    where, params = ["true"], {}
    if actor["role"] == "department_admin":
        where.append("department_code=:department AND role<>'platform_admin'")
        params["department"] = actor.get("department_code") or ""
    if q and q.strip():
        where.append("position(lower(CAST(:q AS text)) IN lower(email))>0")
        params["q"] = q.strip()
    clause = " FROM users WHERE " + " AND ".join(where)
    total = await session.scalar(text("SELECT count(*)" + clause), params)
    rows = (await session.execute(text("SELECT id,email,role,department_code,regulation_year,is_active,created_at" + clause
                                       + " ORDER BY created_at DESC,id LIMIT :limit OFFSET :offset"),
                                  {**params, "limit": limit, "offset": (page - 1) * limit})).mappings().all()
    return {"items": [dict(row) for row in rows], "total": total, "page": page, "limit": limit,
            "request_id": str(request.state.request_id)}


@users_router.post("",dependencies=[Depends(admin_user)],status_code=201)
async def create_user(body: UserCreate, request: Request, actor: dict = Depends(admin_user), session: AsyncSession = Depends(get_session)):
    allowed={"student","faculty","department_admin","platform_admin"}
    if body.role not in allowed: raise HTTPException(422,detail={"code":"INVALID_ROLE","message":"Unknown role"})
    department=body.department_code or actor.get("department_code")
    if body.role == "department_admin" and not department:
        raise HTTPException(422,detail={"code":"DEPARTMENT_REQUIRED","message":"Department administrators must be assigned to a department"})
    if actor["role"]=="department_admin":
        if body.role=="platform_admin" or not actor.get("department_code") or department!=actor["department_code"]:
            raise HTTPException(403,detail={"code":"FORBIDDEN","message":"Department administrators can create accounts only in their department"})
    user_id=uuid4()
    try:
        await session.execute(text("INSERT INTO users(id,email,hashed_password,role,department_code,regulation_year,is_active) VALUES(:id,:email,:password,:role,:department,:regulation,true)"),
          {"id":user_id,"email":str(body.email).lower(),"password":hash_password(body.password),"role":body.role,"department":department,"regulation":body.regulation_year})
    except Exception as exc:
        await session.rollback()
        if "unique" in str(exc).lower() or "duplicate" in str(exc).lower():
            raise HTTPException(409,detail={"code":"EMAIL_EXISTS","message":"An account with this email already exists"}) from exc
        raise
    await session.execute(text("INSERT INTO audit_log(id,user_id,action,entity_type,entity_id,context,request_id) VALUES(:id,:actor,'user.created','user',:entity,CAST(:context AS jsonb),:request)"),
      {"id":uuid4(),"actor":actor["id"],"entity":user_id,"context":json.dumps({"role":body.role,"department_code":department}),"request":request.state.request_id})
    await session.commit()
    return {"id":str(user_id),"email":str(body.email).lower(),"role":body.role,"department_code":department,"request_id":str(request.state.request_id)}


@users_router.patch("/{user_id}/active",dependencies=[Depends(admin_user)])
async def set_user_active(user_id: UUID, active: bool, request: Request, actor: dict = Depends(admin_user), session: AsyncSession = Depends(get_session)):
    target=(await session.execute(text("SELECT id,role,department_code FROM users WHERE id=:id"),{"id":user_id})).mappings().first()
    if not target: raise HTTPException(404,detail={"code":"USER_NOT_FOUND","message":"User not found"})
    if actor["role"]=="department_admin" and (target["department_code"]!=actor.get("department_code") or target["role"]=="platform_admin"):
        raise HTTPException(403,detail={"code":"FORBIDDEN","message":"User is outside your administrative scope"})
    if user_id==actor["id"] and not active: raise HTTPException(422,detail={"code":"CANNOT_DEACTIVATE_SELF","message":"You cannot deactivate your own account"})
    await session.execute(text("UPDATE users SET is_active=:active,updated_at=now() WHERE id=:id"),{"active":active,"id":user_id})
    if not active: await session.execute(text("UPDATE auth_sessions SET revoked_at=now() WHERE user_id=:id AND revoked_at IS NULL"),{"id":user_id})
    await session.execute(text("INSERT INTO audit_log(id,user_id,action,entity_type,entity_id,context,request_id) VALUES(:id,:actor,'user.active_changed','user',:entity,CAST(:context AS jsonb),:request)"),{"id":uuid4(),"actor":actor["id"],"entity":user_id,"context":json.dumps({"active":active}),"request":request.state.request_id})
    await session.commit()
    return {"id":str(user_id),"is_active":active,"request_id":str(request.state.request_id)}
