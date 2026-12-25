"""Notice metadata extraction helpers."""
from processing.notices.candidates import notice_candidates  # noqa: F401
from processing.text_dates import find_dates


def extract_dates(text: str):
    return find_dates(text)
