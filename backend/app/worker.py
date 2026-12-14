"""Compatibility exports for older queued RQ jobs and processing helpers."""
from app.workers.ingestion import (
    _date_matches,
    _extract_pages,
    _questions,
    _structural_chunks,
    process_document,
)

__all__ = ["process_document"]
