"""SQL access rules shared by every route that returns institutional data.

All clauses use the document alias `d`. Request filters may narrow these rules
but never replace them.
"""
from typing import Any
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

PUBLISHED = "d.permitted_roles ? 'public'"
SEARCHABLE = "d.status IN ('indexed','text_extracted')"


def scope(user: dict) -> tuple[str, dict]:
    return ("(d.permitted_roles ? :role) AND (d.permitted_departments IS NULL OR d.permitted_departments ? :department) "
            "AND (:role <> 'department_admin' OR :department <> '')",
            {"role": user["role"], "department": user.get("department_code") or ""})


def notice_visibility_clause() -> str:
    return """(d.doc_type <> 'notice' OR EXISTS (
        SELECT 1 FROM notices n WHERE n.document_id=d.id AND n.is_active
          AND (n.expiry_date IS NULL OR n.expiry_date>=current_date)
          AND (n.audience_scope->'roles' IS NULL OR n.audience_scope->'roles' ? :role)
          AND (n.audience_scope->'departments' IS NULL OR n.audience_scope->'departments' ? :department)
          AND (n.audience_scope->'years' IS NULL OR n.audience_scope->'years' ? :regulation_year)))"""


def curriculum_metadata_scope(user: dict, column: str) -> tuple[list[str], dict[str, Any]]:
    """Department and regulation limits for curriculum text, read from a JSONB metadata column."""
    clauses: list[str] = []
    params: dict[str, Any] = {}
    if user["role"] == "department_admin":
        if user.get("department_code"):
            clauses.append(f"({PUBLISHED} OR {column}->>'department_code'=:scope_department)")
            params["scope_department"] = user["department_code"]
        else:
            clauses.append("1=0")
    elif user["role"] in ("student", "faculty"):
        for key, name in (("department_code", "scope_department"), ("regulation_year", "scope_regulation")):
            if user.get(key):
                # A document published to everyone is open to other programmes too.
                clauses.append(f"({PUBLISHED} OR {column}->>'{key}' IS NULL OR {column}->>'{key}'=:{name})")
                params[name] = user[key]
    return clauses, params


def course_scope(user: dict) -> tuple[list[str], dict[str, Any]]:
    """Limits for structured course rows (alias `c`) joined to their document (alias `d`)."""
    base, params = scope(user)
    clauses = [base, SEARCHABLE]
    if user["role"] != "platform_admin":
        if user.get("department_code"):
            clauses.append(f"({PUBLISHED} OR c.department_code=:user_department)")
            params["user_department"] = user["department_code"]
        if user.get("regulation_year") and user["role"] in ("student", "faculty"):
            clauses.append(f"({PUBLISHED} OR c.regulation_year=:user_regulation)")
            params["user_regulation"] = user["regulation_year"]
    return clauses, params


def timetable_scope(user: dict) -> tuple[str, dict[str, Any]]:
    """Published class timetables are open to everyone; other entries follow their visibility and department."""
    published = f"EXISTS (SELECT 1 FROM documents d WHERE d.id=t.document_id AND {PUBLISHED} AND {SEARCHABLE})"
    if user["role"] == "public":
        return published, {}
    own = ["(t.visibility->'roles' IS NULL OR t.visibility->'roles' ? :role)",
           "(t.visibility->'departments' IS NULL OR t.visibility->'departments' ? :department)",
           f"(t.document_id IS NULL OR EXISTS (SELECT 1 FROM documents d WHERE d.id=t.document_id AND {SEARCHABLE}))"]
    if user["role"] == "department_admin" or (user["role"] in ("student", "faculty") and user.get("department_code")):
        own.append("t.department_code=:department")
    return f"({published} OR ({' AND '.join(own)}))", {"role": user["role"], "department": user.get("department_code") or ""}


def ensure_department_document(document: dict, user: dict) -> None:
    if user["role"] == "department_admin":
        allowed = document.get("permitted_departments")
        if not user.get("department_code") or allowed is None or user["department_code"] not in allowed:
            raise HTTPException(403, detail={"code": "FORBIDDEN", "message": "Document is outside your department"})


async def readable_document(session: AsyncSession, user: dict, document_id: UUID) -> dict:
    """Return a document whose original the user may open, or raise 404.

    Administrators may open documents they manage in any state, because review
    happens before publication. Everyone else needs the search permissions.
    """
    row = (await session.execute(text("SELECT * FROM documents WHERE id=:id"), {"id": document_id})).mappings().first()
    not_found = HTTPException(404, detail={"code": "DOCUMENT_NOT_FOUND", "message": "Document not found"})
    if row is None:
        raise not_found
    if user["role"] == "platform_admin" or (
            user["role"] == "department_admin" and user.get("department_code")
            and user["department_code"] in (row["permitted_departments"] or [])):
        return dict(row)
    base, params = scope(user)
    curriculum, extra = curriculum_metadata_scope(user, "d.metadata")
    where = [base, SEARCHABLE, notice_visibility_clause(), "d.id=:id"]
    if curriculum:
        where.append(f"(d.doc_type<>'curriculum' OR ({' AND '.join(curriculum)}))")
    allowed = await session.scalar(text("SELECT 1 FROM documents d WHERE " + " AND ".join(where)),
                                   {**params, **extra, "id": document_id,
                                    "regulation_year": user.get("regulation_year") or ""})
    if allowed is None:
        raise not_found
    return dict(row)
