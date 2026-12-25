"""Operate institutional sources: status, schedule, sync, and chosen imports."""
import asyncio
import json
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from redis.exceptions import RedisError
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.connectors import CONNECTORS, UNAVAILABLE
from app.core.auth import require_roles
from app.core.database import get_session
from app.workers.sources import STALE_AFTER, enqueue

router = APIRouter(prefix="/admin/sources", tags=["source connectors"])
# Imported content reaches the whole campus, so departments cannot run connectors.
operator = require_roles("platform_admin")


def _connector(key: str):
    if key not in CONNECTORS:
        raise HTTPException(404, detail={"code": "SOURCE_NOT_FOUND", "message": "Unknown source"})
    return CONNECTORS[key]


async def _audit(session: AsyncSession, request: Request, user: dict, action: str, context: dict) -> None:
    await session.execute(text("""
        INSERT INTO audit_log(id,user_id,action,entity_type,context,request_id)
        VALUES(:id,:user,:action,'source',CAST(:context AS jsonb),:request)
    """), {"id": uuid4(), "user": user["id"], "action": action, "context": json.dumps(context),
           "request": request.state.request_id})


async def _queue(function: str, *arguments: str) -> None:
    try:
        await asyncio.to_thread(enqueue, function, *arguments)
    except RedisError as exc:
        raise HTTPException(503, detail={"code": "QUEUE_UNAVAILABLE", "message": "The job queue is unavailable. Try again shortly"}) from exc


@router.get("")
async def list_sources(user: dict = Depends(operator), session: AsyncSession = Depends(get_session)):
    rows = {row["key"]: dict(row) for row in (await session.execute(text("SELECT * FROM sources"))).mappings()}
    counts: dict[str, dict[str, int]] = {}
    for row in (await session.execute(text("SELECT source_key,state,count(*) AS total FROM source_items GROUP BY 1,2"))).mappings():
        counts.setdefault(row["source_key"], {})[row["state"]] = row["total"]
    categories: dict[str, dict[str, dict[str, int]]] = {}
    for row in (await session.execute(text("SELECT source_key,category,state,count(*) AS total FROM source_items GROUP BY 1,2,3"))).mappings():
        categories.setdefault(row["source_key"], {}).setdefault(row["category"], {})[row["state"]] = row["total"]
    fresh = {"enabled": False, "interval_hours": 24, "status": "idle", "last_error": None,
             "last_started_at": None, "last_succeeded_at": None}
    return {"sources": [{**fresh, **rows.get(key, {}), "key": key, "name": connector.name, "host": connector.host,
                         "items": counts.get(key, {}), "categories": categories.get(key, {}),
                         "automatic": sorted(connector.automatic)} for key, connector in CONNECTORS.items()],
            "unavailable": list(UNAVAILABLE)}


class SourceSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool
    interval_hours: int = Field(default=24, ge=1, le=720)


@router.patch("/{key}")
async def update_source(key: str, body: SourceSettings, request: Request, user: dict = Depends(operator),
                        session: AsyncSession = Depends(get_session)):
    _connector(key)
    await session.execute(text("""
        INSERT INTO sources(key,enabled,interval_hours) VALUES(:key,:enabled,:hours)
        ON CONFLICT(key) DO UPDATE SET enabled=EXCLUDED.enabled,interval_hours=EXCLUDED.interval_hours
    """), {"key": key, "enabled": body.enabled, "hours": body.interval_hours})
    await _audit(session, request, user, "source.updated", {"key": key, **body.model_dump()})
    await session.commit()
    return {"key": key, **body.model_dump()}


@router.post("/{key}/sync", status_code=202)
async def start_sync(key: str, request: Request, user: dict = Depends(operator), session: AsyncSession = Depends(get_session)):
    _connector(key)
    await session.execute(text("INSERT INTO sources(key) VALUES(:key) ON CONFLICT DO NOTHING"), {"key": key})
    claimed = await session.scalar(text("""
        UPDATE sources SET status='queued',last_started_at=now(),last_error=NULL WHERE key=:key
          AND (status NOT IN ('queued','running') OR last_started_at<=now()-CAST(:stale AS interval)) RETURNING key
    """), {"key": key, "stale": STALE_AFTER})
    if claimed is None:
        raise HTTPException(409, detail={"code": "SYNC_RUNNING", "message": "This source is already syncing"})
    await _audit(session, request, user, "source.sync_requested", {"key": key})
    # Queue before committing: a queue failure must not leave the source marked as queued.
    await _queue("sync_source", key)
    await session.commit()
    return {"key": key, "status": "queued"}


