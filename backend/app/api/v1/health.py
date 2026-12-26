from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.core.config import get_settings
from app.core.database import get_engine
from app.core.redis import get_redis

router = APIRouter(tags=["health"])
WORKER_HEARTBEAT = "worker:heartbeat"


@router.get("/health")
async def health(request: Request) -> JSONResponse:
    """Shows which parts work. Providers are only checked for being set up, never called."""
    settings = get_settings()
    checks: dict[str, Any] = {"database": "ok", "pgvector": "ok", "redis": "ok", "worker": "ok"}
    try:
        async with get_engine().connect() as connection:
            version = await connection.scalar(text("SELECT extversion FROM pg_extension WHERE extname='vector'"))
            checks["pgvector"] = "ok" if version else "missing"
    except Exception:
        checks["database"] = checks["pgvector"] = "unavailable"
    try:
        checks["worker"] = "ok" if await get_redis().exists(WORKER_HEARTBEAT) else "not_running"
    except Exception:
        checks["redis"] = checks["worker"] = "unavailable"
    working = all(checks[name] == "ok" for name in ("database", "pgvector", "redis"))
    status = "unavailable" if not working else "ok" if checks["worker"] == "ok" else "degraded"
    providers = {
        "answers": {"provider": settings.llm_provider, "configured": settings.llm_configured},
        "embeddings": {"provider": settings.embedding_provider, "dimensions": settings.embedding_dimensions},
    }
    body = {"status": status, "checks": checks, "providers": providers, "request_id": request.state.request_id}
    return JSONResponse(body, status_code=200 if working else 503)
