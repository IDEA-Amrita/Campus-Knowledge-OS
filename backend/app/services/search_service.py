"""Hybrid search: passages close in meaning and passages with the same words, merged into one ranking."""

from dataclasses import dataclass
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import Text, cast, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer

from app.ai.embeddings import get_embeddings
from app.models import CampusChunk, CurriculumChunk, Document, NoticeChunk
from app.schemas.auth import CurrentUser
from app.services.rbac import reader_scope

Area = Literal["curriculum", "campus", "notices"]
CANDIDATES = 24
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


async def search(
    db: AsyncSession,
    user: CurrentUser,
    query: str,
    areas: list[Area],
    *,
    limit: int,
    min_similarity: float,
    document_ids: list[UUID] | None = None,
) -> list[Evidence]:
    """Empty when nothing the reader may open is close enough to the question."""
    vector = await get_embeddings().embed_query(query)
    # Keep looking through the index when the access rules reject the first matches.
    await db.execute(text("SET LOCAL hnsw.iterative_scan = 'relaxed_order'"))
    any_word = func.to_tsquery("english", func.replace(cast(func.plainto_tsquery("english", query), Text), "&", "|"))
    scores: dict[UUID, float] = {}
    found: dict[UUID, tuple[Any, Document, float]] = {}
    for area in areas:
        model = _MODELS[area]
        distance = model.embedding.cosine_distance(vector).label("distance")
        base = (
            select(model, Document, distance)
            .join(Document, Document.id == model.document_id)
            .where(reader_scope(user))
            .options(defer(model.embedding), defer(model.search))
        )
        if document_ids is not None:
            base = base.where(model.document_id.in_(document_ids))
        by_meaning = base.order_by(distance).limit(CANDIDATES)
        by_words = (
            base.where(model.search.op("@@")(any_word))
            .order_by(func.ts_rank_cd(model.search, any_word, 1).desc())
            .limit(CANDIDATES)
        )
        for ranking in (by_meaning, by_words):
            for rank, (chunk, document, away) in enumerate((await db.execute(ranking)).all()):
                scores[chunk.id] = scores.get(chunk.id, 0) + 1 / (60 + rank)
                found[chunk.id] = (chunk, document, 1 - away)
    if max((similarity for _, _, similarity in found.values()), default=0) < min_similarity:
        return []
    best = sorted(scores, key=lambda key: scores[key], reverse=True)[:limit]
    return [passage(*found[key]) for key in best]


def passage(chunk: Any, document: Document, similarity: float | None = None) -> Evidence:
    return Evidence(
        document_id=document.id,
        document_name=document.title or document.filename,
        page=chunk.page_number,
        section=chunk.section,
        content=chunk.content,
        source_url=document.source_url,
        similarity=round(similarity, 3) if similarity is not None else None,
    )
