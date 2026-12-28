from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.router import router
from app.core.config import get_settings
from app.core.database import get_engine
from app.core.exceptions import install_error_handlers
from app.core.logging import configure_logging
from app.core.middleware import RequestContextMiddleware
from app.core.redis import get_redis
from app.services.document_service import close_pool
from app.services.pictures import close_renderer


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    yield
    close_renderer()
    await close_pool()
    await get_redis().aclose()
    await get_engine().dispose()


def create_app() -> FastAPI:
    configure_logging()
    # The API reference is for development. Without its schema both reference pages are off as well.
    schema = None if get_settings().app_env == "production" else "/openapi.json"
    app = FastAPI(title="Campus Knowledge OS", version="1.0.0", lifespan=lifespan, openapi_url=schema)
    install_error_handlers(app)
    app.include_router(router)
    app.add_middleware(RequestContextMiddleware)
    # Added last so that it wraps every response, including errors.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=get_settings().cors_origins,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
        expose_headers=["X-Request-ID", "Retry-After"],
    )
    return app


app = create_app()
