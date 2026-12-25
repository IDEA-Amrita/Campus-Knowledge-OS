"""Answer class timetable questions from the stored weekly entries, without a language model."""
from datetime import datetime, time, timedelta
import re
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.access import timetable_scope
from app.services.student_language import PROGRAMME_NAMES, WORD_LIKE_CODES, initials, possible_initials, semester_of, year_of

DAYS = ("Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday")
_ABOUT = re.compile(r"\b(time ?-?tables?|class(?:es)?|periods?|lectures?|schedule|labs?|free(?! elect\w*))\b", re.I)
_TIMETABLE = re.compile(r"\btime ?-?tables?\b", re.I)
# Other sources answer these, even when they mention a class or a schedule.
_OTHER = re.compile(r"\b(exams?|mid ?-?(?:term|sem)s?|end ?-?sem(?:ester)? (?:exam|schedule|date)|holidays?|calendar|bus(?:es)?|hostels?|credits?|syllabus|"
                    r"pre-?req\w*|re-?do|attendance|regist\w+|fees?|who|teach\w*|facult\w+|professors?|commenc\w*|begins?|electives? list|"
                    r"(?:lecture|tutorial|practical|contact|lab) hours|class ?rooms? (?:book|rules)\w*|l-?t-?p)\b", re.I)
_DAY = re.compile(r"\b(sun|mon|tues?|wed(?:nes)?|thu(?:rs?)?|fri|sat(?:ur)?)(?:day)?s?\b", re.I)
_CLOCK = re.compile(r"\b(?:at|around|by)\s+(\d{1,2})(?:[:.](\d{2}))?\s*(am|pm)?\b|\b(\d{1,2})[:.](\d{2})\s*(am|pm)?\b|\b(\d{1,2})\s*(am|pm)\b", re.I)
_LEVELS = (("IMSc", r"\b(?:i\.?\s?m\.?\s?sc|integrated m\.?\s?sc|int\.? m\.?\s?sc)\b"), ("BTech", r"\bb\.?\s?tech\b"), ("MTech", r"\bm\.?\s?tech\b"),
           ("BSC", r"\bb\.?\s?sc\b"), ("MSC", r"\bm\.?\s?sc\b"), ("MA", r"\bm\.a\b|\bMA\b"))
_LEADING_CODE = re.compile(r"^\d{2} ?[A-Z]{2,3} ?\d{3}[A-Z]?\s*[-–—:]*\s*")
MAX_SUGGESTIONS = 8


def _named(code: str, query: str) -> tuple[bool, str | None]:
    """Whether a department is named, and a section written right after it: "CSE B", "cse-b", "cseb"."""
    flags = 0 if code in WORD_LIKE_CODES else re.I
    match = re.search(rf"\b{re.escape(code)}(?:\s*-?\s*(?:sec(?:tion)?\.?\s*)?([A-Ha-h]))?\b", query, flags)
    if match is None and code in PROGRAMME_NAMES:
        match = re.search(rf"\b(?:{PROGRAMME_NAMES[code]})(?:\s+engineering)?(?:\s*-?\s*([A-Ha-h]))?\b", query, re.I)
    return (match is not None, match[1].upper() if match and match[1] else None)


def _at(query: str) -> time | None:
    if (match := _CLOCK.search(query)) is None:
        return None
    hour = int(match[1] or match[4] or match[7])
    minute = int(match[2] or match[5] or 0)
    half = (match[3] or match[6] or match[8] or "").lower()
    if hour < 12 and (half == "pm" or (not half and hour < 8)):
        hour += 12
    return time(hour, minute) if hour < 24 and minute < 60 else None


def _course(title: str) -> str:
    """The course name without "(Lab)" or the note printed after it."""
    return re.sub(r" \(Lab\)$", "", title.split(" – ")[0])


def _merged(entries: list[dict]) -> list[dict]:
    """Join back-to-back hours of the same class."""
    result: list[dict] = []
    for entry in entries:
        last = result[-1] if result else None
        if last and all(last[key] == entry[key] for key in ("weekday", "title", "course_code", "room")) and last["ends_at"] == entry["starts_at"]:
            last["ends_at"] = entry["ends_at"]
        else:
            result.append(dict(entry))
    return result


