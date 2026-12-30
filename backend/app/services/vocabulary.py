"""The words that the stored documents print, so that a term or a name is never taken for a slip of the keyboard.

Counting them takes some seconds. The worker does it a few times a day and leaves the result in Redis.
"""

import json
import time
from dataclasses import dataclass
from typing import Any

from sqlalchemy import text

from app.core.database import get_sessionmaker
from app.core.redis import get_redis

_KEY = "vocabulary:1"
_KEPT_SECONDS = 7 * 86400
_READ_AGAIN_SECONDS = 900
_PRINTED = text(
    """
    select word, sum(ndoc)::int from (
        select word, ndoc from ts_stat($$select to_tsvector('simple', content) from curriculum_chunks$$)
        union all
        select word, ndoc from ts_stat($$select to_tsvector('simple', content) from campus_chunks$$)
        union all
        select word, ndoc from ts_stat($$select to_tsvector('simple', content) from notice_chunks$$)
        union all
        select word, ndoc from ts_stat($$select to_tsvector('simple', question_text) from pyq_questions$$)
    ) as counted
    where word ~ '^[a-z]{3,20}$'
    group by word
    """
)
_NAMES = text(
    """
    select distinct word from timetable_entries,
        regexp_split_to_table(lower(concat_ws(' ', faculty, helpers)), '[^a-z]+') as word
    where length(word) > 2
    """
)
_COURSES = text(
    """
    select word from (
        select course_name as name from curriculum_courses union all select title from timetable_entries
    ) as named, regexp_split_to_table(lower(name), '[^a-z]+') as word
    where length(word) > 3
    group by word having count(*) > 2
    """
)


@dataclass(frozen=True)
class Vocabulary:
    printed: dict[str, int]  # In how many passages a word stands.
    names: frozenset[str]  # Of teachers.
    courses: frozenset[str]  # The words in the names of courses.


_read: tuple[float, Vocabulary | None] | None = None


async def count(_: dict[str, Any] | None = None) -> None:
    async with get_sessionmaker()() as db:
        printed = {word: times for word, times in (await db.execute(_PRINTED)).tuples()}
        names, courses = list(await db.scalars(_NAMES)), list(await db.scalars(_COURSES))
    kept = json.dumps({"printed": printed, "names": names, "courses": courses})
    await get_redis().set(_KEY, kept, ex=_KEPT_SECONDS)


async def current() -> Vocabulary | None:
    """None until the worker has counted the words for the first time."""
    global _read
    if _read is None or time.monotonic() - _read[0] > (_READ_AGAIN_SECONDS if _read[1] else 30):
        kept = await get_redis().get(_KEY)
        found = json.loads(kept) if kept else None
        words = Vocabulary(found["printed"], frozenset(found["names"]), frozenset(found["courses"])) if found else None
        _read = time.monotonic(), words
    return _read[1]
