"""Question boundary parsing entry point used by the ingestion worker."""
from processing.pyq.parser import parse_questions


def detect_questions(pages: list[str]) -> list[dict]:
    return parse_questions(pages)
