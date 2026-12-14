"""Question boundary parsing entry point used by the ingestion worker."""
from app.worker import _questions


def detect_questions(pages: list[str]) -> list[dict]:
    return _questions(pages)
