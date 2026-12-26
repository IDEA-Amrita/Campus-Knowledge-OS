from itertools import count
from uuid import UUID

import pytest
from sqlalchemy import delete, select, text, update
from sqlalchemy.exc import DBAPIError

from app.models import AuditLog, Document, Notice, User
from app.schemas.auth import CurrentUser
from app.services.rbac import get_permitted_document_ids

ROLES = {
    "student": "student.cse@amrita.edu",
    "faculty": "faculty.cse@amrita.edu",
    "department_admin": "deptadmin.cse@amrita.edu",
    "platform_admin": "admin@amrita.edu",
}
_number = count(1)


@pytest.mark.parametrize(
    ("path", "allowed"),
    [
        ("/auth/me", set(ROLES)),
        ("/admin/documents", {"faculty", "department_admin", "platform_admin"}),
        ("/admin/notices/pending", {"department_admin", "platform_admin"}),
        ("/admin/audit-log", {"platform_admin"}),
    ],
)
async def test_each_route_checks_the_role(client, sign_in, path, allowed):
    assert (await client.get(path)).status_code == 401
    for role, email in ROLES.items():
        response = await client.get(path, headers=(await sign_in(email))["headers"])
        assert response.status_code == (200 if role in allowed else 403), role


@pytest.fixture
async def documents(db):
    """One document per access rule, removed afterwards."""

    async def add(name, doc_type="curriculum", notice=None, **values):
        document = Document(
            filename=name,
            storage_path=name,
            sha256_hash=f"{next(_number):064d}",
            doc_type=doc_type,
            **{"status": "indexed", **values},
        )
        db.add(document)
        await db.flush()
        if notice:
            db.add(Notice(document_id=document.id, title=name, status=notice))
        return document.id

    made = {
        "everyone": await add("everyone"),
        "cse": await add("cse", permitted_departments=["CSE"]),
        "ece": await add("ece", permitted_departments=["ECE"]),
        "staff": await add("staff", permitted_roles=["faculty", "platform_admin"]),
        "unfinished": await add("unfinished", status="processing"),
        "live notice": await add("live notice", "notice", "active"),
        "waiting notice": await add("waiting notice", "notice", "pending_verification"),
        "replaced notice": await add("replaced notice", "notice", "superseded"),
        "notice without a record": await add("notice without a record", "notice"),
    }
    await db.commit()
    yield made
    await db.execute(delete(Document).where(Document.id.in_(made.values())))
    await db.commit()


@pytest.mark.parametrize(
    ("email", "expected"),
    [
        ("student.cse@amrita.edu", {"everyone", "cse", "live notice"}),
        ("student.ece@amrita.edu", {"everyone", "ece", "live notice"}),
        ("faculty.cse@amrita.edu", {"everyone", "cse", "staff", "live notice"}),
        ("deptadmin.cse@amrita.edu", {"everyone", "cse", "live notice"}),
        ("admin@amrita.edu", {"everyone", "cse", "ece", "staff", "live notice"}),
    ],
)
async def test_readers_get_only_permitted_documents(db, documents, email, expected):
    user = CurrentUser.model_validate(await db.scalar(select(User).where(User.email == email)))
    names = {value: key for key, value in documents.items()}
    assert {names[item] for item in await get_permitted_document_ids(db, user)} == expected
    assert {names[item] for item in await get_permitted_document_ids(db, user, "notice")} == {"live notice"}


async def test_an_account_without_a_department_gets_no_department_documents(db, documents):
    user = CurrentUser(
        id=UUID(int=0),
        email="x@amrita.edu",
        full_name="X",
        role="student",
        department_code=None,
        regulation_year=None,
        batch_year=None,
    )
    assert set(await get_permitted_document_ids(db, user)) == {documents["everyone"], documents["live notice"]}


async def test_department_administrators_manage_only_their_own(client, sign_in, documents):
    seen = await client.get("/admin/documents", headers=(await sign_in(ROLES["department_admin"]))["headers"])
    assert {item["filename"] for item in seen.json()["items"]} == {"cse"}
    teacher = await client.get("/admin/documents", headers=(await sign_in(ROLES["faculty"]))["headers"])
    assert teacher.json()["items"] == []  # Teachers follow only what they added themselves.
    everything = await client.get("/admin/documents", headers=(await sign_in(ROLES["platform_admin"]))["headers"])
    assert everything.json()["total"] == len(documents)


async def test_audit_log_can_be_filtered(client, sign_in):
    session = await sign_in(ROLES["platform_admin"])
    query = {"action": "auth.login", "user_id": session["user"]["id"], "from": "2020-01-01T00:00:00Z"}
    found = (await client.get("/admin/audit-log", params=query, headers=session["headers"])).json()
    assert found["total"] >= 1 and {item["user_email"] for item in found["items"]} == {ROLES["platform_admin"]}
    assert {item["entity_name"] for item in found["items"]} == {ROLES["platform_admin"]}
    for account, some in (("ADMIN@", True), ("nobody", False), ("%", False)):
        listed = await client.get("/admin/audit-log", params={"account": account}, headers=session["headers"])
        assert bool(listed.json()["total"]) == some, account
    old = {**query, "to": "2021-01-01T00:00:00Z"}
    assert (await client.get("/admin/audit-log", params=old, headers=session["headers"])).json()["total"] == 0


async def test_audit_rows_cannot_be_changed_or_removed(client, sign_in, db):
    await sign_in(ROLES["student"])
    for statement in (update(AuditLog).values(action="changed"), delete(AuditLog), text("TRUNCATE audit_log")):
        with pytest.raises(DBAPIError, match="audit_log is write-once"):
            await db.execute(statement)
        await db.rollback()


async def test_removing_a_user_keeps_their_audit_rows(db):
    user = User(email="leaver@amrita.edu", full_name="Leaver", hashed_password="x", role="student")
    db.add(user)
    await db.flush()
    db.add(AuditLog(action="test.leaver", user_id=user.id))
    await db.commit()
    await db.execute(delete(User).where(User.id == user.id))
    await db.commit()
    row = await db.scalar(select(AuditLog).where(AuditLog.action == "test.leaver"))
    assert row is not None and row.user_id is None
