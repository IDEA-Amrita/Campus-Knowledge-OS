"""Links a question to a unit of the syllabus and to the topic printed there."""

import re
from collections.abc import Sequence
from dataclasses import dataclass

# The blueprint asks for 0.50, but with this embedding model unrelated texts already reach 0.62. Units of one course
# are often only 0.01 apart, so the closest one counts only when it is clearly ahead.
MIN_SIMILARITY = 0.65
CLEARLY_AHEAD = 0.04
_WORD = re.compile(r"[a-z]{3,}")
_COMMON = set(
    "with that this from what which when where explain discuss describe define compare give write find using suitable "
    "example examples following different differentiate between difference various detail briefly state list used "
    "have does into your each their them also show draw neat sketch derive prove given consider method methods "
    "types type basic introduction concept concepts system systems application applications problem problems "
    "algorithm algorithms the and for how its one two are can any not using use has was out into all new case study "
    "overview theory principles features design analysis data structure structures implementation examples".split()
)


@dataclass
class Unit:
    number: int
    text: str
    vector: Sequence[float]


def _stems(text: str) -> set[str]:
    return {word.rstrip("s")[:6] for word in _WORD.findall(text.lower()) if word not in _COMMON}


def _topic(asked: set[str], unit: Unit) -> tuple[tuple[int, float], str | None]:
    """The printed topic that shares the most words with the question, if it shares at least half of its own."""
    best: tuple[tuple[int, float], str | None] = ((0, 0.0), None)
    # Lines are cut by the width of the page, not by topics.
    text = " ".join(unit.text.split())
    for topic in re.split(r"\s*[\u2013\u2014;:.,]\s*|\s-\s?|\s?-\s", text):
        topic = topic.strip(" ()-")
        words = _stems(topic)
        shared = len(words & asked)
        if words and shared >= len(words) / 2 and len(topic.split()) <= 8:
            best = max(best, ((shared, shared / len(words)), topic), key=lambda item: item[0])
    return best


def tag(question: str, vector: Sequence[float], units: Sequence[Unit]) -> tuple[int | None, str | None]:
    """The unit and printed topic of a question, or nothing when the syllabus doesn't settle it."""
    asked = _stems(question)
    # All vectors have length one, so this is the cosine similarity.
    close: dict[int, float] = {}
    topics: dict[int, tuple[tuple[int, float], str | None]] = {}
    for unit in units:
        similarity = sum(a * b for a, b in zip(vector, unit.vector, strict=True))
        close[unit.number] = max(similarity, close.get(unit.number, 0))
        topics[unit.number] = max(_topic(asked, unit), topics.get(unit.number, ((0, 0.0), None)), key=lambda t: t[0])
    if not close:
        return None, None
    most = max(score for score, _ in topics.values())
    if most[0]:
        # A topic printed in several units is settled by the meaning of the whole question.
        number = max((n for n, (score, _) in topics.items() if score == most), key=lambda n: close[n])
        return number, (topics[number][1] or "")[:255]
    first, *others = sorted(close, key=lambda n: -close[n])
    ahead = close[first] - (close[others[0]] if others else 0)
    return (first, None) if close[first] >= MIN_SIMILARITY and ahead >= CLEARLY_AHEAD else (None, None)
