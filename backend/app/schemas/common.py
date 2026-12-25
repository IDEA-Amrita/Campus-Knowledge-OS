from typing import Any

from pydantic import BaseModel


class ErrorResponse(BaseModel):
    code: str
    message: str
    details: dict[str, Any]
    request_id: str | None


class Envelope(BaseModel):
    request_id: str
