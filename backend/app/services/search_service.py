"""Hybrid search: passages close in meaning and passages with the same words, merged into one ranking."""

import re
from dataclasses import dataclass
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import Text, cast, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer

from app.ai.embeddings import get_embeddings
from app.models import CampusChunk, CurriculumChunk, Document, NoticeChunk
from app.schemas.auth import CurrentUser
from app.services import currency
from app.services.rbac import reader_scope

Area = Literal["curriculum", "campus", "notices"]
CANDIDATES = 24
NAMED = 6  # Passages of documents whose title holds every word of the question.
PREFERRED = 1.15  # For the kind of document a question seems to be about. Only a guess, so the others count too.
# Every document is about this university, so its name in a question only pulls in pages that print it large.
_UNIVERSITY = re.compile(
    r"[,\s]*(?:\b(?:at|in|of|from|for|by)\s+)?(?:the\s+)?\bamrita\s+(?:vishwa\s+vidyapeetham|university)\b"
    r"(?:[,\s]+coimbatore\b(?:\s+campus\b)?)?",
    re.IGNORECASE,
)
# The foot of every page saved from the campus website.
_WEB_FOOTER = re.compile(r"\n\s*Follow us\s*\n\s*on social media\b.*", re.DOTALL)
_MODELS: dict[Area, Any] = {
    "curriculum": CurriculumChunk,
    "campus": CampusChunk,
    "notices": NoticeChunk,
}


@dataclass
class Evidence:
    """A piece of a document an answer may rely on."""

    document_id: UUID
    document_name: str
    page: int
    section: str | None
    content: str
    source_url: str | None
    similarity: float | None = None
    # The year a campus document is from, when it says so.
    year: int | None = None
    # The kind of document. Exact lookups leave it out.
    area: str | None = None
    # Read from a website a moment ago, so there is no stored page to show.
    live: bool = False


def plain_query(query: str) -> str:
    short = _UNIVERSITY.sub("", query).strip()
    return short if re.search(r"\w{3}", short) else query


def is_noise(content: str) -> bool:
    """Whether a passage is only the marks a scanner made of a stamp, a logo or handwriting."""
    body = content.partition("\n")[2]
    letters = len(re.findall(r"[^\W\d_]", body))
    marks = len(re.findall(r"[*{}\\&;'\"^~=<>!\[\]]", body))
    if marks > letters * 0.25:
        return True
    if len(re.findall(r"\d", body)) * 5 > letters:
        return False  # A table of numbers.
    words = re.findall(r"[^\W\d_]+", body)
    return len(body) < 120 and len(words) >= 6 and sum(map(len, words)) / len(words) < 2.6


_SAID_AROUND = re.compile(
    r"\b(?:get|getting|apply|applying|need|want|use|using|know|find|tell|show|give|issues?|problems?|not|work|working"
    r"|new|procedure|process|steps|details|information|about|please|pls|campus|college|amrita)\b",
    re.IGNORECASE,
)


def _title_words(query: str) -> str:
    """ "How to get bonafide certificate" without the words that no title has."""
    return _SAID_AROUND.sub(" ", query)


async def search(
    db: AsyncSession,
    user: CurrentUser,
    query: str,
    areas: list[Area],
    *,
    limit: int,
    min_similarity: float,
    document_ids: list[UUID] | None = None,
    prefer: Area | None = None,
    asked: str | None = None,
) -> list[Evidence]:
    """Empty when nothing the reader may open is close enough to the question.

    "asked" is the reader's own wording. A year in it asks for an older edition on purpose.
    """
    query = plain_query(query)
    vector = await get_embeddings().embed_query(query)
    # Keep looking through the index when the access rules reject the first matches.
    await db.execute(text("SET LOCAL hnsw.iterative_scan = 'relaxed_order'"))
    any_word = func.to_tsquery("english", func.replace(cast(func.plainto_tsquery("english", query), Text), "&", "|"))
    scores: dict[UUID, float] = {}
    found: dict[UUID, tuple[Any, Document, float]] = {}
    wording = f"{query} {asked or ''}"
    outdated = await currency.replaced(db, user, wording) if "campus" in areas else set()
    for area in areas:
        model = _MODELS[area]
        distance = model.embedding.cosine_distance(vector).label("distance")
        base = (
            select(model, Document, distance)
            .join(Document, Document.id == model.document_id)
            .where(reader_scope(user))
            .options(defer(model.embedding), defer(model.search))
        )
        if outdated and area == "campus":
            base = base.where(model.document_id.not_in(outdated))
        if document_ids is not None:
            base = base.where(model.document_id.in_(document_ids))
        by_meaning = base.order_by(distance).limit(CANDIDATES)
        by_words = (
            base.where(model.search.op("@@")(any_word))
            .order_by(func.ts_rank_cd(model.search, any_word, 1).desc())
            .limit(CANDIDATES)
        )
        # "Dress code" is the name of a circular. Course tables only repeat the word "Code" more often.
        titled = func.to_tsvector("english", func.coalesce(Document.title, ""))
        by_title = base.where(titled.op("@@")(func.plainto_tsquery("english", _title_words(query))))
        by_title = by_title.order_by(distance).limit(NAMED)
        rankings = (by_meaning, by_words) if area == "curriculum" else (by_meaning, by_words, by_title)
        for ranking in rankings:
            rows = [
                row for row in (await db.execute(ranking)).all() if area == "curriculum" or not is_noise(row[0].content)
            ]
            for rank, (chunk, document, away) in enumerate(rows):
                fits = currency.weight(document, user, wording) * (PREFERRED if area == prefer else 1)
                scores[chunk.id] = scores.get(chunk.id, 0) + fits / (60 + rank)
                found[chunk.id] = (chunk, document, 1 - away)
    if max((similarity for _, _, similarity in found.values()), default=0) < min_similarity:
        return []
    best = sorted(scores, key=lambda key: scores[key], reverse=True)[:limit]
    passages = [passage(*found[key]) for key in best]
    if "campus" in areas:
        await _add_table_notes(db, passages)
    return passages


def _above_table(content: str) -> str:
    """The words between the title and the first table row. Rows are written as "Route: Hopes | Start: ..."."""
    lines = content.splitlines()[1:]
    row = next((index for index, line in enumerate(lines) if " | " in line), None)
    return "\n".join(lines[:row])[:400] if row else ""


async def _add_table_notes(db: AsyncSession, passages: list[Evidence]) -> None:
    """A long table is cut into several passages, but what is printed above it, such as "all buses start at 7.15",
    holds for every row. The reader was already allowed to open these documents."""
    cut = [item for item in passages if " | " in "".join(item.content.splitlines()[1:2])]
    if not cut:
        return
    rows = await db.execute(
        select(CampusChunk.document_id, CampusChunk.page_number, CampusChunk.content).where(
            CampusChunk.document_id.in_({item.document_id for item in cut})
        )
    )
    notes = {(document_id, page): above for document_id, page, content in rows if (above := _above_table(content))}
    for item in cut:
        if note := notes.get((item.document_id, item.page)):
            title, _, body = item.content.partition("\n")
            item.content = f"{title}\n{note}\n{body}"


def passage(chunk: Any, document: Document, similarity: float | None = None) -> Evidence:
    return Evidence(
        document_id=document.id,
        document_name=document.title or document.filename,
        page=chunk.page_number,
        section=chunk.section,
        content=_WEB_FOOTER.sub("", chunk.content),
        source_url=document.source_url,
        similarity=round(similarity, 3) if similarity is not None else None,
        area=document.doc_type,
        year=currency.year_of(document.title or document.filename, document.source_url)
        if document.doc_type == "campus"
        else None,
    )