def _ask_back(reason: str, suggestions: list[str]) -> dict:
    return {"answer": None, "abstained": True, "abstention_reason": reason, "citations": [], "confidence": None,
            "mode": "timetable", "warnings": [], "suggestions": suggestions[:MAX_SUGGESTIONS]}


async def answer_timetable_question(session: AsyncSession, user: dict, query: str, now: datetime | None = None) -> dict | None:
    """Return an answer payload, or None when this is not a class timetable question."""
    if not _ABOUT.search(query) or _OTHER.search(query):
        return None
    scope, params = timetable_scope(user)
    classes = [(row[0], *row[1].rsplit(" ", 2), row[2]) for row in (await session.execute(text(
        f"SELECT DISTINCT t.department_code,t.cohort,t.semester FROM timetable_entries t WHERE {scope} "
        "AND t.cohort ~ '^\\S+ \\S+ \\S+$' AND t.semester IS NOT NULL ORDER BY 2,3"), params)).all()]
    now = now or datetime.now(ZoneInfo("Asia/Kolkata"))
    found = {programme: _named(programme, query) for _, _, programme, _, _ in classes}
    for department, _, programme, _, _ in classes:
        if not found[programme][0] and department:
            found[programme] = _named(department, query)
    named = [programme for programme, (is_named, _) in found.items() if is_named]
    if not named and user.get("department_code"):
        named = list({programme for department, _, programme, _, _ in classes if department == user["department_code"]})
    day_match = _DAY.search(query)
    relative = re.search(r"\b(today|tomorrow|now|currently)\b", query, re.I)
    if not named:
        if not _TIMETABLE.search(query) or len(re.findall(r"\w+", query)) > 12:
            return None
        return _ask_back("Which class? Name the programme, section and semester, for example “CSE B semester 4 Monday”.", [])
    if not (day_match or relative or _TIMETABLE.search(query) or found.get(named[0], (0, None))[1] or semester_of(query)):
        return None

    options = [item for item in classes if item[2] in named]
    level = next((name for name, pattern in _LEVELS if re.search(pattern, query, re.I)), None)
    levels = {item[1] for item in options}
    level = level or next((name for name in ("BTech", "IMSc", "BSC", "MSC", "MTech", "MA") if name in levels), None)
    section = next((found[programme][1] for programme in named if found[programme][1]), None)
    if section is None and (match := re.search(r"\bsec(?:tion)?\.?\s*-?\s*([a-h])\b|\b([a-h])[ -]?sec(?:tion)?\b", query, re.I)):
        section = (match[1] or match[2]).upper()
    semester, year = semester_of(query), year_of(query)
    options = [item for item in options if item[1] == level]
    programmes = f"{level} {' or '.join(sorted({item[2] for item in options}) or named)}"
    chosen = [item for item in options if (section is None or item[3] == section) and (semester is None or item[4] == semester)
              and (semester is not None or year is None or item[4] in (2 * year - 1, 2 * year))]
    label = lambda item: f"{item[1]} {item[2]} {item[3]}, semester {item[4]}"
    when = f" {DAYS[_weekday(day_match, relative, now)]}" if day_match or relative else ""
    if not chosen:
        wanted = programmes + (f" {section}" if section else "") + (f", semester {semester}" if semester else f", year {year}" if year else "")
        near = [item for item in options if section is None or item[3] == section] or options
        return _ask_back(f"No timetable is published for {wanted}. These are available:", [f"{label(item)} timetable{when}" for item in near])
    if len(chosen) > 1:
        missing = " and ".join(name for name, index in (("programme", 2), ("section", 3), ("semester", 4)) if len({item[index] for item in chosen}) > 1)
        return _ask_back(f"Which {missing}?", [f"{label(item)} timetable{when}" for item in chosen])

    _, level, programme, section, semester = chosen[0]
    rows = [dict(row) for row in (await session.execute(text(f"""
        SELECT t.weekday,t.starts_at,t.ends_at,t.title,t.course_code,t.room,t.document_id,
          COALESCE(d.metadata->>'title',d.filename) AS document_name,d.metadata->'source'->>'url' AS source_url,
          (SELECT c.course_name FROM curriculum_courses c JOIN documents cd ON cd.id=c.document_id
           WHERE c.course_code=t.course_code AND cd.permitted_roles ? 'public' AND cd.status IN ('indexed','text_extracted')
           ORDER BY c.verified DESC,c.regulation_year DESC LIMIT 1) AS course_name
        FROM timetable_entries t LEFT JOIN documents d ON d.id=t.document_id
        WHERE {scope} AND t.cohort=:cohort AND t.semester=:semester ORDER BY t.weekday,t.starts_at
    """), {**params, "cohort": f"{level} {programme} {section}", "semester": semester})).mappings().all()]
    source = rows[0]
    for row in rows:
        if row["course_code"]:
            row["title"] = _LEADING_CODE.sub("", row["title"]) or row["course_name"] or row["course_code"]
    entries = _merged(rows)
    name, notes = label(chosen[0]), []
    days = [_weekday(day_match, relative, now)] if day_match or relative else sorted({row["weekday"] for row in entries})
    if relative:
        notes.append("This is the regular weekly timetable. Check the academic calendar for holidays and changed days.")
    # A course named by code, title or initials narrows the list.
    codes = {code.upper().replace(" ", "") for code in re.findall(r"\b\d{2} ?[a-z]{3} ?\d{3}\b", query, re.I)}
    short = set(possible_initials(query)) - {programme.lower()}
    plain = query.casefold()
    course = [row for row in entries if row["course_code"] in codes or short & initials(_course(row["title"]))
              or (len(_course(row["title"])) > 5 and _course(row["title"]).casefold() in plain)]
    if codes and not course:
        return _ask_back(f"{', '.join(sorted(codes))} is not in the {name} timetable.", [f"{name} timetable"])
    subject = ""
    if course:
        entries = course
        subject = _course(course[0]["title"])
        if re.search(r"\blabs?\b", query, re.I):
            entries = [row for row in course if re.search(r"\blab", row["title"], re.I)] or course
    entries = [row for row in entries if row["weekday"] in days]
    moment = now.time() if relative and relative[1].lower() in ("now", "currently") else _at(query)
    at = ""
    if moment:
        at = f" at {moment:%H:%M}"
        entries = [row for row in entries if row["starts_at"] <= moment < row["ends_at"]]
    elif match := re.search(r"\b(first|last)\s+(?:class|period|lecture|hour)\b", query, re.I):
        by_day = {}
        for row in entries:
            by_day.setdefault(row["weekday"], []).append(row)
        entries = [items[0 if match[1].lower() == "first" else -1] for items in by_day.values()]
        subject = f"{match[1].lower()} class"
    citation = {"document_id": str(source["document_id"]), "document_name": source["document_name"], "page": 1,
                "section": "Class timetable", "source_url": source["source_url"]}
    on = f" on {DAYS[days[0]]}" if day_match or relative else ""
    if not entries:
        answer = f"No {subject + ' ' if subject else ''}class is listed for {name}{on}{at}."
    else:
        answer = f"{name}{': ' + subject if subject else ''}{on}{at}"
    listed = [{"day": DAYS[row["weekday"]], "starts_at": f"{row['starts_at']:%H:%M}", "ends_at": f"{row['ends_at']:%H:%M}",
               "title": row["title"], "course_code": row["course_code"], "room": row["room"]} for row in entries]
    lines = [f"{'' if on else row['day'] + ' '}{row['starts_at']} to {row['ends_at']}: {row['title']}"
             + (f" ({row['course_code']})" if row["course_code"] and row["course_code"] not in row["title"] else "")
             + (f", {row['room']}" if row["room"] else "") for row in listed]
    return {"answer": "\n".join([answer + (":" if lines else ""), *lines]), "headline": answer, "schedule": listed, "abstained": False,
            "abstention_reason": None, "citations": [{**citation, "excerpt": "; ".join(lines)[:1200] or answer}] if source["document_id"] else [],
            "confidence": "high", "mode": "timetable", "warnings": notes, "suggestions": []}


def _weekday(match: re.Match | None, relative: re.Match | None, now: datetime) -> int:
    if match:
        return next(index for index, name in enumerate(DAYS) if name.lower().startswith(match[1].lower()[:3]))
    moment = now + timedelta(days=relative[1].lower() == "tomorrow")
    return moment.isoweekday() % 7
