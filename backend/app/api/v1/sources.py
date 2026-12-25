"""Open the original document or a rendered page behind a citation."""
import asyncio
from pathlib import Path
from uuid import UUID

import pymupdf
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse, Response
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.background import BackgroundTask

from app.core.auth import discovery_user
from app.core.database import get_session
from app.services.access import readable_document
from app.services.document_storage import DocumentStorage

router = APIRouter(prefix="/documents", tags=["sources"])
PRIVATE = {"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"}


async def _original(document: dict) -> tuple[Path, bool]:
    try:
        return await DocumentStorage().download_to_temp(document["storage_key"].strip(), document["filename"])
    except (FileNotFoundError, ValueError) as exc:
        raise HTTPException(404, detail={"code": "SOURCE_FILE_MISSING",
                                         "message": "The original file is not in document storage"}) from exc


def _render(path: Path, page: int, width: int) -> tuple[bytes, int] | None:
    with pymupdf.open(path, filetype="pdf") as pdf:
        if page > pdf.page_count:
            return None
        source = pdf[page - 1]
        zoom = min(width / max(source.rect.width, 1), 4)
        return source.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False).tobytes("png"), pdf.page_count


@router.get("/{document_id}/file")
async def original_file(document_id: UUID, user: dict = Depends(discovery_user), session: AsyncSession = Depends(get_session)):
    document = await readable_document(session, user, document_id)
    path, temporary = await _original(document)
    return FileResponse(path, media_type=document["content_type"], filename=document["filename"],
                        content_disposition_type="inline", headers=PRIVATE,
                        background=BackgroundTask(path.unlink, missing_ok=True) if temporary else None)


@router.get("/{document_id}/pages/{page}")
async def page_image(document_id: UUID, page: int, width: int = Query(1100, ge=200, le=2000),
                     user: dict = Depends(discovery_user), session: AsyncSession = Depends(get_session)):
    document = await readable_document(session, user, document_id)
    if document["content_type"] != "application/pdf":
        raise HTTPException(415, detail={"code": "PAGE_VIEW_UNSUPPORTED", "message": "Only PDF documents have page images"})
    path, temporary = await _original(document)
    try:
        rendered = await asyncio.to_thread(_render, path, page, width) if page >= 1 else None
    finally:
        if temporary:
            path.unlink(missing_ok=True)
    if rendered is None:
        raise HTTPException(404, detail={"code": "PAGE_NOT_FOUND", "message": "The document does not have that page"})
    image, count = rendered
    return Response(image, media_type="image/png", headers={**PRIVATE, "X-Page-Count": str(count)})
