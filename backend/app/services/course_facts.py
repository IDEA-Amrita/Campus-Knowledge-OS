"""Answer exact course questions from structured rows, without a language model."""
import re
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.access import course_scope
from app.services.student_language import mentions

_CODE = re.compile(r"\b\d{2}[A-Za-z]{2,4}\d{3}[A-Za-z]?\b")
_INTENTS = {
    "credits": r"\bcredits?\b",
    "hours": r"\bl[- ]?t[- ]?p\b|\b(lecture|tutorial|practical|lab)\s+hours?\b|\bcontact hours?\b",
    "prerequisites": r"\bpre[- ]?requisites?\b",
    "semester": r"\b(which|what)\s+semester\b",
    "type": r"\b(core|elective|course type)\b",
    "units": r"\b(syllabus|units?|topics?)\b",
}
_LIST = re.compile(r"\b(courses?|subjects?)\b.*\bsem(?:ester)?\s*[-:]?\s*(\d{1,2})\b"
                   r"|\bsem(?:ester)?\s*[-:]?\s*(\d{1,2})\b.*\b(courses?|subjects?)\b", re.I)
_ELECTIVES = re.compile(r"\b(?:list|show|which|what|available)\b.*\belectives\b|\belectives\b.*\b(?:available|offered|list)\b", re.I)
MAX_LISTED = 25
MAX_PROGRAMMES = 3
MAX_SUGGESTIONS = 8
_FACTS = ("course_name", "credits", "lecture_hours", "tutorial_hours", "practical_hours", "semester", "course_type")
_TYPES = {"core": "a core course", "PE": "a professional elective", "NPE": "an open elective",
          "audit": "an audit course", "mandatory": "a mandatory course"}
_SELECT = """
    SELECT c.*,d.filename AS document_name,d.metadata->'source'->>'url' AS source_url,
      COALESCE((SELECT jsonb_agg(p.prerequisite_code ORDER BY p.prerequisite_code)
                FROM course_prerequisites p WHERE p.course_id=c.id),'[]'::jsonb) AS prerequisites,
      COALESCE((SELECT jsonb_agg(jsonb_build_object('unit_number',u.unit_number,'title',u.title,'content',u.content,
                'source_page',u.source_page) ORDER BY u.unit_number) FROM course_units u WHERE u.course_id=c.id),'[]'::jsonb) AS units
    FROM curriculum_courses c JOIN documents d ON d.id=c.document_id"""


def _credits(value: int | None) -> str:
    return "no credit value recorded" if value is None else f"{value} credit{'' if value == 1 else 's'}"


def _sentence(course: dict, intents: set[str]) -> str:
    name = f"{course['course_code']} {course['course_name']}"
    facts = []
    if "credits" in intents:
        facts.append(f"carries {_credits(course['credits'])}"
                     if course["credits"] is not None else "has no credit value recorded")
    if "hours" in intents:
        hours = [course["lecture_hours"], course["tutorial_hours"], course["practical_hours"]]
        facts.append("has an L-T-P of " + "-".join(str(value) for value in hours) if None not in hours
                     else "has no complete L-T-P recorded")
    if "prerequisites" in intents:
        listed = course["prerequisites_raw"] or ", ".join(course["prerequisites"])
        facts.append(f"lists these prerequisites: {listed}" if listed else "has no prerequisite listed in this source")
    if "semester" in intents:
        facts.append(f"is offered in semester {course['semester']}" if course["semester"]
                     else "is not tied to one semester in this source")
    if "type" in intents:
        facts.append(f"is {_TYPES[course['course_type']]}" if course["course_type"] else "has no course type recorded")
    scope = f"({course['department_code']}, {course['regulation_year']} regulation)"
    return f"{name} {scope} " + "; it ".join(facts) + "."


def _citations(course: dict, sentence: str, facts: set[str]) -> list[dict]:
    """Cite the course row, the page that states the prerequisites, or both."""
    page = course["prerequisites_page"]
    if "prerequisites" not in facts or not page or page == course["source_page"]:
        return [_citation(course, sentence)]
    cited = [_citation(course, f"Prerequisites: {course['prerequisites_raw']}", page)]
    return cited if facts == {"prerequisites"} else [_citation(course, sentence), *cited]


def _citation(course: dict, excerpt: str, page: int | None = None) -> dict:
    return {"document_id": str(course["document_id"]), "document_name": course["document_name"],
            "page": page or course["source_page"], "section": "Course record", "excerpt": excerpt[:1200], "source_url": course["source_url"]}


