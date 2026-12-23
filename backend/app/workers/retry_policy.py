"""Shared retry policy for durable ingestion work."""
import httpx
from sqlalchemy.exc import InterfaceError, OperationalError


MAX_PROCESSING_ATTEMPTS = 3
RETRY_BASE_SECONDS = 2
RETRY_MAX_SECONDS = 300


def retry_delay(attempt: int) -> int:
    """Return capped exponential backoff for a one-based attempt number."""
    return min(RETRY_MAX_SECONDS, RETRY_BASE_SECONDS ** max(attempt, 1))


def is_retryable_error(error: Exception) -> bool:
    if isinstance(error, (httpx.TransportError, ConnectionError, TimeoutError,
                          OperationalError, InterfaceError)):
        return True
    if isinstance(error, httpx.HTTPStatusError):
        return error.response.status_code in {408, 425, 429, 500, 502, 503, 504}
    return False
