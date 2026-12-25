import asyncio
from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache
from multiprocessing import get_context
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Path, Query, Response
from sqlalchemy import or_, select

from app.api.deps import DB, User
from app.core.exceptions import AppError
from app.core.storage import get_storage
from app.models import Document
from app.processing.common.page_image import render_page
from app.services.rbac import manager_scope, reader_scope

router = APIRouter(prefix="/documents", tags=["documents"])


@lru_cache
def _renderer() -> ProcessPoolExecutor:
    return ProcessPoolExecutor(1, mp_context=get_context("spawn"), max_tasks_per_child=200)


def close_renderer() -> None:
    if _renderer.cache_info().currsize:
        _renderer().shutdown(wait=False, cancel_futures=True)
        _renderer.cache_clear()


@router.get("/{document_id}/page/{page_number}", response_class=Response)
async def page_image(
    db: DB,
    user: User,
    document_id: UUID,
    page_number: Annotated[int, Path(ge=1)],
    scale: Annotated[float, Query(ge=0.5, le=3)] = 2.0,
    bbox: Annotated[str | None, Query(pattern=r"^\d{1,5}(\.\d{1,3})?(,\d{1,5}(\.\d{1,3})?){3}$")] = None,
) -> Response:
    """The original page as a picture, or the part of it inside bbox (x0,y0,x1,y1 in points).

    The answer is the same whether a document is hidden or doesn't exist."""
    document = await db.scalar(
        select(Document).where(Document.id == document_id, or_(reader_scope(user), manager_scope(user)))
    )
    if document is None:
        raise AppError(403, "FORBIDDEN", "You can't open this document")
    region = None
    if bbox:
        x0, y0, x1, y1 = (float(value) for value in bbox.split(","))
        if x1 <= x0 or y1 <= y0:
            raise AppError(422, "VALIDATION_ERROR", "The region is empty")
        region = (x0, y0, x1, y1)
    path = get_storage().path(document.storage_path)
    if not path.is_file():
        raise AppError(404, "NOT_FOUND", "The original file is missing")
    picture = await asyncio.get_running_loop().run_in_executor(
        _renderer(), render_page, path, document.mime_type, page_number, scale, region
    )
    if picture is None:
        raise AppError(404, "NOT_FOUND", "The document has no such page")
    return Response(picture, media_type="image/png", headers={"Cache-Control": "private, max-age=3600"})
