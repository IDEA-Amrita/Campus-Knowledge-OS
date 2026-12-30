"""Names of people as they are printed in timetables and lists, with the full stops where they belong."""

import re

_HONORIFIC = re.compile(r"\b(Dr|Mr|Mrs|Ms|Prof|Br)\b\s*[.,]?\s*(?=[A-Z])")
# "Dr. Asha. V", "Dr. Asha . V" and "Dr. Asha .V" for "Dr. Asha V". An honorific keeps its full stop.
_AFTER_A_NAME = re.compile(r"(?<!\bProf)(?<=[a-z]{3})\s*\.\s*(?=[A-Z])")
_INITIALS = re.compile(r"\b([A-Z])\s?\.\s?(?=[A-Z]\b)")


def person_name(printed: str) -> str:
    """ "Dr.Asha. V" and "Mr.Ravi.A.K." as "Dr. Asha V" and "Mr. Ravi A. K". Works on a list of people as well."""
    text = _HONORIFIC.sub(r"\1. ", " ".join(printed.split()))
    text = _INITIALS.sub(r"\1. ", _AFTER_A_NAME.sub(" ", text))
    text = re.sub(r"\s+\.", ".", text)
    return re.sub(r"(?<=\b[A-Z])\.(?=\s*(?:[;,)]|$))", "", text).strip()
