from datetime import UTC, datetime
import json
import re
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, EmailStr, Field, TypeAdapter, field_validator
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import create_access_token, current_user, hash_password, require_roles, verify_password
from app.core.config import get_settings
from app.core.database import get_session

router = APIRouter(prefix="/auth", tags=["authentication"])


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
    row = (await session.execute(text("SELECT id,email,hashed_password,role,department_code,regulation_year,is_active FROM users WHERE lower(email)=lower(:email)"),
                                 {"email": str(body.email)})).mappings().first()
    if row is None or not row["is_active"] or not verify_password(body.password, row["hashed_password"]):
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
    await session.execute(text("UPDATE users SET is_active=:active,updated_at=now() WHERE id=:id"),{"active":active,"id":user_id})
    if not active: await session.execute(text("UPDATE auth_sessions SET revoked_at=now() WHERE user_id=:id AND revoked_at IS NULL"),{"id":user_id})
    await session.execute(text("INSERT INTO audit_log(id,user_id,action,entity_type,entity_id,context,request_id) VALUES(:id,:actor,'user.active_changed','user',:entity,CAST(:context AS jsonb),:request)"),{"id":uuid4(),"actor":actor["id"],"entity":user_id,"context":json.dumps({"active":active}),"request":request.state.request_id})
    await session.commit()
    return {"id":str(user_id),"is_active":active,"request_id":str(request.state.request_id)}