async def answer_course_question(session: AsyncSession, user: dict, query: str,
                                 filters: dict[str, Any] | None = None) -> dict | None:
    """Return an answer payload, or None when this is not an exact course question."""
    where, params = course_scope(user)
    for key in ("department_code", "regulation_year"):
        if (filters or {}).get(key):
            where.append(f"c.{key}=:{key}")
            params[key] = str(filters[key])
    intents = {name for name, pattern in _INTENTS.items() if re.search(pattern, query, re.I)}
    codes = [code.upper() for code in _CODE.findall(query)]
    listing = _LIST.search(query)
    electives = _ELECTIVES.search(query)
    if (listing or electives) and not codes:
        if listing:
            semester = int(listing[2] or listing[3])
            heading = f"Semester {semester} lists"
            selected, chosen_values, order = "c.semester=:semester", {"semester": semester}, "c.course_code"
            if electives:
                selected += " AND c.course_type IN ('PE','NPE')"
        else:
            kinds = ["PE"] if re.search(r"\bprofessional\b", query, re.I) else ["NPE"] if re.search(r"\b(?:open|free)\b", query, re.I) else ["PE", "NPE"]
            heading = "The elective sections list"
            selected, chosen_values = "c.course_type = ANY(CAST(:kinds AS text[]))", {"kinds": kinds}
            # Named baskets such as "Electives in Data Science" come before the general lists.
            order = "(c.elective_group_id ILIKE 'electives in %') IS NOT TRUE,c.elective_group_id,c.course_code"
        rows = [dict(row) for row in (await session.execute(
            text(_SELECT + " WHERE " + " AND ".join(where) + f" AND {selected} ORDER BY {order}"),
            {**params, **chosen_values})).mappings().all()]
        rows = _own_programme(rows, user, query)
        if not rows:
            return None
        if len({(row["department_code"], row["regulation_year"]) for row in rows}) > 1:
            return _which_programme(rows, query)
        shown = rows[:MAX_LISTED]
        lines = [f"{row['course_code']} {row['course_name']} ({_credits(row['credits'])})" for row in shown]
        more = f"; and {len(rows) - len(shown)} more, listed under Curriculum" if len(rows) > len(shown) else ""
        pages = {(row["document_id"], row["source_page"]): row for row in shown}
        return _answer(f"{heading} {len(rows)} {'course' if len(rows) == 1 else 'courses'}: " + "; ".join(lines) + more + ".",
                       [_citation(row, "; ".join(lines)) for row in pages.values()], rows)
    if codes:
        where.append("c.course_code = ANY(CAST(:codes AS text[]))")
        params["codes"] = codes
    elif intents:
        where.append("length(c.course_name)>=5 AND position(lower(c.course_name) IN lower(CAST(:question AS text)))>0")
        params["question"] = query
    else:
        return None
    rows = [dict(row) for row in (await session.execute(
        text(_SELECT + " WHERE " + " AND ".join(where) + " ORDER BY length(c.course_name) DESC,c.regulation_year DESC,c.verified DESC"),
        params)).mappings().all()]
    if not codes:
        # "Advanced Data Structures" also contains "Data Structures"; keep the longest name.
        rows = [row for row in rows if len(row["course_name"]) == len(rows[0]["course_name"])]
    if not rows:
        return None
    rows = _own_programme(rows, user, query)
    if not codes and len({(row["department_code"], row["regulation_year"]) for row in rows}) > MAX_PROGRAMMES:
        return _which_programme(rows, query)
    chosen: dict[tuple, dict] = {}
    for row in rows:
        identity = (row["course_code"], row["regulation_year"], row["department_code"])
        other = chosen.setdefault(identity, row)
        if other is not row and other["verified"] == row["verified"] and any(other[key] != row[key] for key in _FACTS):
            result = _abstain(f"Two sources disagree about {row['course_code']}. Check both documents.")
            result["citations"] = [_citation(item, _sentence(item, {"credits", "hours", "semester"})) for item in (other, row)]
            return result
    courses = list(chosen.values())[:6]
    if "units" in intents and any(course["units"] for course in courses):
        parts, citations = [], []
        for course in courses:
            for unit in course["units"]:
                label = f"Unit {unit['unit_number']}" + (f": {unit['title']}" if unit["title"] else "")
                parts.append(f"{label}. {unit['content']}".strip())
                citations.append(_citation(course, f"{label}. {unit['content']}", unit["source_page"]))
        return _answer(f"{courses[0]['course_code']} {courses[0]['course_name']} syllabus:\n" + "\n".join(parts), citations, courses)
    if not intents and len(re.findall(r"\w+", query)) > 6:
        return None
    facts = (intents - {"units"}) or ({"credits", "hours", "semester", "prerequisites"} if not intents else set())
    if not facts:
        return None
    sentences = [_sentence(course, facts) for course in courses]
    return _answer(" ".join(sentences), 
                   [item for course, sentence in zip(courses, sentences) for item in _citations(course, sentence, facts)], courses)


def _own_programme(rows: list[dict], user: dict, query: str) -> list[dict]:
    """Narrow to the programme named in the question, otherwise to the reader's own when it matches."""
    named = {"department_code": lambda row: mentions(row["department_code"], query),
             "regulation_year": lambda row: re.search(rf"\b{re.escape(row['regulation_year'])}\b", query)}
    for key, is_named in named.items():
        mentioned = [row for row in rows if row[key] and is_named(row)]
        own = [row for row in rows if user.get(key) and row[key] == user[key]]
        rows = mentioned or own or rows
    return rows


def _answer(answer: str, citations: list[dict], courses: list[dict]) -> dict:
    verified = all(course["verified"] for course in courses)
    return {"answer": answer, "abstained": False, "abstention_reason": None, "citations": citations,
            "confidence": "high" if verified else "medium", "mode": "structured",
            "warnings": [] if verified else
            ["These values were read automatically and are awaiting review. Check the source page."]}


def _which_programme(rows: list[dict], query: str) -> dict:
    """Ask back with the programmes that match, undergraduate ones and the newest first."""
    found = sorted({(row["department_code"] or "", row["regulation_year"] or "") for row in rows},
                   key=lambda item: ("-" in item[0], item[0] != "CSE", -int(item[1] or 0), item[0]))
    result = _abstain("The answer depends on the programme. Choose one, or add it to your question, for example “CSE 2023”.")
    result["suggestions"] = [f"{query.rstrip(' ?')} ({department} {year})" for department, year in found[:MAX_SUGGESTIONS]]
    return result


def _abstain(reason: str) -> dict:
    return {"answer": None, "abstained": True, "abstention_reason": reason, "citations": [], "confidence": None,
            "mode": "structured", "warnings": []}
