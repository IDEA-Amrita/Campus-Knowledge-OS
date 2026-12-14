"""Page and heading aware chunking, preserving source page references."""
from app.worker import _structural_chunks


def chunk_pages(pages: list[str]) -> list[dict]:
    return _structural_chunks(pages)
