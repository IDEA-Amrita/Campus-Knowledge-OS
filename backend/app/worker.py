"""Compatibility exports for older queued RQ jobs and processing helpers."""
from app.workers.ingestion import process_document
from processing.curriculum.chunker import chunk_pages as _structural_chunks
from processing.curriculum.extractor import extract_pages as _extract_pages
from processing.pyq.parser import parse_questions as _questions
from processing.text_dates import find_dates as _date_matches

__all__ = ["process_document", "_structural_chunks", "_extract_pages", "_questions", "_date_matches"]
