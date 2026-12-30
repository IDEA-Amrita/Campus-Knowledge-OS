"""Pictures of stored pages. PDF work runs in a process of its own, so a broken file can't take the server down."""

import asyncio
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from functools import lru_cache
from multiprocessing import get_context
from typing import Any

from app.core.exceptions import AppError
from app.core.storage import get_storage
from app.models import Document
from app.processing.common.page_image import render_page

Box = tuple[float, float, float, float]


@lru_cache
def _renderer() -> ProcessPoolExecutor:
    return ProcessPoolExecutor(1, mp_context=get_context("spawn"), max_tasks_per_child=200)


def close_renderer() -> None:
    if _renderer.cache_info().currsize:
        _renderer().shutdown(wait=False, cancel_futures=True)
        _renderer.cache_clear()


async def _rendered(*page: Any) -> bytes | None:
    found: bytes | None = await asyncio.get_running_loop().run_in_executor(_renderer(), render_page, *page)
    return found


async def picture(document: Document, page: int, scale: float, region: Box | None = None) -> bytes:
    """A page, or the part of it inside the region, as PNG. The caller has checked who may see the document."""
    path = get_storage().path(document.storage_path)
    if not path.is_file():
        raise AppError(404, "NOT_FOUND", "The original file is missing")
    try:
        found = await _rendered(path, document.mime_type, page, scale, region)
    except BrokenProcessPool:
        # The process was killed. Without a new one, no page could be shown until the next start.
        _renderer.cache_clear()
        found = await _rendered(path, document.mime_type, page, scale, region)
    if found is None:
        raise AppError(404, "NOT_FOUND", "The document has no such page")
    return found
