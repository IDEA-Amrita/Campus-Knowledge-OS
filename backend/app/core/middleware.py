from time import perf_counter
from uuid import uuid4

import structlog
from starlette.datastructures import MutableHeaders
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

log = structlog.get_logger()


class RequestContextMiddleware:
    """Give each request an id, log one line for it, and turn crashes into the standard error."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request_id, started, status = str(uuid4()), perf_counter(), 500
        scope.setdefault("state", {})["request_id"] = request_id
        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(request_id=request_id)
        began = False

        async def send_with_id(message: Message) -> None:
            nonlocal status, began
            if message["type"] == "http.response.start":
                began, status = True, message["status"]
                MutableHeaders(scope=message)["X-Request-ID"] = request_id
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        except Exception:
            log.exception("unhandled_error")
            if began:
                raise
            body = {
                "code": "INTERNAL_ERROR",
                "message": "Something went wrong on our side",
                "details": {},
                "request_id": request_id,
            }
            await JSONResponse(body, status_code=500)(scope, receive, send_with_id)
        finally:
            elapsed = round((perf_counter() - started) * 1000)
            log.info("request", method=scope["method"], path=scope["path"], status=status, ms=elapsed)
