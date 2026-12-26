"""One page of a stored file as a PNG picture. Called through a separate process, like all PDF work."""

from pathlib import Path

import pymupdf

from app.processing.common.pdf_reader import file_kind

MAX_PIXELS = 3000


def render_page(
    path: Path, mime_type: str, page_number: int, scale: float, region: tuple[float, float, float, float] | None = None
) -> bytes | None:
    """None when the file has no such page. A region, in points, cuts out one part of it."""
    if mime_type.startswith("text/"):
        # The built-in font lacks some letters, and the saved web pages are plain text.
        story = pymupdf.open(stream=path.read_bytes(), filetype="txt")
    elif mime_type.startswith("image/"):
        story = pymupdf.open(path)
    else:
        story = pymupdf.open(path, filetype=file_kind(mime_type))
    with story as document:
        if not 1 <= page_number <= document.page_count:
            return None
        page = document[page_number - 1]
        clip = page.rect if region is None else pymupdf.Rect(region) & page.rect
        if clip.is_empty:
            return None
        scale = min(scale, MAX_PIXELS / max(clip.width, clip.height, 1))
        return page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), clip=clip, alpha=False).tobytes("png")