@router.get("/{key}/items")
async def list_items(key: str, doc_type: Literal["notice", "curriculum", "campus"] | None = None,
                     category: str | None = Query(None, max_length=30),
                     state: Literal["discovered", "imported", "failed"] | None = None,
                     page: int = Query(1, ge=1), limit: int = Query(100, ge=1, le=200),
                     user: dict = Depends(operator), session: AsyncSession = Depends(get_session)):
    _connector(key)
    where, params = ["i.source_key=:key"], {"key": key, "limit": limit, "offset": (page - 1) * limit}
    for name, value in (("doc_type", doc_type), ("category", category), ("state", state)):
        if value:
            where.append(f"i.{name}=:{name}")
            params[name] = value
    base = "FROM source_items i LEFT JOIN documents d ON d.id=i.document_id WHERE " + " AND ".join(where)
    total = await session.scalar(text("SELECT count(*) " + base), params)
    rows = (await session.execute(text("SELECT i.*,d.status AS document_status " + base +
            " ORDER BY i.published_on DESC NULLS LAST,i.regulation_year DESC NULLS LAST,i.title,i.id LIMIT :limit OFFSET :offset"), params)).mappings().all()
    return {"items": [dict(row) for row in rows], "total": total, "page": page, "limit": limit}


class CategoryChoice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    category: str = Field(min_length=1, max_length=30)


@router.post("/{key}/import", status_code=202)
async def import_category(key: str, body: CategoryChoice, request: Request, user: dict = Depends(operator),
                          session: AsyncSession = Depends(get_session)):
    """Import everything listed in one category. Curricula without a programme and year are skipped."""
    _connector(key)
    total = await session.scalar(text("""
        SELECT count(*) FROM source_items WHERE source_key=:key AND category=:category AND state<>'imported'
          AND (doc_type<>'curriculum' OR (department_code IS NOT NULL AND regulation_year IS NOT NULL))
    """), {"key": key, "category": body.category})
    if not total:
        raise HTTPException(409, detail={"code": "NOTHING_TO_IMPORT", "message": "Nothing in this category is ready to import"})
    await _audit(session, request, user, "source.category_import_requested", {"key": key, "category": body.category, "items": total})
    await _queue("import_source_category", key, body.category, str(user["id"]))
    await session.commit()
    return {"key": key, "category": body.category, "items": total, "status": "queued"}


class ImportChoice(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    department_code: str | None = Field(default=None, max_length=20, pattern=r"^[A-Za-z0-9-]+$")
    regulation_year: str | None = Field(default=None, pattern=r"^20\d{2}$")


@router.post("/items/{item_id}/import", status_code=202)
async def import_chosen(item_id: UUID, body: ImportChoice, request: Request, user: dict = Depends(operator),
                        session: AsyncSession = Depends(get_session)):
    item = (await session.execute(text("SELECT * FROM source_items WHERE id=:id FOR UPDATE"), {"id": item_id})).mappings().first()
    if item is None:
        raise HTTPException(404, detail={"code": "ITEM_NOT_FOUND", "message": "Source item not found"})
    if item["state"] == "imported":
        raise HTTPException(409, detail={"code": "ALREADY_IMPORTED", "message": "This item is already imported"})
    if item["doc_type"] == "curriculum" and not (body.department_code and body.regulation_year):
        raise HTTPException(422, detail={"code": "PROGRAMME_REQUIRED", "message": "Confirm the department and regulation year first"})
    await session.execute(text("UPDATE source_items SET department_code=:department,regulation_year=:regulation,state='discovered',error=NULL WHERE id=:id"),
                          {"id": item_id, "department": body.department_code.upper() if body.department_code else None,
                           "regulation": body.regulation_year})
    await _audit(session, request, user, "source.import_requested", {"url": item["url"], **body.model_dump()})
    await session.commit()
    await _queue("import_source_item", str(item_id), str(user["id"]))
    return {"id": str(item_id), "status": "queued"}
