import json
import math
import re
from datetime import date, datetime, time, timedelta
from typing import Any, Literal
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import PUBLIC_USER, current_user, discovery_user, optional_user, require_roles
from app.core.config import get_settings
from app.core.database import get_session
from app.services import access
from app.services.visitor_limit import limit_visitor
from app.services.access import SEARCHABLE, course_scope, timetable_scope
from app.services.ai import answer_from_evidence, embed_texts
from app.services.course_facts import answer_course_question
from app.services.exam_facts import answer_exam_question
from app.services.retrieval import hybrid_search, query_vector
from app.services.student_language import with_course_names, with_plain_semester
from app.services.timetable_facts import answer_timetable_question

router = APIRouter(tags=["knowledge"])
admin = require_roles("department_admin", "platform_admin")
platform_admin = require_roles("platform_admin")


class ChunkItem(BaseModel):
    ordinal: int = Field(ge=0)
    content: str = Field(min_length=1)
    chunk_type: str = "general"
    page_number: int | None = Field(default=None, ge=1)
    section: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    embedding: list[float] | None = None
    embedding_model: str | None = None


class ChunkBatch(BaseModel):
    version_id: UUID
    chunks: list[ChunkItem] = Field(min_length=1, max_length=500)


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    module: Literal["curriculum", "notice", "pyq", "campus", "auto"] = "auto"
    filters: dict[str, Any] = Field(default_factory=dict)
    query_embedding: list[float] | None = None
    limit: int = Field(default=10, ge=1, le=50)


class PYQSearchRequest(BaseModel):
    query: str = Field(default="", max_length=2000)
    subject_code: str | None = None
    academic_year_from: int | None = None
    academic_year_to: int | None = None
    exam_type: str | None = None
    marks_min: int | None = Field(default=None, ge=0)
    branches: list[str] | None = None
    semester: int | None = Field(default=None, ge=1, le=12)
    unit_number: int | None = Field(default=None, ge=1)
    limit: int = Field(default=20, ge=1, le=100)


