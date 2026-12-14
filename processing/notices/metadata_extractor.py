"""Notice metadata extraction helpers."""
from app.worker import _date_matches


def extract_dates(text: str):
    return _date_matches(text)
