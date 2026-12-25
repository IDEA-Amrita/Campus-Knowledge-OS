"""Hybrid lexical and vector retrieval with reciprocal-rank fusion.

Callers supply the access clauses. Both candidate queries apply them, so an
unauthorized row never enters ranking.
"""
import logging
import math
from typing import Any

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings

logger = logging.getLogger("campus_os.retrieval")
CANDIDATES = 40
RRF_K = 60
# Share of the query's meaningful words a passage must contain to match lexically.
MIN_TERM_COVERAGE = 0.5
# Questions this short must match completely: "capital of Japan" is not answered by "capital" alone.
SHORT_QUESTION_TERMS = 3
# Stems that shape a question without saying what it is about: "Which bus goes to ...".
FILLER_TERMS = {"go", "goe", "get", "give", "tell", "show", "find", "need", "want", "pleas", "know", "mani", "much", "time"}
# Words that official pages use for what students call something else.
SYNONYMS = {"start": ("commenc", "begin"), "begin": ("commenc", "start"), "reopen": ("commenc",), "leav": ("holiday",), "vacat": ("holiday",)}


async def query_vector(query: str, embed) -> tuple[list[float] | None, bool]:
    """Embed a query. A provider failure degrades search to lexical matching."""
    try:
        vectors = await embed([query], "query")
        return (vectors[0] if vectors else None), False
    except (httpx.HTTPError, ValueError) as exc:
        logger.warning("Query embedding failed (%s); using lexical search only", type(exc).__name__)
        return None, True


def vector_literal(vector: list[float]) -> str:
    return "[" + ",".join(str(float(value)) for value in vector) + "]"


async def hybrid_search(session: AsyncSession, *, columns: str, source: str, words: str, embedding: str,
                        key: str, where: list[str], params: dict[str, Any], query: str,
                        vector: list[float] | None, limit: int, strict_short: bool = False) -> list[dict]:
    """Rank rows of `source`. SQL fragments come from code, never from a request.

    `words` is a tsvector expression; a stored column keeps large collections fast.
    """
    base = {**params, "candidates": max(CANDIDATES, limit)}
    terms = await session.scalar(text("SELECT tsvector_to_array(to_tsvector('english', CAST(:query AS text)))"), {"query": query}) or []
    terms = [term for term in terms if term not in FILLER_TERMS] or terms
    lexical: list = []
    if terms:
        needed = len(terms) * MIN_TERM_COVERAGE
        if strict_short and len(terms) <= SHORT_QUESTION_TERMS:
            needed = len(terms)
        quoted = ["(" + " | ".join("'" + form.replace("\\", "\\\\").replace("'", "''") + "'" for form in (term, *SYNONYMS.get(term, ()))) + ")"
                  for term in terms]
        matched = " + ".join(f"({words} @@ CAST(:term_{index} AS tsquery))::int" for index in range(len(quoted)))
        lexical = (await session.execute(text(f"""
            SELECT * FROM (
              SELECT {columns}, {matched} AS matched_terms, ts_rank_cd({words}, CAST(:any_term AS tsquery)) AS rank
              FROM {source} WHERE {' AND '.join(where)} AND {words} @@ CAST(:any_term AS tsquery)
            ) matched WHERE matched_terms>=:needed
            ORDER BY matched_terms DESC, rank DESC, {key} LIMIT :candidates
        """), {**base, "needed": needed, "any_term": " | ".join(quoted),
               **{f"term_{index}": term for index, term in enumerate(quoted)}})).mappings().all()
    semantic: list = []
    if vector is not None and all(math.isfinite(value) for value in vector):
        # Keep scanning the index when access filters remove its first results.
        await session.execute(text("SELECT set_config('hnsw.iterative_scan','strict_order',true)"))
        semantic = (await session.execute(text(f"""
            SELECT {columns}, 1-({embedding} <=> CAST(:vector AS vector)) AS similarity
            FROM {source} WHERE {' AND '.join(where)} AND {embedding} IS NOT NULL
              AND {embedding}_model=:embedding_model
            ORDER BY {embedding} <=> CAST(:vector AS vector) LIMIT :candidates
        """), {**base, "vector": vector_literal(vector),
               "embedding_model": get_settings().active_embedding_model})).mappings().all()
    fused: dict[Any, dict] = {}
    for kind, rows in (("lexical", lexical), ("semantic", semantic)):
        for position, row in enumerate(rows, 1):
            item = fused.setdefault(row[key], {**{name: value for name, value in row.items()
                                                  if name not in {"matched_terms", "rank", "similarity"}},
                                               "score": 0.0, "matched_by": []})
            item["score"] += 1 / (RRF_K + position)
            item["matched_by"].append(kind)
    ranked = sorted(fused.values(), key=lambda item: -item["score"])
    # The same passage can exist in several documents; keep the best-ranked copy.
    unique, seen = [], set()
    for item in ranked:
        fingerprint = " ".join(str(item.get("content") or item.get("question_text")).split()).casefold()
        identity = (fingerprint, item.get("academic_year"))
        if identity not in seen:
            seen.add(identity)
            unique.append(item)
    return unique[:limit]