class NoticeCorrections(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str | None = Field(default=None, min_length=1, max_length=500)
    issuing_authority: str | None = Field(default=None, max_length=255)
    issue_date: date | None = None
    effective_date: date | None = None
    expiry_date: date | None = None
    audience_scope: dict[str, Any] | None = None
    supersedes_id: UUID | None = None


class NoticeActionCorrection(BaseModel):
    id: UUID
    action_description: str | None = Field(default=None, min_length=1, max_length=4000)
    deadline: date | None = None


class NoticeVerification(BaseModel):
    action: Literal["approve", "reject"]
    corrections: NoticeCorrections = Field(default_factory=NoticeCorrections)
    action_corrections: list[NoticeActionCorrection] = Field(default_factory=list, max_length=500)
    verified_action_ids: list[UUID] = Field(default_factory=list)
    # Actions the reviewer read in the original that extraction missed.
    added_actions: list["NoticeActionItem"] = Field(default_factory=list, max_length=100)
    rejection_reason: str | None = Field(default=None, max_length=2000)


class NoticeActionItem(BaseModel):
    action_description: str = Field(min_length=1, max_length=4000)
    deadline: date | None = None


class CourseRecord(BaseModel):
    course_code: str = Field(min_length=1, max_length=30)
    course_name: str = Field(min_length=1, max_length=255)
    lecture_hours: int | None = Field(default=None, ge=0, le=100)
    tutorial_hours: int | None = Field(default=None, ge=0, le=100)
    practical_hours: int | None = Field(default=None, ge=0, le=100)
    credits: int | None = Field(default=None, ge=0, le=100)
    course_type: Literal["core","PE","NPE","audit","mandatory"] | None = None
    semester: int | None = Field(default=None, ge=1, le=12)
    regulation_year: str | None = None
    department_code: str | None = None
    elective_group_id: str | None = None
    prerequisites_raw: str | None = None
    prerequisites: list[str] = Field(default_factory=list)
    source_page: int | None = Field(default=None, ge=1)


class CurriculumImport(BaseModel):
    courses: list[CourseRecord] = Field(min_length=1, max_length=1000)


class QuestionRecord(BaseModel):
    question_number: str | None = None
    sub_question: str | None = None
    question_text: str = Field(min_length=1)
    marks: int | None = Field(default=None, ge=0, le=100)
    is_or_alternative: bool = False
    page_number: int | None = Field(default=None, ge=1)
    bbox: dict[str, float] | None = None
    topic_tag: str | None = None
    unit_number: int | None = Field(default=None, ge=1)
    embedding: list[float] | None = None
    parent_index: int | None = None

    @model_validator(mode="after")
    def validate_bbox(self):
        if self.bbox is not None:
            if set(self.bbox) != {"x0", "y0", "x1", "y1"} or not all(math.isfinite(value) for value in self.bbox.values()):
                raise ValueError("bbox must contain finite x0, y0, x1, and y1 coordinates")
            if self.bbox["x1"] < self.bbox["x0"] or self.bbox["y1"] < self.bbox["y0"]:
                raise ValueError("bbox maximum coordinates must not precede minimum coordinates")
        return self


class PYQPaperImport(BaseModel):
    subject_code: str | None = None
    subject_name: str | None = None
    branch: str | None = None
    regulation_year: str | None = None
    academic_year: int | None = Field(default=None, ge=1900, le=2200)
    exam_type: Literal["mid_semester","end_semester","supplementary","model","other"] | None = None
    semester: int | None = Field(default=None, ge=1, le=12)
    questions: list[QuestionRecord] = Field(min_length=1, max_length=1000)

    @model_validator(mode="after")
    def validate_parent_order(self):
        for index, question in enumerate(self.questions):
            if question.parent_index is not None and not 0 <= question.parent_index < index:
                raise ValueError("parent_index must reference an earlier question in the batch")
        return self


class NoticeImport(BaseModel):
    title: str = Field(min_length=1, max_length=500)
    issuing_authority: str | None = None
    issue_date: date | None = None
    effective_date: date | None = None
    expiry_date: date | None = None
    audience_scope: dict[str, Any] = Field(default_factory=dict)
    supersedes_id: UUID | None = None
    actions: list[NoticeActionItem] = Field(default_factory=list, max_length=500)

    @model_validator(mode="after")
    def validate_notice_dates(self):
        if self.issue_date and self.effective_date and self.effective_date < self.issue_date:
            raise ValueError("effective_date cannot precede issue_date")
        if self.effective_date and self.expiry_date and self.expiry_date < self.effective_date:
            raise ValueError("expiry_date cannot precede effective_date")
        return self


_scope = access.scope
_notice_visibility_clause = access.notice_visibility_clause
_ensure_department_document = access.ensure_department_document


def _curriculum_chunk_filters(user: dict, filters: dict[str, Any]) -> tuple[list[str], dict[str, Any]]:
    clauses, params = access.curriculum_metadata_scope(user, "c.metadata")
    return _add_metadata_filters(clauses, params, filters)


def _add_metadata_filters(clauses: list[str], params: dict[str, Any], filters: dict[str, Any]):
    for key in ("department_code", "regulation_year", "semester"):
        if filters.get(key) is not None:
            clauses.append(f"c.metadata->>'{key}'=:filter_{key}")
            params[f"filter_{key}"] = str(filters[key])
    return clauses, params


async def _audit(session: AsyncSession, request: Request, user: dict, action: str, entity_type: str,
                 entity_id: UUID | None, context: dict[str, Any]) -> None:
    await session.execute(text("""
        INSERT INTO audit_log(id,user_id,action,entity_type,entity_id,context,request_id)
        VALUES(:id,:user,:action,:type,:entity,CAST(:context AS jsonb),:request)
    """), {"id": uuid4(), "user": user["id"], "action": action, "type": entity_type, "entity": entity_id,
           "context": json.dumps(context, default=str), "request": getattr(request.state, "request_id", None)})


def _authorized_citations(sources: list[dict], citation_chunk_ids: list[str]) -> list[dict]:
    allowed = {str(source["chunk_id"]): source for source in sources}
    unique_ids = dict.fromkeys(item for item in citation_chunk_ids if item in allowed)
    return [allowed[item] for item in unique_ids]


def _dedupe_notice_actions(actions: list[NoticeActionItem]) -> list[NoticeActionItem]:
    """Retain the first action for each case and whitespace normalized description."""
    seen: set[str] = set()
    result: list[NoticeActionItem] = []
    for action in actions:
        description = " ".join(action.action_description.split())
        identity = description.casefold()
        if identity and identity not in seen:
            seen.add(identity)
            result.append(action.model_copy(update={"action_description": description}))
    return result


def _restrict_department_scope(scope: dict[str, Any], user: dict) -> dict[str, Any]:
    """Validate audience fields and constrain department-admin records to their scope."""
    if scope.get("public") is not None and not isinstance(scope.get("public"),bool):
        raise HTTPException(422,detail={"code":"INVALID_SCOPE","message":"public must be a boolean"})
    roles=scope.get("roles")
    departments=scope.get("departments")
    known_roles={"student","faculty","department_admin","platform_admin"}
    if roles is not None and (not isinstance(roles,list) or not all(isinstance(role,str) and role in known_roles for role in roles)):
        raise HTTPException(422,detail={"code":"INVALID_SCOPE","message":"roles must be a list of recognized roles"})
    if departments is not None and (not isinstance(departments,list) or not all(isinstance(department,str) and department.strip() for department in departments)):
        raise HTTPException(422,detail={"code":"INVALID_SCOPE","message":"departments must be a list of non-empty department codes"})
    if user["role"] != "department_admin":
        return scope
    department = user.get("department_code")
    requested = departments
    if not department or scope.get("public") is True or (requested is not None and department not in requested):
        raise HTTPException(403, detail={"code":"FORBIDDEN", "message":"Department administrators may only publish within their department"})
    return {**scope, "public": False, "departments": [department]}


@router.post("/admin/documents/{document_id}/chunks", dependencies=[Depends(admin)])
async def store_chunks(document_id: UUID, body: ChunkBatch, request: Request,
                       user: dict = Depends(admin), session: AsyncSession = Depends(get_session)):
    document=(await session.execute(text("SELECT permitted_departments FROM documents WHERE id=:document"),{"document":document_id})).mappings().first()
    if document is None: raise HTTPException(404,detail={"code":"DOCUMENT_NOT_FOUND","message":"Document not found"})
    _ensure_department_document(document,user)
    exists = (await session.execute(text("SELECT 1 FROM document_versions WHERE id=:version AND document_id=:document"),
                                    {"version": body.version_id, "document": document_id})).first()
    if exists is None:
        raise HTTPException(404, detail={"code": "DOCUMENT_VERSION_NOT_FOUND", "message": "Version does not belong to this document"})
    dimensions = get_settings().embedding_dimensions
    for chunk in body.chunks:
        if chunk.embedding is not None and len(chunk.embedding) != dimensions:
            raise HTTPException(422, detail={"code": "EMBEDDING_DIMENSION_MISMATCH", "message": f"Expected {dimensions} vector values"})
        if chunk.embedding is not None and not all(math.isfinite(value) for value in chunk.embedding):
            raise HTTPException(422, detail={"code":"INVALID_EMBEDDING","message":"Embedding values must be finite numbers"})
        embedding = "[" + ",".join(str(float(value)) for value in chunk.embedding) + "]" if chunk.embedding is not None else None
        await session.execute(text("""
            INSERT INTO chunks(id,document_id,version_id,ordinal,chunk_type,content,page_number,section,metadata,embedding,embedding_model)
            VALUES(:id,:document,:version,:ordinal,:kind,:content,:page,:section,CAST(:metadata AS jsonb),CAST(:embedding AS vector),:model)
            ON CONFLICT(version_id,ordinal) DO UPDATE SET chunk_type=EXCLUDED.chunk_type,content=EXCLUDED.content,
              page_number=EXCLUDED.page_number,section=EXCLUDED.section,metadata=EXCLUDED.metadata,
              embedding=EXCLUDED.embedding,embedding_model=EXCLUDED.embedding_model
        """), {"id": uuid4(), "document": document_id, "version": body.version_id,
                "ordinal": chunk.ordinal, "kind": chunk.chunk_type, "content": chunk.content,
                "page": chunk.page_number, "section": chunk.section, "metadata": json.dumps(chunk.metadata),
                "embedding": embedding, "model": chunk.embedding_model})
    semantic_ready = (await session.execute(text("""
        SELECT count(*) > 0 AND bool_and(embedding IS NOT NULL)
        FROM chunks WHERE document_id=:id AND version_id=:version
    """), {"id": document_id, "version": body.version_id})).scalar_one()
    final_status = "indexed" if semantic_ready else "text_extracted"
    await session.execute(text("UPDATE documents SET status=:status,updated_at=now(),error_code=:code,error_message=:error WHERE id=:id"),
        {"status": final_status, "code": None if semantic_ready else "EMBEDDING_FAILED",
         "error": None if semantic_ready else "One or more chunks do not have embeddings", "id": document_id})
    await session.execute(text("""
        UPDATE processing_jobs
        SET status=:job_status, stage=:stage, error_code=:code, error_message=:error,
            finished_at=now()
        WHERE id=(SELECT id FROM processing_jobs WHERE document_id=:id ORDER BY created_at DESC LIMIT 1)
    """), {"id": document_id, "job_status": "completed" if semantic_ready else "failed",
          "stage": "complete" if semantic_ready else "embedding", "code": None if semantic_ready else "EMBEDDING_FAILED",
          "error": None if semantic_ready else "One or more chunks do not have embeddings"})
    await session.execute(text("INSERT INTO audit_log(id,user_id,action,entity_type,entity_id,context,request_id) VALUES(:id,:user,'document.chunks_stored','document',:entity,CAST(:context AS jsonb),:request)"),
                          {"id": uuid4(), "user": user["id"], "entity": document_id,
                           "context": json.dumps({"count": len(body.chunks), "version_id": str(body.version_id),
                                                  "semantic_indexed": semantic_ready}),
                           "request": getattr(request.state, "request_id", None)})
    await session.commit()
    return {"stored": len(body.chunks), "status": final_status, "semantic_indexed": semantic_ready,
            "request_id": str(request.state.request_id)}


PASSAGES = "chunks c JOIN documents d ON d.id=c.document_id JOIN document_versions v ON v.id=c.version_id"
PASSAGE_COLUMNS = ("c.id AS chunk_id,c.content,c.chunk_type,c.page_number,c.section,c.metadata,d.id AS document_id,"
                   "COALESCE(d.metadata->>'title',d.filename) AS document_name,d.doc_type,d.metadata->'source' AS source,v.version_number")
# Schedules and lists of up to this many passages are read whole, so an answer never lists only part of them.
WHOLE_DOCUMENT_PASSAGES = 6
WHOLE_DOCUMENTS = 2


def _passage_scope(user: dict, module: str, filters: dict[str, Any]) -> tuple[list[str], dict[str, Any]]:
    """Passages the reader may see, from the latest version of each document."""
    scope, params = _scope(user)
    params["regulation_year"] = user.get("regulation_year") or ""
    # Notice audience rules apply to every module. Document permissions are a
    # separate outer scope and do not replace the notice audience.
    where = [scope, SEARCHABLE, _notice_visibility_clause(),
             "v.version_number=(SELECT max(latest.version_number) FROM document_versions latest WHERE latest.document_id=d.id)"]
    if module != "auto":
        where.append("d.doc_type=:doc_type")
        params["doc_type"] = module
    curriculum, curriculum_params = access.curriculum_metadata_scope(user, "c.metadata")
    if curriculum:
        where.append(f"(d.doc_type<>'curriculum' OR ({' AND '.join(curriculum)}))")
        params.update(curriculum_params)
    _add_metadata_filters(where, params, filters)
    return where, params


async def _with_whole_documents(session: AsyncSession, user: dict, body: "AskRequest", found: list[dict]) -> list[dict]:
    """Add the remaining passages of the best matching short campus documents, under the same access rules."""
    best = list(dict.fromkeys(item["document_id"] for item in found if item["doc_type"] == "campus"))[:WHOLE_DOCUMENTS]
    if not best:
        return found
    where, params = _passage_scope(user, body.module, body.filters)
    rows = (await session.execute(text(f"""
        SELECT {PASSAGE_COLUMNS} FROM {PASSAGES} WHERE {' AND '.join(where)} AND d.id=ANY(CAST(:whole AS uuid[]))
          AND (SELECT count(*) FROM chunks other WHERE other.version_id=v.id)<=:most ORDER BY d.id,c.ordinal
    """), {**params, "whole": best, "most": WHOLE_DOCUMENT_PASSAGES})).mappings().all()
    known = {item["chunk_id"] for item in found}
    return found + [dict(row) for row in rows if row["chunk_id"] not in known]


async def retrieve_chunks(session: AsyncSession, user: dict, query: str, module: str, filters: dict[str, Any],
                          limit: int, embedding: list[float] | None) -> list[dict]:
    """Authorized passages from the latest version of each document."""
    where, params = _passage_scope(user, module, filters)
    return await hybrid_search(
        session, key="chunk_id", words="c.search_text", embedding="c.embedding", where=where, params=params, query=query,
        vector=embedding, limit=limit, strict_short=True,
        columns=PASSAGE_COLUMNS, source=PASSAGES)


@router.post("/search")
async def search(body: SearchRequest, request: Request, user: dict = Depends(discovery_user),
                 session: AsyncSession = Depends(get_session)):
    degraded = False
    if body.query_embedding is None:
        body.query_embedding, degraded = await query_vector(body.query, embed_texts)
    elif len(body.query_embedding) != get_settings().embedding_dimensions:
        raise HTTPException(422, detail={"code": "EMBEDDING_DIMENSION_MISMATCH", "message": "Query vector has the wrong dimension"})
    elif not all(math.isfinite(value) for value in body.query_embedding):
        raise HTTPException(422,detail={"code":"INVALID_EMBEDDING","message":"Query vector values must be finite"})
    rows = await retrieve_chunks(session, user, body.query, body.module, body.filters, body.limit, body.query_embedding)
    request_id = getattr(request.state, "request_id", uuid4())
    await session.execute(text("INSERT INTO audit_log(id,user_id,action,entity_type,context,request_id) VALUES(:id,:user,'query.executed','search',CAST(:context AS jsonb),:request)"),
                          {"id": uuid4(), "user": user["id"], "context": json.dumps({"module": body.module, "result_count": len(rows)}), "request": request_id})
    await session.commit()
    return {"results": rows, "retrieval_mode": "hybrid" if body.query_embedding is not None else "lexical",
            "degraded": degraded, "request_id": str(request_id)}


class AskRequest(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    module: Literal["curriculum", "notice", "pyq", "campus", "auto"] = "auto"
    filters: dict[str, Any] = Field(default_factory=dict)


async def _notice_context(session: AsyncSession, document_ids: list[UUID]) -> tuple[list[dict], list[str]]:
    """Verification state of the notices behind an answer."""
    rows = (await session.execute(text("""
        SELECT n.id,n.title,n.issue_date,
          COALESCE(jsonb_agg(jsonb_build_object('action',a.action_description,'deadline',a.deadline))
                   FILTER (WHERE a.deadline_verified),'[]'::jsonb) AS verified_actions,
          count(a.id) FILTER (WHERE NOT a.deadline_verified) AS unverified_actions
        FROM notices n LEFT JOIN notice_actions a ON a.notice_id=n.id
        WHERE n.document_id=ANY(CAST(:ids AS uuid[])) GROUP BY n.id
    """), {"ids": document_ids})).mappings().all()
    warnings = [f"\u201c{row['title']}\u201d has actions or dates that an administrator has not verified."
                for row in rows if row["unverified_actions"]]
    return [dict(row) for row in rows], warnings


async def _grounded_answer(body: AskRequest, request: Request, user: dict, session: AsyncSession) -> dict:
    exact, kind = None, "timetable"
    if body.module in {"auto", "campus"}:
        exact = await answer_timetable_question(session, user, body.query)
        if exact is None:
            exact, kind = await answer_exam_question(session, user, body.query), "exam_schedule"
    question = body.query if exact is not None else await with_course_names(session, user, body.query)
    if exact is None and body.module in {"auto", "curriculum"}:
        exact, kind = await answer_course_question(session, user, with_plain_semester(question), body.filters), "course_facts"
    if exact is not None:
        await session.execute(text("INSERT INTO audit_log(id,user_id,action,entity_type,context,request_id) VALUES(:id,:user,'query.executed',:kind,CAST(:context AS jsonb),:request)"),
            {"id": uuid4(), "user": user["id"], "kind": kind, "context": json.dumps({"module": body.module, "abstained": exact["abstained"]}),
             "request": getattr(request.state, "request_id", None)})
        await session.commit()
        return {"suggestions": [], **exact, "notices": [], "request_id": str(request.state.request_id)}
    found = await search(SearchRequest(query=question, module=body.module, filters=body.filters, limit=8), request, user, session)
    sources = found["results"]
    result = {"answer": None, "abstained": True, "abstention_reason": None, "citations": [], "confidence": None,
              "mode": "sources", "warnings": [], "notices": [], "suggestions": [], "request_id": found["request_id"]}
    result["keyword_only"] = found["degraded"]
    if not sources:
        return {**result, "abstention_reason": "No source you can access matches this question."}
    sources = await _with_whole_documents(session, user, body, sources)
    try:
        generated = await answer_from_evidence(question, sources)
        if generated is None:
            result["abstention_reason"] = "These sources may be related. AI answers are not set up, so read them to confirm."
    except (httpx.HTTPError, ValueError, KeyError):
        # Never surface provider details or an answer that failed validation.
        generated = None
        result["abstention_reason"] = "Matching sources were found, but a reliable answer could not be written. Review the sources below."
    selected = sources
    if generated is not None:
        selected = _authorized_citations(sources, generated.get("citation_chunk_ids", []))
        answer = generated.get("answer")
        if generated.get("abstained", True) or not selected or not answer:
            result["abstention_reason"] = generated.get("abstention_reason") or "The available sources do not support an answer."
            selected = selected or sources[:3]
        else:
            result.update(answer=answer, abstained=False, confidence=generated.get("confidence"), mode="generated")
    result["citations"] = [{"chunk_id": str(item["chunk_id"]), "document_id": str(item["document_id"]),
                            "document_name": item["document_name"], "doc_type": item["doc_type"], "page": item["page_number"],
                            "section": item["section"], "excerpt": item["content"][:1200], "source_url": (item.get("source") or {}).get("url"),
                            "ocr": bool((item["metadata"] or {}).get("ocr"))} for item in selected]
    if any(item["ocr"] for item in result["citations"]):
        result["warnings"].append("Some text was read from a scan and may contain errors. Check the original page.")
    notice_documents = [item["document_id"] for item in selected if item["doc_type"] == "notice"]
    if notice_documents:
        result["notices"], warnings = await _notice_context(session, notice_documents)
        result["warnings"] += warnings
    return result


@router.post("/ask")
async def ask(body: AskRequest, request: Request, user: dict = Depends(discovery_user),
              session: AsyncSession = Depends(get_session)):
    """Exact facts from structured rows, otherwise an answer limited to authorized evidence."""
    if user["id"] is None:
        await limit_visitor(request)
    return await _grounded_answer(body, request, user, session)


class CurriculumQuery(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    regulation_year: str | None = None
    department_code: str | None = None
    semester: int | None = None


@router.post("/curriculum/query")
async def curriculum_query(body: CurriculumQuery, request: Request,
                           user: dict = Depends(discovery_user), session: AsyncSession = Depends(get_session)):
    if user["id"] is None:
        await limit_visitor(request)
    filters={key:value for key,value in {"regulation_year":body.regulation_year,"department_code":body.department_code,"semester":body.semester}.items() if value is not None}
    return await _grounded_answer(AskRequest(query=body.query, module="curriculum", filters=filters), request, user, session)


@router.get("/curriculum/programmes")
async def list_programmes(request: Request, user: dict = Depends(discovery_user), session: AsyncSession = Depends(get_session)):
    """Department and regulation pairs that have course records the reader may see."""
    where, params = course_scope(user)
    rows = (await session.execute(text("""
        SELECT c.department_code,c.regulation_year,count(*) AS courses
        FROM curriculum_courses c JOIN documents d ON d.id=c.document_id
        WHERE """ + " AND ".join(where) + " GROUP BY 1,2 ORDER BY 1,2 DESC"), params)).mappings().all()
    return {"programmes": [dict(row) for row in rows], "request_id": str(request.state.request_id)}


@router.get("/curriculum/courses")
async def list_courses(request: Request, regulation_year: str | None = None, department_code: str | None = None,
                       semester: int | None = None, course_type: str | None = None, course_code: str | None = None,
                       q: str | None = Query(None, max_length=200), document_id: UUID | None = None, verified: bool | None = None,
                       page: int = Query(1, ge=1), limit: int = Query(20, ge=1, le=100),
                       user: dict = Depends(discovery_user), session: AsyncSession = Depends(get_session)):
    where, params = course_scope(user)
    if q and q.strip():
        where.append("(c.course_code ILIKE :pattern OR c.course_name ILIKE :pattern)")
        params["pattern"] = "%" + re.sub(r"([\\%_])", r"\\\1", q.strip()) + "%"
    if document_id:
        where.append("c.document_id=:document_id")
        params["document_id"] = document_id
    if verified is not None:
        where.append("c.verified=:verified")
        params["verified"] = verified
    for key, column, value in (("regulation_year", "c.regulation_year", regulation_year),
                               ("department_code", "c.department_code", department_code),
                               ("semester", "c.semester", semester), ("course_type", "c.course_type", course_type),
                               ("course_code", "c.course_code", course_code)):
        if value is not None:
            where.append(f"{column}=:{key}")
            params[key] = value
    base = f"FROM curriculum_courses c JOIN documents d ON d.id=c.document_id WHERE {' AND '.join(where)}"
    total = (await session.execute(text("SELECT count(*) " + base), params)).scalar_one()
    params.update({"limit": limit, "offset": (page - 1) * limit})
    rows = (await session.execute(text("SELECT c.*,d.filename AS document_name,d.metadata->'source'->>'url' AS source_url " + base + " ORDER BY c.semester NULLS LAST,c.course_code,c.id LIMIT :limit OFFSET :offset"), params)).mappings().all()
    return {"courses": [dict(r) for r in rows], "total": total, "page": page, "limit": limit,
            "request_id": str(request.state.request_id)}


@router.post("/admin/documents/{document_id}/curriculum/courses", dependencies=[Depends(admin)])
async def import_courses(document_id: UUID, body: CurriculumImport, request: Request,
                         user: dict = Depends(admin), session: AsyncSession = Depends(get_session)):
    document=(await session.execute(text("SELECT doc_type,permitted_departments,metadata FROM documents WHERE id=:id"),{"id":document_id})).mappings().first()
    if not document or document["doc_type"]!="curriculum": raise HTTPException(404,detail={"code":"CURRICULUM_DOCUMENT_NOT_FOUND","message":"Curriculum source document not found"})
    _ensure_department_document(document,user)
    count=0
    for course in body.courses:
        source_metadata=document["metadata"] or {}
        department=course.department_code or source_metadata.get("department_code") or user.get("department_code")
        regulation=course.regulation_year or source_metadata.get("regulation_year")
        if not department or not regulation:
            raise HTTPException(422,detail={"code":"COURSE_SCOPE_REQUIRED","message":f"{course.course_code} needs a department_code and regulation_year"})
        if user["role"]=="department_admin" and department!=user.get("department_code"):
            raise HTTPException(403,detail={"code":"FORBIDDEN","message":"Cannot import courses for another department"})
        row=(await session.execute(text("""
          INSERT INTO curriculum_courses(id,document_id,course_code,course_name,lecture_hours,tutorial_hours,practical_hours,credits,course_type,semester,regulation_year,department_code,elective_group_id,prerequisites_raw,source_page,verified)
          VALUES(:id,:doc,:code,:name,:l,:t,:p,:credits,:type,:semester,:regulation,:department,:group_id,:prerequisites,:page,true)
          ON CONFLICT(course_code,regulation_year,department_code,document_id) DO UPDATE SET course_name=EXCLUDED.course_name,
            lecture_hours=EXCLUDED.lecture_hours,tutorial_hours=EXCLUDED.tutorial_hours,practical_hours=EXCLUDED.practical_hours,
            credits=EXCLUDED.credits,course_type=EXCLUDED.course_type,semester=EXCLUDED.semester,
            elective_group_id=EXCLUDED.elective_group_id,prerequisites_raw=EXCLUDED.prerequisites_raw,source_page=EXCLUDED.source_page,verified=true
          RETURNING id
        """),{"id":uuid4(),"doc":document_id,"code":course.course_code,"name":course.course_name,"l":course.lecture_hours,"t":course.tutorial_hours,
             "p":course.practical_hours,"credits":course.credits,"type":course.course_type,"semester":course.semester,
             "regulation":regulation,"department":department,"group_id":course.elective_group_id,
             "prerequisites":course.prerequisites_raw,"page":course.source_page})).scalar_one()
        await session.execute(text("DELETE FROM course_prerequisites WHERE course_id=:id"),{"id":row})
        for prerequisite in dict.fromkeys(course.prerequisites):
            await session.execute(text("INSERT INTO course_prerequisites(id,course_id,prerequisite_code) VALUES(:id,:course,:code)"),{"id":uuid4(),"course":row,"code":prerequisite})
        count+=1
    await session.execute(text("INSERT INTO audit_log(id,user_id,action,entity_type,entity_id,context,request_id) VALUES(:id,:user,'curriculum.imported','document',:doc,CAST(:context AS jsonb),:request)"),
      {"id":uuid4(),"user":user["id"],"doc":document_id,"context":json.dumps({"course_count":count}),"request":request.state.request_id})
    await session.commit()
    return {"imported":count,"request_id":str(request.state.request_id)}


@router.post("/admin/documents/{document_id}/pyq/paper", dependencies=[Depends(admin)])
async def import_pyq_paper(document_id: UUID, body: PYQPaperImport, request: Request,
                           user: dict = Depends(admin), session: AsyncSession = Depends(get_session)):
    document=(await session.execute(text("SELECT doc_type,permitted_departments FROM documents WHERE id=:id"),{"id":document_id})).mappings().first()
    if not document or document["doc_type"]!="pyq": raise HTTPException(404,detail={"code":"PYQ_DOCUMENT_NOT_FOUND","message":"PYQ source document not found"})
    _ensure_department_document(document,user)
    if user["role"]=="department_admin" and body.branch and body.branch!=user.get("department_code"):
        raise HTTPException(403,detail={"code":"FORBIDDEN","message":"Cannot import a paper for another department"})
    paper_id=(await session.execute(text("""
      INSERT INTO pyq_papers(id,document_id,subject_code,subject_name,branch,regulation_year,academic_year,exam_type,semester)
      VALUES(:id,:doc,:subject_code,:subject_name,:branch,:regulation,:year,:exam,:semester)
      ON CONFLICT(document_id) DO UPDATE SET subject_code=EXCLUDED.subject_code,subject_name=EXCLUDED.subject_name,
       branch=EXCLUDED.branch,regulation_year=EXCLUDED.regulation_year,academic_year=EXCLUDED.academic_year,
       exam_type=EXCLUDED.exam_type,semester=EXCLUDED.semester RETURNING id
    """),{"id":uuid4(),"doc":document_id,"subject_code":body.subject_code,"subject_name":body.subject_name,
      "branch":body.branch or user.get("department_code"),"regulation":body.regulation_year,"year":body.academic_year,
      "exam":body.exam_type,"semester":body.semester})).scalar_one()
    await session.execute(text("DELETE FROM pyq_questions WHERE paper_id=:paper"),{"paper":paper_id})
    question_ids=[]
    for question in body.questions:
        if question.embedding is not None and (len(question.embedding)!=get_settings().embedding_dimensions or not all(math.isfinite(v) for v in question.embedding)):
            raise HTTPException(422,detail={"code":"INVALID_EMBEDDING","message":"Question embedding has invalid dimension or values"})
        question_ids.append(uuid4())
    for index,question in enumerate(body.questions):
        vector="["+",".join(str(float(v)) for v in question.embedding)+"]" if question.embedding else None
        parent=question_ids[question.parent_index] if question.parent_index is not None and 0<=question.parent_index<index else None
        await session.execute(text("""
          INSERT INTO pyq_questions(id,paper_id,parent_question_id,question_number,sub_question,question_text,marks,is_or_alternative,page_number,bbox,topic_tag,unit_number,embedding,embedding_model)
          VALUES(:id,:paper,:parent,:number,:sub,:content,:marks,:or_alt,:page,CAST(:bbox AS jsonb),:topic,:unit,CAST(:embedding AS vector),:model)
        """),{"id":question_ids[index],"paper":paper_id,"parent":parent,"number":question.question_number,"sub":question.sub_question,
           "content":question.question_text,"marks":question.marks,"or_alt":question.is_or_alternative,"page":question.page_number,
           "bbox":json.dumps(question.bbox) if question.bbox else None,"topic":question.topic_tag,"unit":question.unit_number,
           "embedding":vector,"model":get_settings().active_embedding_model if vector else None})
    await session.execute(text("INSERT INTO audit_log(id,user_id,action,entity_type,entity_id,context,request_id) VALUES(:id,:user,'pyq.imported','document',:doc,CAST(:context AS jsonb),:request)"),
      {"id":uuid4(),"user":user["id"],"doc":document_id,"context":json.dumps({"questions":len(body.questions)}),"request":request.state.request_id})
    # Reprocessing keeps questions that an administrator entered.
    await session.execute(text("UPDATE documents SET metadata=jsonb_set(COALESCE(metadata,'{}'::jsonb),'{pyq_reviewed}','true'::jsonb) WHERE id=:id"),{"id":document_id})
    await session.commit()
    return {"paper_id":str(paper_id),"question_count":len(question_ids),"request_id":str(request.state.request_id)}


async def _validate_supersession(session: AsyncSession, user: dict, existing_notice_id: UUID | None, supersedes_id: UUID) -> None:
    if supersedes_id == existing_notice_id:
        raise HTTPException(422,detail={"code":"INVALID_NOTICE_REVISION","message":"A notice cannot supersede itself"})
    if existing_notice_id is not None:
        would_cycle=(await session.execute(text("""
            WITH RECURSIVE prior_chain(id,supersedes_id) AS (
                SELECT id,supersedes_id FROM notices WHERE id=:candidate
                UNION
                SELECT n.id,n.supersedes_id FROM notices n
                JOIN prior_chain p ON n.id=p.supersedes_id
            )
            SELECT EXISTS(SELECT 1 FROM prior_chain WHERE id=:current)
        """),{"candidate":supersedes_id,"current":existing_notice_id})).scalar_one()
        if would_cycle:
            raise HTTPException(422,detail={"code":"INVALID_NOTICE_REVISION","message":"This revision would create a cycle in the notice history"})
    prior=(await session.execute(text("""
        SELECT n.id,d.permitted_departments FROM notices n
        JOIN documents d ON d.id=n.document_id WHERE n.id=:id
    """),{"id":supersedes_id})).mappings().first()
    if prior is None:
        raise HTTPException(422,detail={"code":"SUPERSEDED_NOTICE_NOT_FOUND","message":"The referenced prior notice does not exist"})
    _ensure_department_document(prior,user)


@router.post("/admin/documents/{document_id}/notice", dependencies=[Depends(admin)])
async def import_notice(document_id: UUID, body: NoticeImport, request: Request,
                        user: dict = Depends(admin), session: AsyncSession = Depends(get_session)):
    document=(await session.execute(text("SELECT doc_type,permitted_departments FROM documents WHERE id=:id"),{"id":document_id})).mappings().first()
    if not document or document["doc_type"]!="notice": raise HTTPException(404,detail={"code":"NOTICE_DOCUMENT_NOT_FOUND","message":"Notice source document not found"})
    _ensure_department_document(document,user)
    existing_notice_id=(await session.execute(text("SELECT id FROM notices WHERE document_id=:document"),{"document":document_id})).scalar_one_or_none()
    if body.supersedes_id is not None:
        await _validate_supersession(session, user, existing_notice_id, body.supersedes_id)
    body.audience_scope=_restrict_department_scope(body.audience_scope,user)
    notice_id=(await session.execute(text("""
      INSERT INTO notices(id,document_id,title,issuing_authority,issue_date,effective_date,expiry_date,audience_scope,supersedes_id,is_active,admin_verified)
      VALUES(:id,:doc,:title,:authority,:issue,:effective,:expiry,CAST(:audience AS jsonb),:supersedes,false,false)
      ON CONFLICT(document_id) DO UPDATE SET title=EXCLUDED.title,issuing_authority=EXCLUDED.issuing_authority,
       issue_date=EXCLUDED.issue_date,effective_date=EXCLUDED.effective_date,expiry_date=EXCLUDED.expiry_date,
       audience_scope=EXCLUDED.audience_scope,supersedes_id=EXCLUDED.supersedes_id,
       is_active=false,admin_verified=false,review_status='pending',rejection_reason=NULL
      RETURNING id
    """),{"id":uuid4(),"doc":document_id,"title":body.title,"authority":body.issuing_authority,"issue":body.issue_date,
       "effective":body.effective_date,"expiry":body.expiry_date,"audience":json.dumps(body.audience_scope),"supersedes":body.supersedes_id})).scalar_one()
    await session.execute(text("UPDATE calendar_events SET verified=false,notice_action_id=NULL WHERE notice_id=:notice"),{"notice":notice_id})
    await session.execute(text("DELETE FROM notice_actions WHERE notice_id=:id"),{"id":notice_id})
    for action in _dedupe_notice_actions(body.actions):
        await session.execute(text("""
          INSERT INTO notice_actions(id,notice_id,action_description,deadline,deadline_verified)
          VALUES(:id,:notice,:description,:deadline,false)
          ON CONFLICT (notice_id,(regexp_replace(lower(btrim(action_description)), '[[:space:]]+', ' ', 'g'))) DO NOTHING
        """),
          {"id":uuid4(),"notice":notice_id,"description":action.action_description.strip(),"deadline":action.deadline})
    await session.execute(text("INSERT INTO audit_log(id,user_id,action,entity_type,entity_id,context,request_id) VALUES(:id,:user,'notice.imported','notice',:entity,CAST(:context AS jsonb),:request)"),
                          {"id":uuid4(),"user":user["id"],"entity":notice_id,
                           "context":json.dumps({"action_count":len(body.actions),"supersedes_id":str(body.supersedes_id) if body.supersedes_id else None}),
                           "request":request.state.request_id})
    await session.commit()
    return {"notice_id":str(notice_id),"status":"pending_verification","request_id":str(request.state.request_id)}


@router.get("/curriculum/courses/{code}")
async def course_detail(code: str, regulation_year: str | None = None, department_code: str | None = None,
                        user: dict = Depends(discovery_user), session: AsyncSession = Depends(get_session)):
    where, params = course_scope(user)
    where.append("c.course_code=:code")
    params["code"] = code
    for key, value in (("regulation_year", regulation_year), ("department_code", department_code)):
        if value:
            where.append(f"c.{key}=:{key}"); params[key] = value
    # Prefer the reader's own programme when a code exists in several.
    params.update(own_department=user.get("department_code") or "", own_regulation=user.get("regulation_year") or "")
    row = (await session.execute(text("SELECT c.*,COALESCE((SELECT jsonb_agg(cp.prerequisite_code ORDER BY cp.prerequisite_code) FROM course_prerequisites cp WHERE cp.course_id=c.id),'[]'::jsonb) AS prerequisites,d.filename AS document_name,d.metadata->'source' AS source,COALESCE((SELECT jsonb_agg(jsonb_build_object('unit_number',u.unit_number,'title',u.title,'content',u.content,'source_page',u.source_page) ORDER BY u.unit_number) FROM course_units u WHERE u.course_id=c.id),'[]'::jsonb) AS units FROM curriculum_courses c JOIN documents d ON d.id=c.document_id WHERE " + " AND ".join(where) + " ORDER BY (c.department_code=:own_department AND c.regulation_year=:own_regulation) DESC,c.regulation_year DESC,c.verified DESC LIMIT 1"), params)).mappings().first()
    if row is None:
        raise HTTPException(404, detail={"code": "COURSE_NOT_FOUND", "message": "No authorized matching course was found"})
    return dict(row)


class CourseCorrection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    course_name: str | None = Field(default=None, min_length=1, max_length=255)
    lecture_hours: int | None = Field(default=None, ge=0, le=100)
    tutorial_hours: int | None = Field(default=None, ge=0, le=100)
    practical_hours: int | None = Field(default=None, ge=0, le=100)
    credits: int | None = Field(default=None, ge=0, le=100)
    course_type: Literal["core","PE","NPE","audit","mandatory"] | None = None
    semester: int | None = Field(default=None, ge=1, le=12)
    prerequisites_raw: str | None = Field(default=None, max_length=2000)
    verified: bool = True


@router.patch("/admin/curriculum/courses/{course_id}")
async def review_course(course_id: UUID, body: CourseCorrection, request: Request, user: dict = Depends(admin),
                        session: AsyncSession = Depends(get_session)):
    """Correct an extracted course and record who confirmed it."""
    course=(await session.execute(text("SELECT c.id,c.course_code,c.department_code,d.permitted_departments FROM curriculum_courses c JOIN documents d ON d.id=c.document_id WHERE c.id=:id FOR UPDATE OF c"),{"id":course_id})).mappings().first()
    if course is None: raise HTTPException(404,detail={"code":"COURSE_NOT_FOUND","message":"Course not found"})
    _ensure_department_document(course,user)
    changes=body.model_dump(exclude_unset=True)
    if changes.get("course_name","") is None: raise HTTPException(422,detail={"code":"INVALID_COURSE","message":"course_name cannot be empty"})
    changes["verified"]=body.verified
    # Column names come from the CourseCorrection model, never from the request.
    assignments=",".join(f"{column}=:{column}" for column in changes)
    await session.execute(text(f"UPDATE curriculum_courses SET {assignments} WHERE id=:id"),{**changes,"id":course_id})
    if "prerequisites_raw" in changes:
        await session.execute(text("DELETE FROM course_prerequisites WHERE course_id=:id"),{"id":course_id})
        for code in dict.fromkeys(re.findall(r"\b\d{2}[A-Z]{2,4}\d{3}[A-Z]?\b",changes["prerequisites_raw"] or "")):
            await session.execute(text("INSERT INTO course_prerequisites(id,course_id,prerequisite_code) VALUES(:id,:course,:code)"),{"id":uuid4(),"course":course_id,"code":code})
    await _audit(session,request,user,"curriculum.reviewed","course",course_id,changes)
    await session.commit()
    return {"id":str(course_id),"verified":body.verified,"request_id":str(request.state.request_id)}


@router.post("/admin/documents/{document_id}/curriculum/verify")
async def verify_document_courses(document_id: UUID, request: Request, user: dict = Depends(admin),
                                  session: AsyncSession = Depends(get_session)):
    """Confirm every course from one source after checking it against the document."""
    document=(await session.execute(text("SELECT permitted_departments FROM documents WHERE id=:id AND doc_type='curriculum'"),{"id":document_id})).mappings().first()
    if document is None: raise HTTPException(404,detail={"code":"CURRICULUM_DOCUMENT_NOT_FOUND","message":"Curriculum source document not found"})
    _ensure_department_document(document,user)
    result=await session.execute(text("UPDATE curriculum_courses SET verified=true WHERE document_id=:id AND NOT verified"),{"id":document_id})
    await _audit(session,request,user,"curriculum.verified","document",document_id,{"courses":result.rowcount})
    await session.commit()
    return {"verified":result.rowcount,"request_id":str(request.state.request_id)}


@router.get("/curriculum/electives")
async def list_electives(request: Request, regulation_year: str | None = None, department_code: str | None = None,
                         semester: int | None = None, group_type: Literal["PE","NPE"] | None = None,
                         user: dict = Depends(discovery_user), session: AsyncSession = Depends(get_session)):
    where,params=course_scope(user)
    where.append("c.course_type IN ('PE','NPE')")
    for key,column,value in (("regulation_year","c.regulation_year",regulation_year),("department_code","c.department_code",department_code),
                             ("semester","c.semester",semester),("group_type","c.course_type",group_type)):
        if value is not None:
            where.append(f"{column}=:{key}");params[key]=value
    rows=(await session.execute(text("""
      SELECT c.regulation_year,c.department_code,c.semester,c.course_type AS group_type,c.elective_group_id,
       jsonb_agg(jsonb_build_object('course_code',c.course_code,'course_name',c.course_name,'credits',c.credits) ORDER BY c.course_code) AS courses
      FROM curriculum_courses c JOIN documents d ON d.id=c.document_id
      WHERE """+" AND ".join(where)+" GROUP BY c.regulation_year,c.department_code,c.semester,c.course_type,c.elective_group_id ORDER BY c.semester,c.elective_group_id"),params)).mappings().all()
    return {"groups":[dict(r) for r in rows],"total":len(rows),"request_id":str(request.state.request_id)}


@router.post("/pyq/search")
async def pyq_search(body: PYQSearchRequest, request: Request, user: dict = Depends(discovery_user),
                     session: AsyncSession = Depends(get_session)):
    scope, params = _scope(user)
    where = [scope, "d.status IN ('indexed','text_extracted')"]
    filters = (("subject_code", "p.subject_code", body.subject_code), ("academic_year_from", "p.academic_year >=", body.academic_year_from),
               ("academic_year_to", "p.academic_year <=", body.academic_year_to), ("exam_type", "p.exam_type", body.exam_type),
               ("marks_min", "q.marks >=", body.marks_min),
               ("semester", "p.semester", body.semester), ("unit_number", "q.unit_number", body.unit_number))
    for key, expression, value in filters:
        if value is not None:
            if expression.endswith(" >=") or expression.endswith(" <="):
                where.append(f"{expression}: {key}".replace(": ", ":")); params[key] = value
            else:
                where.append(f"{expression}=:{key}"); params[key] = value
    if body.branches:
        where.append("p.branch = ANY(CAST(:branches AS text[]))"); params["branches"] = body.branches
    if user.get("department_code") and user["role"] == "department_admin":
        where.append("p.branch=:own_branch")
        params["own_branch"] = user["department_code"]
    columns = """q.id,q.question_number,q.sub_question,q.is_or_alternative,q.question_text,q.marks,q.page_number,q.bbox,
       q.topic_tag,q.unit_number,p.id AS paper_id,p.subject_code,p.subject_name,p.branch,p.academic_year,p.exam_type,p.semester,
       d.id AS document_id,d.filename AS document_name,d.content_type,
       COALESCE((d.metadata->'extraction'->'ocr_pages') @> to_jsonb(q.page_number),false) AS ocr"""
    source = "pyq_questions q JOIN pyq_papers p ON p.id=q.paper_id JOIN documents d ON d.id=p.document_id"
    degraded = False
    # A course code in the text is a filter, not a word to look for in question text.
    query = body.query.strip()
    if body.subject_code is None and (code := re.search(r"\b\d{2}[A-Za-z]{2,4}\d{3}[A-Za-z]?\b", query)):
        where.append("upper(p.subject_code)=:query_code")
        params["query_code"] = code[0].upper()
        query = " ".join((query[:code.start()] + query[code.end():]).split())
    if query:
        vector, degraded = await query_vector(query, embed_texts)
        rows = await hybrid_search(session, columns=columns, source=source, key="id",
                                   words="to_tsvector('english', q.question_text || ' ' || COALESCE(p.subject_name,'') || ' ' || COALESCE(q.topic_tag,''))",
                                   embedding="q.embedding", where=where, params=params, query=query, vector=vector, limit=body.limit)
    else:
        rows = [dict(row) for row in (await session.execute(text(
            f"SELECT {columns} FROM {source} WHERE {' AND '.join(where)} ORDER BY p.academic_year DESC NULLS LAST,p.id,"
            "q.page_number,q.question_number::int NULLS LAST,q.sub_question NULLS FIRST LIMIT :limit"),
            {**params, "limit": body.limit})).mappings().all()]
    for row in rows:
        row["similarity_score"] = row.pop("score", None)
    return {"questions": rows, "total_retrieved": len(rows), "degraded": degraded, "request_id": str(request.state.request_id)}


@router.get("/pyq/papers")
async def pyq_papers(request: Request, branch: str | None = None, subject_code: str | None = None,
                     academic_year: int | None = None, exam_type: str | None = None,
                     user: dict = Depends(discovery_user), session: AsyncSession = Depends(get_session)):
    scope, params = _scope(user)
    where = [scope, "d.status IN ('indexed','text_extracted')"]
    if user.get("department_code") and user["role"] == "department_admin":
        where.append("p.branch=:own_branch");params["own_branch"]=user["department_code"]
    for key, col, value in (("branch", "p.branch", branch), ("subject_code", "p.subject_code", subject_code),
                            ("academic_year", "p.academic_year", academic_year), ("exam_type", "p.exam_type", exam_type)):
        if value is not None:
            where.append(f"{col}=:{key}"); params[key] = value
    rows = (await session.execute(text("SELECT p.*,d.filename AS document_name,(SELECT count(*) FROM pyq_questions q WHERE q.paper_id=p.id) AS question_count FROM pyq_papers p JOIN documents d ON d.id=p.document_id WHERE " + " AND ".join(where) + " ORDER BY p.academic_year DESC NULLS LAST,p.subject_code"), params)).mappings().all()
    return {"papers": [dict(r) for r in rows], "total": len(rows), "request_id": str(request.state.request_id)}


class PaperCorrection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    subject_code: str | None = Field(default=None, max_length=30)
    subject_name: str | None = Field(default=None, max_length=255)
    branch: str | None = Field(default=None, max_length=50)
    regulation_year: str | None = Field(default=None, max_length=10)
    academic_year: int | None = Field(default=None, ge=1900, le=2200)
    exam_type: Literal["mid_semester","end_semester","supplementary","model","other"] | None = None
    semester: int | None = Field(default=None, ge=1, le=12)


@router.patch("/admin/pyq/papers/{paper_id}")
async def correct_paper(paper_id: UUID, body: PaperCorrection, request: Request, user: dict = Depends(admin),
                        session: AsyncSession = Depends(get_session)):
    paper=(await session.execute(text("SELECT p.id,d.permitted_departments FROM pyq_papers p JOIN documents d ON d.id=p.document_id WHERE p.id=:id FOR UPDATE OF p"),{"id":paper_id})).mappings().first()
    if paper is None: raise HTTPException(404,detail={"code":"PAPER_NOT_FOUND","message":"Question paper not found"})
    _ensure_department_document(paper,user)
    changes=body.model_dump(exclude_unset=True)
    if not changes: raise HTTPException(422,detail={"code":"NO_CHANGES","message":"Provide at least one field to change"})
    if user["role"]=="department_admin" and "branch" in changes and changes["branch"]!=user["department_code"]:
        raise HTTPException(403,detail={"code":"FORBIDDEN","message":"Cannot move a paper to another department"})
    # Column names come from the PaperCorrection model, never from the request.
    await session.execute(text("UPDATE pyq_papers SET "+",".join(f"{column}=:{column}" for column in changes)+" WHERE id=:id"),{**changes,"id":paper_id})
    await _audit(session,request,user,"pyq.corrected","pyq_paper",paper_id,changes)
    await session.commit()
    return {"id":str(paper_id),"request_id":str(request.state.request_id)}


@router.get("/pyq/questions/{question_id}")
async def pyq_question(question_id: UUID, user: dict = Depends(discovery_user), session: AsyncSession = Depends(get_session)):
    scope, params = _scope(user); params["id"] = question_id
    branch_scope=" AND p.branch=:own_branch" if user.get("department_code") and user["role"]=="department_admin" else ""
    if branch_scope: params["own_branch"]=user["department_code"]
    row = (await session.execute(text("""
      SELECT q.id,q.paper_id,q.parent_question_id,q.question_number,q.sub_question,q.question_text,q.marks,q.is_or_alternative,q.page_number,q.bbox,q.topic_tag,q.unit_number,p.subject_code,p.subject_name,p.branch,p.academic_year,p.exam_type,d.id AS document_id,d.filename AS document_name
      FROM pyq_questions q JOIN pyq_papers p ON p.id=q.paper_id JOIN documents d ON d.id=p.document_id
       WHERE q.id=:id AND """ + scope + branch_scope + " AND d.status IN ('indexed','text_extracted')"), params)).mappings().first()
    if row is None: raise HTTPException(404, detail={"code":"QUESTION_NOT_FOUND","message":"Question not found"})
    return dict(row)


@router.get("/notices")
async def list_notices(request: Request, page: int = Query(1, ge=1), limit: int = Query(20, ge=1, le=100),
                       from_date: date | None = None, to_date: date | None = None, q: str | None = Query(None, max_length=500),
                       user: dict = Depends(discovery_user), session: AsyncSession = Depends(get_session)):
    where = ["n.is_active=true", "(d.permitted_roles ? :role)", "(d.permitted_departments IS NULL OR d.permitted_departments ? :department)",
             "(:role <> 'department_admin' OR :department <> '')",
             "(n.expiry_date IS NULL OR n.expiry_date>=current_date)",
             "(n.audience_scope->'roles' IS NULL OR n.audience_scope->'roles' ? :role)",
             "(n.audience_scope->'departments' IS NULL OR n.audience_scope->'departments' ? :department)",
             "(n.audience_scope->'years' IS NULL OR (n.audience_scope->'years' ? :regulation_year))"]
    params: dict[str, Any] = {"role": user["role"], "department": user.get("department_code") or "",
                              "regulation_year":user.get("regulation_year") or ""}
    for key, operator, value in (("from_date", ">=", from_date), ("to_date", "<=", to_date)):
        if value:
            where.append(f"n.effective_date {operator} :{key}"); params[key] = value
    if q and q.strip():
        where.append("""(n.title ILIKE :pattern OR n.issuing_authority ILIKE :pattern OR EXISTS (
            SELECT 1 FROM chunks c WHERE c.document_id=d.id
              AND c.search_text @@ websearch_to_tsquery('english',:q)))""")
        params.update(q=q.strip(), pattern="%" + re.sub(r"([\\%_])", r"\\\1", q.strip()) + "%")
    base = "FROM notices n JOIN documents d ON d.id=n.document_id WHERE " + " AND ".join(where)
    total = (await session.execute(text("SELECT count(*) " + base), params)).scalar_one()
    params.update({"limit": limit, "offset": (page-1)*limit})
    rows = (await session.execute(text("SELECT n.id,n.title,n.issuing_authority,n.issue_date,n.effective_date,n.expiry_date,n.document_id,n.created_at,n.verified_at,n.supersedes_id,d.filename AS document_name,d.metadata->'source'->>'url' AS source_url,"
        "(SELECT min(a.deadline) FROM notice_actions a WHERE a.notice_id=n.id AND a.deadline_verified AND a.deadline>=current_date) AS next_deadline,"
        "EXISTS(SELECT 1 FROM notice_actions a WHERE a.notice_id=n.id AND a.deadline_verified) AS has_verified_deadlines " + base +
        " ORDER BY COALESCE(n.issue_date,n.effective_date,n.created_at::date) DESC,n.id LIMIT :limit OFFSET :offset"), params)).mappings().all()
    return {"notices":[dict(r) for r in rows],"total":total,"page":page,"limit":limit,"request_id":str(request.state.request_id)}


@router.post("/notices/query")
async def notice_query(body: SearchRequest, request: Request, user: dict = Depends(discovery_user),
                       session: AsyncSession = Depends(get_session)):
    body.module = "notice"
    result = await search(body, request, user, session)
    return {"results": result["results"], "total": len(result["results"]), "request_id": result["request_id"]}


@router.get("/notices/{notice_id}")
async def notice_detail(notice_id: UUID, user: dict = Depends(discovery_user), session: AsyncSession = Depends(get_session)):
    scope, params = _scope(user); params["id"] = notice_id
    row = (await session.execute(text("SELECT n.*,d.filename AS document_name,d.metadata->'source' AS source FROM notices n JOIN documents d ON d.id=n.document_id WHERE n.id=:id AND n.is_active AND (n.expiry_date IS NULL OR n.expiry_date>=current_date) AND (n.audience_scope->'roles' IS NULL OR n.audience_scope->'roles' ? :role) AND (n.audience_scope->'departments' IS NULL OR n.audience_scope->'departments' ? :department) AND (n.audience_scope->'years' IS NULL OR n.audience_scope->'years' ? :regulation_year) AND " + scope), {**params,"regulation_year":user.get("regulation_year") or ""})).mappings().first()
    if row is None: raise HTTPException(404, detail={"code":"NOTICE_NOT_FOUND","message":"Notice not found"})
    actions=(await session.execute(text("SELECT id,action_description,deadline,deadline_verified FROM notice_actions WHERE notice_id=:id ORDER BY deadline NULLS LAST,action_description"),{"id":notice_id})).mappings().all()
    content=(await session.execute(text("SELECT content,page_number FROM chunks WHERE document_id=:document ORDER BY ordinal LIMIT 50"),{"document":row["document_id"]})).mappings().all()
    prior=(await session.execute(text("SELECT title,issue_date FROM notices WHERE id=:id"),{"id":row["supersedes_id"]})).mappings().first() if row["supersedes_id"] else None
    return {"notice":dict(row),"actions":[dict(a) for a in actions if a["deadline_verified"]],
            # The extracted date is withheld until an administrator confirms it.
            "unverified_actions":[{"action_description":a["action_description"]} for a in actions if not a["deadline_verified"]],
            "content":[dict(c) for c in content],"replaces":dict(prior) if prior else None}


@router.get("/notices/{notice_id}/history", dependencies=[Depends(admin)])
async def notice_history(notice_id: UUID, user: dict = Depends(admin), session: AsyncSession = Depends(get_session)):
    if user["role"] == "department_admin":
        source=(await session.execute(text("SELECT d.permitted_departments FROM notices n JOIN documents d ON d.id=n.document_id WHERE n.id=:id"),{"id":notice_id})).mappings().first()
        if source is None: raise HTTPException(404,detail={"code":"NOTICE_NOT_FOUND","message":"Notice not found"})
        _ensure_department_document(source,user)
    rows=(await session.execute(text("""
      WITH RECURSIVE older(id,supersedes_id) AS (
        SELECT id,supersedes_id FROM notices WHERE id=:id
        UNION SELECT n.id,n.supersedes_id FROM notices n JOIN older o ON n.id=o.supersedes_id
      ), chain(id) AS (
        SELECT id FROM older
        UNION SELECT n.id FROM notices n JOIN chain c ON n.supersedes_id=c.id
      )
      SELECT n.id,n.document_id,n.title,n.issue_date,n.supersedes_id,n.is_active,n.review_status,n.rejection_reason,
        n.verified_at,n.created_at,u.email AS verified_by_email
      FROM notices n JOIN chain c ON c.id=n.id LEFT JOIN users u ON u.id=n.verified_by ORDER BY n.created_at
    """),{"id":notice_id})).mappings().all()
    # A linked notice may belong to another department.
    if user["role"] == "department_admin":
        permitted=set((await session.execute(text("SELECT n.id FROM notices n JOIN documents d ON d.id=n.document_id WHERE n.id=ANY(CAST(:ids AS uuid[])) AND d.permitted_departments ? :department"),{"ids":[r["id"] for r in rows],"department":user["department_code"]})).scalars())
        rows=[r for r in rows if r["id"] in permitted]
    events=(await session.execute(text("SELECT a.entity_id AS notice_id,a.action,a.context,a.created_at,u.email AS actor FROM audit_log a LEFT JOIN users u ON u.id=a.user_id WHERE a.entity_type='notice' AND a.entity_id=ANY(CAST(:ids AS uuid[])) ORDER BY a.created_at"),{"ids":[r["id"] for r in rows]})).mappings().all()
    return {"history":[dict(r) for r in rows],"events":[dict(e) for e in events]}


@router.get("/admin/notices")
async def review_queue(request: Request, status: Literal["pending","approved","rejected"] = "pending",
                       page: int = Query(1, ge=1), limit: int = Query(20, ge=1, le=100),
                       user: dict = Depends(admin), session: AsyncSession = Depends(get_session)):
    """Notices with their extracted candidates and other current notices that may conflict."""
    where=["n.review_status=:status"];params:dict[str,Any]={"status":status}
    if user["role"]=="department_admin":
        where.append("d.permitted_departments ? :department");params["department"]=user.get("department_code") or ""
    base=" FROM notices n JOIN documents d ON d.id=n.document_id WHERE "+" AND ".join(where)
    total=(await session.execute(text("SELECT count(*)"+base),params)).scalar_one()
    rows=(await session.execute(text("""
      SELECT n.*,d.filename AS document_name,d.metadata->'source' AS source,d.status AS document_status,d.content_type,
        d.metadata->'unverified_extractions' AS candidates,
        COALESCE((SELECT jsonb_agg(jsonb_build_object('id',a.id,'action_description',a.action_description,'deadline',a.deadline,
          'deadline_verified',a.deadline_verified) ORDER BY a.action_description) FROM notice_actions a WHERE a.notice_id=n.id),'[]'::jsonb) AS actions,
        COALESCE((SELECT jsonb_agg(jsonb_build_object('id',o.id,'title',o.title,'issue_date',o.issue_date))
          FROM notices o JOIN documents od ON od.id=o.document_id
          WHERE o.is_active AND o.id<>n.id AND o.id IS DISTINCT FROM n.supersedes_id AND similarity(o.title,n.title)>0.45
            AND (:role='platform_admin' OR od.permitted_departments ? :own_department)),'[]'::jsonb) AS possible_conflicts
    """+base+" ORDER BY n.created_at DESC,n.id LIMIT :limit OFFSET :offset"),
      {**params,"role":user["role"],"own_department":user.get("department_code") or "","limit":limit,"offset":(page-1)*limit})).mappings().all()
    return {"items":[dict(r) for r in rows],"total":total,"page":page,"limit":limit,"request_id":str(request.state.request_id)}


@router.post("/admin/notices/{notice_id}/verify", dependencies=[Depends(admin)])
async def verify_notice(notice_id: UUID, body: NoticeVerification, request: Request,
                        user: dict = Depends(admin), session: AsyncSession = Depends(get_session)):
    notice=(await session.execute(text("SELECT * FROM notices WHERE id=:id FOR UPDATE"),{"id":notice_id})).mappings().first()
    if not notice: raise HTTPException(404,detail={"code":"NOTICE_NOT_FOUND","message":"Notice not found"})
    if body.action=="reject" and not body.rejection_reason:
        raise HTTPException(422,detail={"code":"REJECTION_REASON_REQUIRED","message":"A rejection reason is required"})
    if user["role"] == "department_admin":
        source=(await session.execute(text("SELECT permitted_departments FROM documents WHERE id=:id"),{"id":notice["document_id"]})).mappings().first()
        _ensure_department_document(source,user)
    if notice["review_status"]=="rejected":
        raise HTTPException(409,detail={"code":"NOTICE_ALREADY_REJECTED","message":"This notice was rejected. Reprocess the document to review it again"})
    if body.action=="approve":
        replaced=await session.scalar(text("SELECT 1 FROM notices WHERE supersedes_id=:id AND review_status='approved'"),{"id":notice_id})
        if replaced: raise HTTPException(409,detail={"code":"NOTICE_SUPERSEDED","message":"A newer approved notice replaces this one"})
        corrections=body.corrections.model_dump(exclude_unset=True)
        if "title" in corrections and corrections["title"] is None:
            raise HTTPException(422,detail={"code":"INVALID_NOTICE_CORRECTION","message":"title cannot be empty"})
        merged={**notice,**corrections}
        ordered=[merged[key] for key in ("issue_date","effective_date","expiry_date") if merged[key]]
        if ordered!=sorted(ordered):
            raise HTTPException(422,detail={"code":"INVALID_NOTICE_DATES","message":"Dates must run in order: issued, effective, expires"})
        if corrections.get("supersedes_id"):
            await _validate_supersession(session,user,notice_id,corrections["supersedes_id"])
        if "audience_scope" in corrections or user["role"]=="department_admin":
            corrections["audience_scope"]=_restrict_department_scope(merged["audience_scope"] or {},user)
        for field,value in corrections.items():
            # Field names come from the NoticeCorrections model, never from the request.
            expression="CAST(:value AS jsonb)" if field=="audience_scope" else ":value"
            await session.execute(text(f"UPDATE notices SET {field}={expression} WHERE id=:id"),
                                  {"value":json.dumps(value) if field=="audience_scope" else value,"id":notice_id})
        notice=merged
        for correction in body.action_corrections:
            changes=correction.model_dump(exclude_unset=True,exclude={"id"})
            if "action_description" in changes and changes["action_description"] is None: changes.pop("action_description")
            if not changes: continue
            try:
                async with session.begin_nested():
                    updated=await session.execute(text("UPDATE notice_actions SET "+",".join(f"{column}=:{column}" for column in changes)+" WHERE id=:id AND notice_id=:notice"),{**changes,"id":correction.id,"notice":notice_id})
            except IntegrityError as exc:
                raise HTTPException(409,detail={"code":"DUPLICATE_NOTICE_ACTION","message":"Two actions would have the same description"}) from exc
            if updated.rowcount==0:
                raise HTTPException(422,detail={"code":"INVALID_NOTICE_ACTION","message":"Every corrected action must belong to this notice"})
        for added in body.added_actions:
            action_id=uuid4()
            try:
                async with session.begin_nested():
                    await session.execute(text("INSERT INTO notice_actions(id,notice_id,action_description,deadline) VALUES(:id,:notice,:description,:deadline)"),
                                          {"id":action_id,"notice":notice_id,"description":added.action_description,"deadline":added.deadline})
            except IntegrityError as exc:
                raise HTTPException(409,detail={"code":"DUPLICATE_NOTICE_ACTION","message":"Two actions would have the same description"}) from exc
            body.verified_action_ids.append(action_id)
    if body.action == "approve":
        if body.verified_action_ids:
            valid_count=(await session.execute(text("SELECT count(DISTINCT id) FROM notice_actions WHERE notice_id=:notice AND id=ANY(CAST(:ids AS uuid[]))"),
                                               {"notice":notice_id,"ids":body.verified_action_ids})).scalar_one()
            if valid_count!=len(set(body.verified_action_ids)):
                raise HTTPException(422,detail={"code":"INVALID_NOTICE_ACTION","message":"Every verified action must belong to this notice"})
        await session.execute(text("UPDATE notices SET is_active=true,admin_verified=true,review_status='approved',rejection_reason=NULL,verified_by=:user,verified_at=now() WHERE id=:id"),{"user":user["id"],"id":notice_id})
        if notice["supersedes_id"] is not None:
            await session.execute(text("""
                WITH RECURSIVE prior_notices(id,supersedes_id) AS (
                    SELECT id,supersedes_id FROM notices WHERE id=:prior
                    UNION
                    SELECT n.id,n.supersedes_id FROM notices n
                    JOIN prior_notices p ON n.id=p.supersedes_id
                )
                UPDATE notices SET is_active=false
                WHERE id IN (SELECT id FROM prior_notices)
            """),{"prior":notice["supersedes_id"]})
            await session.execute(text("""
                WITH RECURSIVE prior_notices(id,supersedes_id) AS (
                    SELECT id,supersedes_id FROM notices WHERE id=:prior
                    UNION
                    SELECT n.id,n.supersedes_id FROM notices n
                    JOIN prior_notices p ON n.id=p.supersedes_id
                )
                UPDATE calendar_events SET verified=false
                WHERE notice_id IN (SELECT id FROM prior_notices)
            """),{"prior":notice["supersedes_id"]})
        if body.verified_action_ids:
            await session.execute(text("UPDATE notice_actions SET deadline_verified=true,verified_by=:user,verified_at=now() WHERE notice_id=:notice AND id=ANY(CAST(:ids AS uuid[]))"),{"user":user["id"],"notice":notice_id,"ids":body.verified_action_ids})
            await session.execute(text("""
              INSERT INTO calendar_events(id,title,description,event_type,starts_at,timezone,audience_scope,document_id,notice_id,notice_action_id,verified)
              SELECT gen_random_uuid(),n.title,a.action_description,'deadline',
                     (a.deadline::timestamp AT TIME ZONE 'Asia/Kolkata'),'Asia/Kolkata',n.audience_scope,n.document_id,n.id,a.id,true
              FROM notice_actions a JOIN notices n ON n.id=a.notice_id
              WHERE a.notice_id=:notice AND a.id=ANY(CAST(:ids AS uuid[])) AND a.deadline_verified AND a.deadline IS NOT NULL
              ON CONFLICT(notice_action_id) DO UPDATE SET starts_at=EXCLUDED.starts_at,verified=true,
                description=EXCLUDED.description,audience_scope=EXCLUDED.audience_scope
            """),{"notice":notice_id,"ids":body.verified_action_ids})
    else:
        await session.execute(text("UPDATE documents SET status='discarded',error_code='NOTICE_REJECTED',error_message=:reason WHERE id=:doc"),{"reason":body.rejection_reason,"doc":notice["document_id"]})
        await session.execute(text("UPDATE notices SET is_active=false,admin_verified=false,review_status='rejected',rejection_reason=:reason,verified_by=:user,verified_at=now() WHERE id=:id"),{"id":notice_id,"reason":body.rejection_reason,"user":user["id"]})
        await session.execute(text("UPDATE calendar_events SET verified=false WHERE notice_id=:id"),{"id":notice_id})
    await session.execute(text("INSERT INTO audit_log(id,user_id,action,entity_type,entity_id,context,request_id) VALUES(:id,:user,:action,'notice',:entity,CAST(:context AS jsonb),:request)"),
      {"id":uuid4(),"user":user["id"],"action":"notice.verified" if body.action=="approve" else "notice.rejected","entity":notice_id,
       "context":json.dumps({"action":body.action,"corrections":body.corrections.model_dump(mode="json",exclude_unset=True),
         "action_corrections":[c.model_dump(mode="json",exclude_unset=True) for c in body.action_corrections],"added_actions":[a.model_dump(mode="json") for a in body.added_actions],"verified_action_ids":[str(x) for x in body.verified_action_ids],"reason":body.rejection_reason}),"request":request.state.request_id})
    await session.commit()
    return {"id":str(notice_id),"status":"active" if body.action=="approve" else "discarded","request_id":str(request.state.request_id)}


@router.get("/timetable/classes")
async def timetable_classes(request: Request, user: dict = Depends(discovery_user), session: AsyncSession = Depends(get_session)):
    """Classes that have a timetable the reader may see."""
    scope, params = timetable_scope(user)
    rows = (await session.execute(text(f"""
        SELECT DISTINCT t.department_code,t.cohort,t.semester FROM timetable_entries t
        WHERE {scope} AND t.cohort IS NOT NULL ORDER BY t.cohort,t.semester
    """), params)).mappings().all()
    return {"classes": [dict(row) for row in rows], "request_id": str(request.state.request_id)}


@router.get("/timetable")
async def timetable(request: Request, department_code: str | None = None, cohort: str | None = None,
                    semester: int | None = Query(None, ge=1, le=12), term_date: date | None = None,
                    user: dict = Depends(discovery_user), session: AsyncSession = Depends(get_session)):
    scope, params = timetable_scope(user)
    where = [scope]
    # Without a choice, readers see their own department. Visitors choose a class.
    department = department_code or (user.get("department_code") if not cohort else None)
    if user["role"] == PUBLIC_USER["role"] and not (department or cohort):
        return {"entries": [], "total": 0, "request_id": str(request.state.request_id)}
    for column, value in (("department_code", department), ("cohort", cohort), ("semester", semester)):
        if value is not None:
            # An entry for a whole department has no section or semester of its own.
            shared = f" OR t.{column} IS NULL" if department and column != "department_code" else ""
            where.append(f"(t.{column}=:chosen_{column}{shared})")
            params[f"chosen_{column}"] = value
    if term_date:
        where.append("(t.term_start IS NULL OR t.term_start<=:term_date) AND (t.term_end IS NULL OR t.term_end>=:term_date)")
        params["term_date"] = term_date
    rows = (await session.execute(text(f"""
        SELECT t.*,source.metadata->'source'->>'url' AS source_url FROM timetable_entries t
        LEFT JOIN documents source ON source.id=t.document_id
        WHERE {' AND '.join(where)} ORDER BY t.weekday,t.starts_at,t.title LIMIT 500
    """), params)).mappings().all()
    return {"entries": [dict(row) for row in rows], "total": len(rows), "request_id": str(request.state.request_id)}


@router.post("/admin/timetable", dependencies=[Depends(admin)])
async def add_timetable_entry(body: dict[str, Any], request: Request, user: dict = Depends(admin), session: AsyncSession = Depends(get_session)):
    required=("title","weekday","starts_at","ends_at")
    if any(k not in body for k in required): raise HTTPException(422,detail={"code":"INVALID_ENTRY","message":"title, weekday, starts_at, ends_at are required"})
    try:
        weekday=int(body["weekday"])
        starts=time.fromisoformat(body["starts_at"]) if isinstance(body["starts_at"],str) else body["starts_at"]
        ends=time.fromisoformat(body["ends_at"]) if isinstance(body["ends_at"],str) else body["ends_at"]
        term_start=date.fromisoformat(body["term_start"]) if isinstance(body.get("term_start"),str) else body.get("term_start")
        term_end=date.fromisoformat(body["term_end"]) if isinstance(body.get("term_end"),str) else body.get("term_end")
    except (TypeError,ValueError):
        raise HTTPException(422,detail={"code":"INVALID_ENTRY","message":"Time and term dates must use valid ISO formats"})
    if (weekday not in range(7) or not isinstance(starts,time) or not isinstance(ends,time)
            or starts.tzinfo is not None or ends.tzinfo is not None or ends<=starts
            or (term_start and term_end and term_end<term_start)):
        raise HTTPException(422,detail={"code":"INVALID_ENTRY","message":"Invalid weekday, time interval, or term date range"})
    timezone_name=body.get("timezone","Asia/Kolkata")
    if not isinstance(body["title"],str) or not body["title"].strip() or len(body["title"])>255:
        raise HTTPException(422,detail={"code":"INVALID_ENTRY","message":"title must be a non-empty string of at most 255 characters"})
    try: ZoneInfo(timezone_name)
    except (TypeError,ValueError,ZoneInfoNotFoundError): raise HTTPException(422,detail={"code":"INVALID_ENTRY","message":"timezone must be a valid IANA timezone"})
    department=body.get("department_code")
    visibility=body.get("visibility",{})
    if not isinstance(visibility,dict): raise HTTPException(422,detail={"code":"INVALID_ENTRY","message":"visibility must be an object"})
    visibility=_restrict_department_scope(visibility,user)
    if user["role"]=="department_admin":
        if department and department!=user.get("department_code"):
            raise HTTPException(403,detail={"code":"FORBIDDEN","message":"Cannot create a timetable entry for another department"})
        department=user["department_code"]
    if body.get("document_id"):
        source=(await session.execute(text("SELECT permitted_departments FROM documents WHERE id=:id"),{"id":body["document_id"]})).mappings().first()
        if not source: raise HTTPException(404,detail={"code":"DOCUMENT_NOT_FOUND","message":"Source document not found"})
        _ensure_department_document(source,user)
    entry_id=uuid4()
    await session.execute(text("""
      INSERT INTO timetable_entries(id,title,course_code,department_code,cohort,semester,weekday,starts_at,ends_at,timezone,room,term_start,term_end,document_id,visibility)
      VALUES(:id,:title,:course_code,:department,:cohort,:semester,:weekday,:starts,:ends,:timezone,:room,:term_start,:term_end,:document,CAST(:visibility AS jsonb))
    """),{"id":entry_id,"title":body["title"].strip(),"course_code":body.get("course_code"),"department":department,"cohort":body.get("cohort"),"semester":body.get("semester"),"weekday":weekday,"starts":starts,"ends":ends,"timezone":timezone_name,"room":body.get("room"),"term_start":term_start,"term_end":term_end,"document":body.get("document_id"),"visibility":json.dumps(visibility)})
    await session.execute(text("INSERT INTO audit_log(id,user_id,action,entity_type,entity_id,request_id) VALUES(:id,:user,'timetable.created','timetable_entry',:entity,:request)"),
                          {"id":uuid4(),"user":user["id"],"entity":entry_id,"request":request.state.request_id})
    await session.commit()
    return {"id":str(entry_id),"request_id":str(request.state.request_id)}


@router.get("/calendar/events")
async def calendar_events(request: Request, from_date: date, to_date: date,
                          user: dict = Depends(discovery_user), session: AsyncSession = Depends(get_session)):
    if to_date<from_date: raise HTTPException(422,detail={"code":"INVALID_DATE_RANGE","message":"to_date must be on or after from_date"})
    campus_tz=ZoneInfo("Asia/Kolkata")
    from_inclusive=datetime.combine(from_date,time.min,tzinfo=campus_tz)
    to_exclusive=datetime.combine(to_date+timedelta(days=1),time.min,tzinfo=campus_tz)
    rows=(await session.execute(text("""
      SELECT e.* FROM calendar_events e
      WHERE e.verified=true AND e.starts_at < :to_exclusive AND COALESCE(e.ends_at,e.starts_at)>=:from_inclusive
        AND (e.audience_scope->'roles' IS NULL OR e.audience_scope->'roles' ? :role)
        AND (e.audience_scope->'departments' IS NULL OR e.audience_scope->'departments' ? :department)
        AND (e.audience_scope->'years' IS NULL OR e.audience_scope->'years' ? :regulation_year)
        AND (e.document_id IS NULL OR EXISTS (SELECT 1 FROM documents d WHERE d.id=e.document_id AND d.status IN ('indexed','text_extracted') AND d.permitted_roles ? :role AND (d.permitted_departments IS NULL OR d.permitted_departments ? :department)))
      ORDER BY e.starts_at
    """),{"to_exclusive":to_exclusive,"from_inclusive":from_inclusive,"role":user["role"],"department":user.get("department_code") or "",
          "regulation_year":user.get("regulation_year") or ""})).mappings().all()
    return {"events":[dict(r) for r in rows],"total":len(rows),"request_id":str(request.state.request_id)}


@router.post("/admin/calendar/events", dependencies=[Depends(admin)])
async def add_calendar_event(body: dict[str, Any], request: Request, user: dict = Depends(admin), session: AsyncSession = Depends(get_session)):
    required=("title","event_type","starts_at")
    if any(k not in body for k in required): raise HTTPException(422,detail={"code":"INVALID_EVENT","message":"title, event_type, starts_at are required"})
    try:
        starts=datetime.fromisoformat(body["starts_at"]) if isinstance(body["starts_at"],str) else body["starts_at"]
        ends=datetime.fromisoformat(body["ends_at"]) if isinstance(body.get("ends_at"),str) else body.get("ends_at")
    except (TypeError,ValueError):
        raise HTTPException(422,detail={"code":"INVALID_EVENT","message":"Event timestamps must use valid ISO formats"})
    if not isinstance(starts,datetime) or starts.tzinfo is None or starts.utcoffset() is None or (ends is not None and (not isinstance(ends,datetime) or ends.tzinfo is None or ends.utcoffset() is None or ends<starts)):
        raise HTTPException(422,detail={"code":"INVALID_EVENT","message":"Event timestamps must include a timezone and end after start"})
    if not isinstance(body["title"],str) or not body["title"].strip() or len(body["title"])>255 or not isinstance(body["event_type"],str) or not body["event_type"].strip() or len(body["event_type"])>50:
        raise HTTPException(422,detail={"code":"INVALID_EVENT","message":"title and event_type must be non-empty strings within their length limits"})
    timezone_name=body.get("timezone","Asia/Kolkata")
    try: ZoneInfo(timezone_name)
    except (TypeError,ValueError,ZoneInfoNotFoundError): raise HTTPException(422,detail={"code":"INVALID_EVENT","message":"timezone must be a valid IANA timezone"})
    audience=body.get("audience_scope",{})
    if not isinstance(audience,dict): raise HTTPException(422,detail={"code":"INVALID_EVENT","message":"audience_scope must be an object"})
    audience=_restrict_department_scope(audience,user)
    try:
        document_id=UUID(str(body["document_id"])) if body.get("document_id") else None
        notice_id=UUID(str(body["notice_id"])) if body.get("notice_id") else None
        action_id=UUID(str(body["notice_action_id"])) if body.get("notice_action_id") else None
    except (TypeError,ValueError):
        raise HTTPException(422,detail={"code":"INVALID_EVENT_SOURCE","message":"Source identifiers must be UUIDs"})
    source_document_id=document_id
    source_notice_id=notice_id
    if notice_id is not None:
        notice_source=(await session.execute(text("SELECT n.id,n.document_id,d.permitted_departments FROM notices n JOIN documents d ON d.id=n.document_id WHERE n.id=:id"),{"id":notice_id})).mappings().first()
        if not notice_source: raise HTTPException(404,detail={"code":"SOURCE_NOT_FOUND","message":"Referenced notice does not exist"})
        if source_document_id is not None and source_document_id!=notice_source["document_id"]:
            raise HTTPException(422,detail={"code":"INVALID_EVENT_SOURCE","message":"The notice and document references do not match"})
        source_document_id=notice_source["document_id"]
        if user["role"]=="department_admin": _ensure_department_document(notice_source,user)
    if action_id is not None:
        action_source=(await session.execute(text("SELECT a.id,n.id AS notice_id,n.document_id,d.permitted_departments FROM notice_actions a JOIN notices n ON n.id=a.notice_id JOIN documents d ON d.id=n.document_id WHERE a.id=:id"),{"id":action_id})).mappings().first()
        if not action_source: raise HTTPException(404,detail={"code":"SOURCE_NOT_FOUND","message":"Referenced notice action does not exist"})
        if source_notice_id is not None and source_notice_id!=action_source["notice_id"]:
            raise HTTPException(422,detail={"code":"INVALID_EVENT_SOURCE","message":"The notice action does not belong to the referenced notice"})
        if source_document_id is not None and source_document_id!=action_source["document_id"]:
            raise HTTPException(422,detail={"code":"INVALID_EVENT_SOURCE","message":"The notice action and document references do not match"})
        source_notice_id=action_source["notice_id"]
        source_document_id=action_source["document_id"]
        if user["role"]=="department_admin": _ensure_department_document(action_source,user)
    if document_id is not None and notice_id is None and action_id is None:
        document_source=(await session.execute(text("SELECT id,permitted_departments FROM documents WHERE id=:id"),{"id":document_id})).mappings().first()
        if not document_source: raise HTTPException(404,detail={"code":"SOURCE_NOT_FOUND","message":"Referenced source document does not exist"})
        if user["role"]=="department_admin": _ensure_department_document(document_source,user)
    event_id=uuid4()
    await session.execute(text("""
      INSERT INTO calendar_events(id,title,description,event_type,starts_at,ends_at,timezone,audience_scope,document_id,notice_id,notice_action_id,verified)
      VALUES(:id,:title,:description,:type,:starts,:ends,:timezone,CAST(:audience AS jsonb),:document,:notice,:action,:verified)
    """),{"id":event_id,"title":body["title"].strip(),"description":body.get("description"),"type":body["event_type"].strip(),"starts":starts,"ends":ends,"timezone":timezone_name,"audience":json.dumps(audience),"document":source_document_id,"notice":source_notice_id,"action":action_id,"verified":False})
    await session.execute(text("INSERT INTO audit_log(id,user_id,action,entity_type,entity_id,request_id) VALUES(:id,:user,'calendar_event.created','calendar_event',:entity,:request)"),
                          {"id":uuid4(),"user":user["id"],"entity":event_id,"request":request.state.request_id})
    await session.commit()
    return {"id":str(event_id),"verified":False,"request_id":str(request.state.request_id)}


@router.patch("/admin/calendar/events/{event_id}/verify", dependencies=[Depends(admin)])
async def verify_calendar_event(event_id: UUID, verified: bool, user: dict = Depends(admin), session: AsyncSession = Depends(get_session)):
    event=(await session.execute(text("SELECT e.id,e.document_id,e.audience_scope,d.permitted_departments FROM calendar_events e LEFT JOIN documents d ON d.id=e.document_id WHERE e.id=:id"),{"id":event_id})).mappings().first()
    if not event:
        raise HTTPException(404,detail={"code":"EVENT_NOT_FOUND","message":"Calendar event not found"})
    audience=event["audience_scope"] or {}
    if user["role"]=="department_admin":
        if event["document_id"] is not None:
            _ensure_department_document(event,user)
        audience=_restrict_department_scope(audience,user)
        await session.execute(text("UPDATE calendar_events SET audience_scope=CAST(:audience AS jsonb) WHERE id=:id"),
                              {"audience":json.dumps(audience),"id":event_id})
    await session.execute(text("UPDATE calendar_events SET verified=:verified WHERE id=:id"),{"verified":verified,"id":event_id})
    await session.execute(text("INSERT INTO audit_log(id,user_id,action,entity_type,entity_id,context,request_id) VALUES(:id,:user,'calendar_event.verified','calendar_event',:entity,CAST(:context AS jsonb),:request)"),{"id":uuid4(),"user":user["id"],"entity":event_id,"context":json.dumps({"verified":verified}),"request":request.state.request_id})
    await session.commit()
    return {"id":str(event_id),"verified":verified,"request_id":str(request.state.request_id)}


@router.get("/campus/info")
async def campus_info(request: Request, category: str | None = None, user: dict | None = Depends(optional_user),
                      session: AsyncSession = Depends(get_session)):
    where=["(valid_from IS NULL OR valid_from<=current_date)","(valid_until IS NULL OR valid_until>=current_date)"]
    params:dict[str,Any]={"role":user.get("role") if user else None,"department":user.get("department_code") if user else None}
    where.append("(COALESCE((visibility->>'public')::boolean,(visibility->'roles' IS NULL AND visibility->'departments' IS NULL)) OR ((visibility->'roles' IS NULL OR (CAST(:role AS text) IS NOT NULL AND visibility->'roles' ? CAST(:role AS text))) AND (visibility->'departments' IS NULL OR (CAST(:department AS text) IS NOT NULL AND visibility->'departments' ? CAST(:department AS text)))))")
    if category: where.append("category=:category");params["category"]=category
    rows=(await session.execute(text("SELECT category,info_key,title,content,data,valid_from,valid_until,updated_at FROM campus_information WHERE " + " AND ".join(where) + " ORDER BY category,info_key"),params)).mappings().all()
    return {"items":[dict(r) for r in rows],"total":len(rows),"request_id":str(request.state.request_id)}


@router.get("/campus/info/{key}")
async def campus_info_by_key(key: str, user: dict | None = Depends(optional_user), session: AsyncSession = Depends(get_session)):
    row=(await session.execute(text("SELECT category,info_key,title,content,data,valid_from,valid_until,updated_at FROM campus_information WHERE info_key=:key AND (valid_from IS NULL OR valid_from<=current_date) AND (valid_until IS NULL OR valid_until>=current_date) AND (COALESCE((visibility->>'public')::boolean,(visibility->'roles' IS NULL AND visibility->'departments' IS NULL)) OR ((visibility->'roles' IS NULL OR (CAST(:role AS text) IS NOT NULL AND visibility->'roles' ? CAST(:role AS text))) AND (visibility->'departments' IS NULL OR (CAST(:department AS text) IS NOT NULL AND visibility->'departments' ? CAST(:department AS text)))))"),{"key":key,"role":user.get("role") if user else None,"department":user.get("department_code") if user else None})).mappings().first()
    if not row: raise HTTPException(404,detail={"code":"CAMPUS_INFO_NOT_FOUND","message":"Information key not found"})
    return dict(row)


@router.put("/admin/campus/info/{key}", dependencies=[Depends(admin)])
async def upsert_campus_info(key: str, body: dict[str, Any], request: Request, user: dict = Depends(admin), session: AsyncSession = Depends(get_session)):
    if not body.get("category") or not body.get("title"): raise HTTPException(422,detail={"code":"INVALID_CAMPUS_INFO","message":"category and title are required"})
    visibility=body.get("visibility",{})
    if not isinstance(visibility,dict): raise HTTPException(422,detail={"code":"INVALID_CAMPUS_INFO","message":"visibility must be an object"})
    visibility=_restrict_department_scope(visibility,user)
    try:
        valid_from,valid_until=(date.fromisoformat(body[k]) if body.get(k) else None for k in ("valid_from","valid_until"))
    except (TypeError,ValueError):
        raise HTTPException(422,detail={"code":"INVALID_CAMPUS_INFO","message":"valid_from and valid_until must be ISO dates"})
    if valid_from and valid_until and valid_until<valid_from:
        raise HTTPException(422,detail={"code":"INVALID_CAMPUS_INFO","message":"valid_until cannot precede valid_from"})
    existing=(await session.execute(text("SELECT visibility FROM campus_information WHERE category=:category AND info_key=:key"),
                                    {"category":body["category"],"key":key})).mappings().first()
    if user["role"]=="department_admin" and existing:
        existing_visibility=existing["visibility"] or {}
        if existing_visibility.get("public") is True or user.get("department_code") not in existing_visibility.get("departments",[]):
            raise HTTPException(403,detail={"code":"FORBIDDEN","message":"Cannot replace campus information outside your department scope"})
    if body.get("document_id"):
        source=(await session.execute(text("SELECT permitted_departments FROM documents WHERE id=:id"),{"id":body["document_id"]})).mappings().first()
        if not source: raise HTTPException(404,detail={"code":"DOCUMENT_NOT_FOUND","message":"Source document not found"})
        _ensure_department_document(source,user)
    await session.execute(text("""
      INSERT INTO campus_information(id,category,info_key,title,content,data,document_id,visibility,valid_from,valid_until,updated_at)
      VALUES(:id,:category,:key,:title,:content,CAST(:data AS jsonb),:document,CAST(:visibility AS jsonb),:valid_from,:valid_until,now())
      ON CONFLICT(category,info_key) DO UPDATE SET title=EXCLUDED.title,content=EXCLUDED.content,data=EXCLUDED.data,
       document_id=EXCLUDED.document_id,visibility=EXCLUDED.visibility,valid_from=EXCLUDED.valid_from,
       valid_until=EXCLUDED.valid_until,updated_at=now()
    """),{"id":uuid4(),"category":body["category"],"key":key,"title":body["title"],"content":body.get("content"),"data":json.dumps(body.get("data",{})),"document":body.get("document_id"),"visibility":json.dumps(visibility),"valid_from":valid_from,"valid_until":valid_until})
    await session.execute(text("INSERT INTO audit_log(id,user_id,action,entity_type,entity_id,request_id) VALUES(:id,:user,'campus_info.updated','campus_information',NULL,:request)"),
                          {"id":uuid4(),"user":user["id"],"request":request.state.request_id})
    await session.commit()
    return {"key":key,"status":"saved","request_id":str(request.state.request_id)}


@router.get("/admin/audit-log", dependencies=[Depends(platform_admin)])
async def audit_log(request: Request, page: int = Query(1, ge=1), limit: int = Query(50, ge=1, le=100),
                    user_id: UUID | None = None, action: str | None = None,
                    user: dict = Depends(platform_admin), session: AsyncSession = Depends(get_session)):
    where=["true"];params:dict[str,Any]={}
    for key,col,value in (("user_id","user_id",user_id),("action","action",action)):
        if value is not None: where.append(f"{col}=:{key}");params[key]=value
    clause=" WHERE "+" AND ".join(where)
    total=(await session.execute(text("SELECT count(*) FROM audit_log"+clause),params)).scalar_one()
    params.update({"limit":limit,"offset":(page-1)*limit})
    rows=(await session.execute(text("SELECT * FROM audit_log"+clause+" ORDER BY created_at DESC LIMIT :limit OFFSET :offset"),params)).mappings().all()
    return {"items":[dict(r) for r in rows],"total":total,"page":page,"limit":limit,"request_id":str(request.state.request_id)}
