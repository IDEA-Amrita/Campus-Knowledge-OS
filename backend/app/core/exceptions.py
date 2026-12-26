"""One error shape for every failure: code, message, details, request_id."""

from typing import Any

import structlog
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from redis.exceptions import RedisError
from starlette.exceptions import HTTPException

log = structlog.get_logger()

_CODES = {401: "UNAUTHORIZED", 403: "FORBIDDEN", 404: "NOT_FOUND", 409: "CONFLICT", 422: "VALIDATION_ERROR"}


class AppError(Exception):
    def __init__(self, status: int, code: str, message: str, headers: dict[str, str] | None = None) -> None:
        super().__init__(message)
        self.status, self.code, self.message, self.headers = status, code, message, headers


def unauthorized(message: str = "Sign in to continue") -> AppError:
    return AppError(401, "UNAUTHORIZED", message, {"WWW-Authenticate": "Bearer"})


def _response(
    request: Request, status: int, code: str, message: str, details: Any = None, headers: Any = None
) -> JSONResponse:
    body = {
        "code": code,
        "message": message,
        "details": details or {},
        "request_id": getattr(request.state, "request_id", None),
    }
    return JSONResponse(body, status_code=status, headers=headers)


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def app_error(request: Request, exc: AppError) -> JSONResponse:
        return _response(request, exc.status, exc.code, exc.message, headers=exc.headers)

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException) -> JSONResponse:
        return _response(
            request, exc.status_code, _CODES.get(exc.status_code, "ERROR"), str(exc.detail), headers=exc.headers
        )

    @app.exception_handler(RequestValidationError)
    async def invalid(request: Request, exc: RequestValidationError) -> JSONResponse:
        # The rejected value is left out because it can be a password.
        errors = [{"field": ".".join(str(part) for part in e["loc"][1:]), "problem": e["msg"]} for e in exc.errors()]
        return _response(request, 422, "VALIDATION_ERROR", "Some fields are not valid", {"errors": errors})

    @app.exception_handler(RedisError)
    async def redis_down(request: Request, exc: RedisError) -> JSONResponse:
        # Signed-out tokens are listed in Redis, so requests are refused while it cannot be read.
        log.error("redis_unavailable", error=type(exc).__name__)
        return _response(request, 503, "SERVICE_UNAVAILABLE", "The service is temporarily unavailable")
