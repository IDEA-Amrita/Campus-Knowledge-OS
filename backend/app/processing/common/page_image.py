"""One page of a stored file as a PNG picture. Called through a separate process, like all PDF work."""

from pathlib import Path

import pymupdf

MAX_PIXELS = 3000


def render_page(path: Path, mime_type: str, page_number: int, scale: float) -> bytes | None:
    """None when the file has no such page."""
    if mime_type.startswith("text/"):
        # The built-in font lacks some letters, and the saved web pages are plain text.
        story = pymupdf.open(stream=path.read_bytes(), filetype="txt")
    elif mime_type.startswith("image/"):
        story = pymupdf.open(path)
    else:
        story = pymupdf.open(path, filetype="pdf")
    with story as document:
        if not 1 <= page_number <= document.page_count:
            return None
        page = document[page_number - 1]
        scale = min(scale, MAX_PIXELS / max(page.rect.width, page.rect.height, 1))
        return page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False).tobytes("png")
