import asyncio
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import jwt
import pytest
from pydantic import ValidationError
from sqlalchemy import delete, select, update

from app.core.config import Settings, get_settings
from app.models import AuditLog, User
from scripts import accounts
from scripts.seed import ACCOUNTS, PASSWORD


@pytest.mark.parametrize("account", ACCOUNTS, ids=lambda account: account[0])
async def test_every_seeded_account_signs_in(client, sign_in, account):
    session = await sign_in(account[0])
    profile = (await client.get("/auth/me", headers=session["headers"])).json()["user"]
    assert (profile["role"], profile["department_code"], profile["batch_year"]) == (account[2], account[3], account[5])
    assert "hashed_password" not in profile


async def test_the_published_password_opens_nothing_on_the_public_address(client, db):
    body = {"email": "admin@amrita.edu", "password": PASSWORD}
    assert (await client.post("/auth/login", json=body, headers={"X-Public-Site": "1"})).status_code == 403
    assert (await client.post("/auth/login", json=body)).status_code == 200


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


async def test_changing_a_password_signs_out_other_devices(client, sign_in, db):
    email = "faculty.cse@amrita.edu"
    before = await db.scalar(select(User.hashed_password).where(User.email == email))
    here, elsewhere = await sign_in(email), await sign_in(email)

    async def change(current, new):
        body = {"current_password": current, "new_password": new}
        return await client.post("/auth/password", json=body, headers=here["headers"])

    try:
        assert (await change("wrong", "a new long password")).status_code == 422
        assert (await change(PASSWORD, "short")).status_code == 422
        assert (await change(PASSWORD, PASSWORD)).status_code == 422
        changed = await change(PASSWORD, "a new long password")
        assert changed.status_code == 200
        fresh = {"Authorization": f"Bearer {changed.json()['access_token']}"}
        assert (await client.get("/auth/me", headers=fresh)).status_code == 200
        for old in (here, elsewhere):
            assert (await client.get("/auth/me", headers=old["headers"])).status_code == 401
            body = {"refresh_token": old["refresh_token"]}
            assert (await client.post("/auth/refresh", json=body)).status_code == 401
        old_password = await client.post("/auth/login", json={"email": email, "password": PASSWORD})
        assert old_password.status_code == 401
    finally:
        await db.execute(update(User).where(User.email == email).values(hashed_password=before))
        await db.commit()


async def test_the_current_password_cannot_be_guessed(client, sign_in):
    session = await sign_in("student.ece@amrita.edu")
    body = {"current_password": "wrong", "new_password": "a new long password"}
    codes = [(await client.post("/auth/password", json=body, headers=session["headers"])).status_code for _ in range(6)]
    assert codes == [422] * 5 + [429]


async def test_accounts_are_managed_from_the_command_line(client, db, tmp_path):
    people = tmp_path / "people.csv"
    people.write_text(
        "email,full_name,role,department_code,regulation_year,batch_year\n"
        "New.Student@amrita.edu,New Student,student,cse,2023,2024\nstudent.cse@amrita.edu,X,platform_admin,,,\n",
        encoding="utf-8",
    )
    made = await accounts.add(db, accounts.read_people(people))
    assert list(made) == ["new.student@amrita.edu"]  # An existing account keeps its role.
    email, password = next(iter(made.items()))

    async def login(password):
        return await client.post("/auth/login", json={"email": email, "password": password})

    session = (await login(password)).json()
    assert (session["user"]["role"], session["user"]["department_code"]) == ("student", "CSE")
    headers = {"Authorization": f"Bearer {session['access_token']}"}
    await accounts.change(db, email, "disable")
    assert (await login(password)).status_code == 401
    await accounts.change(db, email, "enable")
    assert (await client.get("/auth/me", headers=headers)).status_code == 401
    replaced = await accounts.change(db, email, "reset")
    assert (await login(password)).status_code == 401 and (await login(replaced)).status_code == 200
    people.write_text("email,full_name,role\nnot-an-email,Y,king\n", encoding="utf-8")
    with pytest.raises(SystemExit, match="Line 2: check email, role"):
        accounts.read_people(people)
    await db.execute(delete(User).where(User.email == email))
    await db.commit()


@pytest.mark.parametrize(
    ("changes", "fine"),
    [
        ({}, True),
        ({"postgres_url": "postgresql+asyncpg://u:campusos_dev_password@db/x"}, False),
        ({"allowed_origins": "http://localhost:3000"}, False),
        ({"jwt_secret_key": "change-me"}, False),
    ],
)
def test_production_refuses_development_settings(changes, fine):
    values = {
        "app_env": "production",
        "postgres_url": "postgresql+asyncpg://u:own@db/x",
        "allowed_origins": "https://campus.example",
        "jwt_secret_key": "k" * 40,
    } | changes
    with nullcontext() if fine else pytest.raises(ValidationError):
        Settings(_env_file=None, **values)
