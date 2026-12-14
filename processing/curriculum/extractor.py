"""Text extraction primitives used by the ingestion worker."""
from pathlib import Path

import pymupdf


def extract_pages(path: str | Path, content_type: str | None = None) -> list[str]:
    file_path = Path(path)
    if content_type == "text/plain" or file_path.suffix.lower() in {".txt", ".md"}:
        return [file_path.read_text(encoding="utf-8", errors="replace")]
    with pymupdf.open(file_path) as pdf:
        return [page.get_text("text") for page in pdf]
