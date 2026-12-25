import logging

import structlog

from app.core.config import get_settings


def configure_logging() -> None:
    """JSON lines in production, readable lines elsewhere. Each line carries the request id."""
    renderer: structlog.types.Processor = (
        structlog.processors.JSONRenderer()
        if get_settings().app_env == "production"
        else structlog.dev.ConsoleRenderer(colors=False)
    )
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            structlog.processors.format_exc_info,
            renderer,
        ],
        wrapper_class=structlog.make_filtering_bound_logger(logging.INFO),
        cache_logger_on_first_use=True,
    )
    # The request middleware writes its own access line.
    logging.getLogger("uvicorn.access").disabled = True
