import json
import logging
import asyncio
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response

from app.api.v1.documents import router as documents_router
from app.api.v1.auth import router as auth_router, users_router
from app.api.v1.curriculum import router as curriculum_router
from app.api.v1.notices import router as notices_router
from app.api.v1.pyq import router as pyq_router
from app.api.v1.chat import router as chat_router
from app.api.v1.admin import router as admin_router
from app.api.v1.sources import router as sources_router
from app.api.v1.source_admin import router as source_admin_router
from app.core.config import get_settings
from app.core.database import engine
from app.workers.embedding import run_embedding_loop
from app.workers.recovery import QUEUE_NAME, run_recovery_loop
from redis import Redis
from redis.exceptions import RedisError
from rq import Queue, Worker
from sqlalchemy import text

settings = get_settings()
logger = logging.getLogger("campus_os")


@asynccontextmanager
async def lifespan(_: FastAPI):
    stop_recovery = asyncio.Event()
    # Separate tasks, so a slow provider never delays recovery.
    tasks = [asyncio.create_task(run_recovery_loop(stop_recovery), name="ingestion-outbox-recovery"),
             asyncio.create_task(run_embedding_loop(stop_recovery), name="background-embedding")]
    try:
        yield
    finally:
        stop_recovery.set()
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await engine.dispose()


app = FastAPI(title=settings.app_name, version="0.1.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_credentials=True,
                   allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"], allow_headers=["*"],
                   expose_headers=["X-Request-ID", "X-Timestamp", "X-Page-Count"])


@app.middleware("http")
async def attach_request_id(request: Request, call_next):
    request_id = uuid4()
    request.state.request_id = request_id
    response = await call_next(request)
    response.headers["X-Request-ID"] = str(request_id)
    response.headers["X-Timestamp"] = datetime.now(UTC).isoformat()
    if "application/json" in response.headers.get("content-type", ""):
        payload = b"".join([part async for part in response.body_iterator])
        changed = False
        try:
            body = json.loads(payload)
            if isinstance(body, dict):
                body.setdefault("request_id", str(request_id))
                body.setdefault("timestamp", datetime.now(UTC).isoformat())
                payload = json.dumps(body, default=str).encode("utf-8")
                changed = True
        except (ValueError, TypeError):
            pass
        rebuilt = Response(content=payload, status_code=response.status_code, background=response.background)
        # Preserve raw headers, including repeated headers such as Set-Cookie.
        rebuilt.raw_headers = list(response.raw_headers)
        if changed:
            rebuilt.raw_headers = [(name, value) for name, value in rebuilt.raw_headers
                                   if name.lower() != b"content-length"]
            if response.status_code not in {204, 304}:
                rebuilt.raw_headers.append((b"content-length", str(len(payload)).encode("latin-1")))
        return rebuilt
    return response


@app.exception_handler(Exception)
async def unexpected_error(request: Request, exc: Exception):
    request_id = getattr(request.state, "request_id", uuid4())
    logger.exception("Unhandled API error request_id=%s path=%s", request_id, request.url.path)
    return JSONResponse(status_code=500, content={"code": "INTERNAL_ERROR", "message": "Request could not be completed",
                                                  "details": {}, "request_id": str(request_id)})


@app.exception_handler(HTTPException)
async def api_error(request: Request, exc: HTTPException):
    request_id = getattr(request.state, "request_id", uuid4())
    detail = exc.detail if isinstance(exc.detail, dict) else {"message": str(exc.detail)}
    return JSONResponse(status_code=exc.status_code,
                        content={"code": detail.get("code", "HTTP_ERROR"),
                                 "message": detail.get("message", "Request could not be completed"),
                                 "details": {k:v for k,v in detail.items() if k not in ("code","message")},
                                 "request_id": str(request_id)}, headers=exc.headers)


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    request_id=getattr(request.state,"request_id",uuid4())
    errors=[{"location":[str(part) for part in item.get("loc",[])],"message":item.get("msg","Invalid value")} for item in exc.errors()]
    return JSONResponse(status_code=422,content={"code":"VALIDATION_ERROR","message":"Request fields are invalid",
        "details":{"errors":errors},"request_id":str(request_id)})


@app.get("/health", tags=["health"])
async def health(request: Request):
    request_id = str(request.state.request_id)
    try:
        async with engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
    except Exception:
        return JSONResponse(status_code=503, content={"status":"database_unavailable","request_id":request_id})
    return {"status": "ok", "database": "ok", "request_id": request_id}


def _queue_state() -> dict:
    connection = Redis.from_url(settings.redis_url, socket_connect_timeout=2, socket_timeout=2)
    try:
        queue = Queue(QUEUE_NAME, connection=connection)
        return {"redis": "ok", "workers": Worker.count(queue=queue), "queued": queue.count}
    except RedisError:
        return {"redis": "unavailable", "workers": 0, "queued": None}
    finally:
        connection.close()


@app.get("/ready", tags=["health"])
async def ready():
    """Dependency state. Reading needs only the database; uploads also need Redis and a worker."""
    try:
        async with engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
        database = "ok"
    except Exception:
        database = "unavailable"
    queue = await asyncio.to_thread(_queue_state)
    ingestion = queue["redis"] == "ok" and queue["workers"] > 0
    return JSONResponse(status_code=200 if database == "ok" else 503, content={
        "status": "unavailable" if database != "ok" else "ready" if ingestion else "degraded", "database": database,
        **queue, "ai_provider": settings.active_ai_provider})


app.include_router(documents_router, prefix=settings.api_prefix)
app.include_router(auth_router, prefix=settings.api_prefix)
app.include_router(users_router, prefix=settings.api_prefix)
app.include_router(curriculum_router, prefix=settings.api_prefix)
app.include_router(notices_router, prefix=settings.api_prefix)
app.include_router(pyq_router, prefix=settings.api_prefix)
app.include_router(chat_router, prefix=settings.api_prefix)
app.include_router(admin_router, prefix=settings.api_prefix)
app.include_router(sources_router, prefix=settings.api_prefix)
app.include_router(source_admin_router, prefix=settings.api_prefix)
