"""Words that the end of a line cut in two, such as "En gineering" and "Manufacturin g"."""

import re
from functools import lru_cache
from pathlib import Path

_LIST = Path(__file__).resolve().parents[2] / "campus" / "words.txt"
_TWO_PIECES = re.compile(r"\b([A-Za-z]+) ([a-z]+)\b")


@lru_cache
def _english() -> frozenset[str]:
    return frozenset(_LIST.read_text(encoding="utf-8").split())


def _is_word(text: str) -> bool:
    return len(text) > 1 and text.lower() in _english()


def whole_words(text: str) -> str:
    """Joins two pieces when they make a word and are not both words themselves. "Gl impses" is no two words either."""

    def joined(found: re.Match[str]) -> str:
        first, second = found.groups()
        if _is_word(first + second) and not (_is_word(first) and _is_word(second)):
            return first + second
        cut = re.fullmatch(r"[A-Z][a-z]?", first) and first not in ("Dr", "Mr", "Ms", "A", "I")
        return first + second if cut and len(second) > 3 and not _is_word(first) and not _is_word(second) else found[0]

    return _TWO_PIECES.sub(joined, text)
