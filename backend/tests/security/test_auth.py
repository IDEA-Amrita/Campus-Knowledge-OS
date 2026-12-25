import asyncio
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import jwt
import pytest
from sqlalchemy import select, update

from app.core.config import get_settings
from app.models import AuditLog, User
from scripts.seed import ACCOUNTS, PASSWORD


@pytest.mark.parametrize("account", ACCOUNTS, ids=lambda account: account[0])
async def test_every_seeded_account_signs_in(client, sign_in, account):
    session = await sign_in(account[0])
    profile = (await client.get("/auth/me", headers=session["headers"])).json()["user"]
    assert (profile["role"], profile["department_code"], profile["batch_year"]) == (account[2], account[3], account[5])
    assert "hashed_password" not in profile


async def test_wrong_password_and_unknown_account_look_the_same(client):
    answers = [
        await client.post("/auth/login", json={"email": email, "password": "wrong"})
        for email in ("student.cse@amrita.edu", "nobody@amrita.edu")
    ]
    assert [answer.status_code for answer in answers] == [401, 401]
    assert answers[0].json()["message"] == answers[1].json()["message"]


async def test_guessing_is_limited_even_in_parallel(client):
    body = {"email": "student.cse@amrita.edu", "password": "wrong"}
    codes = [r.status_code for r in await asyncio.gather(*(client.post("/auth/login", json=body) for _ in range(9)))]
    assert codes.count(401) == 5 and codes.count(429) == 4
    blocked = await client.post("/auth/login", json={**body, "password": PASSWORD})
    assert blocked.status_code == 429 and int(blocked.headers["Retry-After"]) > 0


def forged(**changes) -> str:
    now = datetime.now(UTC)
    claims = {"sub": str(uuid4()), "type": "access", "jti": "x", "iat": now, "exp": now + timedelta(hours=1), **changes}
    return jwt.encode(claims, get_settings().jwt_secret_key.get_secret_value(), algorithm="HS256")


async def test_bad_tokens_are_refused(client, sign_in):
    session = await sign_in("student.cse@amrita.edu")
    user_id = session["user"]["id"]
    now = datetime.now(UTC)
    tokens = {
        "garbage": "abc",
        "unsigned": jwt.encode(
            {"sub": user_id, "type": "access", "jti": "x", "iat": now, "exp": now + timedelta(1)}, None, "none"
        ),
        "other key": jwt.encode(
            {"sub": user_id, "type": "access", "jti": "x", "iat": now, "exp": now + timedelta(1)}, "k" * 40, "HS256"
        ),
        "expired": forged(sub=user_id, exp=now - timedelta(minutes=1)),
        "unknown user": forged(),
        "refresh used as access": session["refresh_token"],
    }
    for name, token in tokens.items():
        response = await client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
        assert response.status_code == 401, name
    assert (await client.get("/auth/me")).status_code == 401


async def test_refresh_tokens_work_once(client, sign_in):
    session = await sign_in("student.cse@amrita.edu")
    body = {"refresh_token": session["refresh_token"]}
    codes = [r.status_code for r in await asyncio.gather(*(client.post("/auth/refresh", json=body) for _ in range(4)))]
    assert sorted(codes) == [200, 401, 401, 401]
    assert (await client.post("/auth/refresh", json={"refresh_token": session["access_token"]})).status_code == 401


async def test_signing_out_ends_both_tokens(client, sign_in):
    session = await sign_in("student.cse@amrita.edu")
    refresh = {"refresh_token": session["refresh_token"]}
    assert (await client.post("/auth/logout", json=refresh, headers=session["headers"])).status_code == 204
    assert (await client.get("/auth/me", headers=session["headers"])).status_code == 401
    assert (await client.post("/auth/refresh", json=refresh)).status_code == 401


async def test_a_disabled_account_loses_access_at_once(client, sign_in, db):
    session = await sign_in("student.ece@amrita.edu")
    try:
        await db.execute(update(User).where(User.email == "student.ece@amrita.edu").values(is_active=False))
        await db.commit()
        assert (await client.get("/auth/me", headers=session["headers"])).status_code == 401
        assert (await client.post("/auth/refresh", json={"refresh_token": session["refresh_token"]})).status_code == 401
    finally:
        await db.execute(update(User).where(User.email == "student.ece@amrita.edu").values(is_active=True))
        await db.commit()


async def test_audit_rows_hold_no_secrets(client, sign_in, db):
    session = await sign_in("faculty.cse@amrita.edu")
    row = await db.scalar(select(AuditLog).where(AuditLog.request_id == session["request_id"]))
    assert row.action == "auth.login" and row.context == {}
