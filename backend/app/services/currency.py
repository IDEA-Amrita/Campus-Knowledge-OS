"""Which documents are out of date, so that an old page never wins over the one that replaced it."""

import re
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Document
from app.schemas.auth import CurrentUser
from app.services.rbac import reader_scope

OLD_AFTER_YEARS = 2
_AGRICULTURE = "school of agriculture"
_YEAR = re.compile(r"(?<!\d)(20[0-4]\d)(?:\s?[-\u2013/]\s?(?:20)?\d{2}(?!\d))?(?!\d)")
_IN_ADDRESS = re.compile(r"/(20[0-4]\d)(?:-(?:20)?\d{2})?/")
# These years say whom a document is for, not how old it is.
_FOR_A_GROUP = re.compile(r"\b(?:admissions?|batch(?:es)?|admitted|regulations?)\b", re.IGNORECASE)


def year_of(title: str, address: str | None) -> int | None:
    """The year a campus document is from, when its title or address says so."""
    if not _FOR_A_GROUP.search(title) and (years := _YEAR.findall(title)):
        return int(years[-1])
    found = _IN_ADDRESS.search(address or "")
    return int(found[1]) if found else None


def _subject(title: str) -> str:
    """The title without its year. "NSS Special Camp 2025" and "NSS SPECIAL CAMP 2020" are editions of one page."""
    if _FOR_A_GROUP.search(title):
        return title
    return re.sub(r"[\W_]+", " ", _YEAR.sub(" ", title)).strip().lower()


def _about_agriculture(user: CurrentUser, question: str) -> bool:
    asked = re.search(r"\bagri|\barsm\b|\bb\.?sc\b", question.lower())
    return asked is not None or (user.department_code or "").startswith("AGRI")


def years_named(question: str) -> set[int]:
    return {int(year) for year in _YEAR.findall(question)}


async def replaced(db: AsyncSession, user: CurrentUser, question: str) -> set[UUID]:
    """Campus documents that another one the reader can open stands in for.

    That is a newer edition, unless the question names the year of the old one. The School of Agriculture also keeps its
    own copy of many pages, with other rules, which other students should not get instead of the campus one.
    """
    rows = await db.execute(
        select(Document.id, Document.title, Document.filename, Document.source_url).where(
            reader_scope(user), Document.doc_type == "campus"
        )
    )
    asked = years_named(question)
    editions: dict[str, list[tuple[int, UUID]]] = {}
    campus: set[str] = set()
    copies: list[tuple[str, UUID]] = []
    for key, title, filename, address in rows:
        name = re.sub(r" new$", "", _subject(title or filename))
        if name.startswith(_AGRICULTURE):
            copies.append((name.removeprefix(_AGRICULTURE).strip(), key))
        else:
            campus.add(name)
        if year := year_of(title or filename, address):
            editions.setdefault(_subject(title or filename), []).append((year, key))
    old = {
        key
        for group in editions.values()
        for year, key in group
        if year < max(other for other, _ in group) and year not in asked
    }
    if not _about_agriculture(user, question):
        old |= {key for name, key in copies if name in campus}
    return old


def weight(document: Document, user: CurrentUser, question: str) -> float:
    """How well a document fits the reader: their own programme and regulation first, other schools last."""
    title, text = document.title or document.filename, question.lower()
    asked = years_named(question)
    if document.doc_type == "curriculum":
        about = document.metadata_json
        if about.get("department_code") != user.department_code:
            # Another programme's syllabus, unless the question names it.
            named = set(re.findall(r"[a-z]{3,}", title.lower())) & set(re.findall(r"[a-z]{3,}", text))
            return 1.0 if named or not user.department_code else 0.75
        current = str(about.get("regulation_year")) == user.regulation_year
        return 1.15 if current or int(about.get("regulation_year") or 0) in asked else 0.85
    if document.doc_type != "campus":
        return 1.0
    if title.startswith("School of Agriculture") and not _about_agriculture(user, question):
        return 0.7
    if "regulation" in title.lower() and user.regulation_year and (years := _YEAR.findall(title)):
        return 1.0 if user.regulation_year in years or asked & {int(year) for year in years} else 0.6
    if (last := re.search(r"up\s?to (20\d\d) admissions", title, re.IGNORECASE)) and user.batch_year:
        return 1.0 if user.batch_year <= int(last[1]) else 0.9
    return 1.0
