"""Reads what a notice says about itself with fixed rules. Everything found here waits for an administrator."""

import re
from datetime import date, time
from typing import Any

from app.processing.common.text_dates import find_dates
from app.processing.notices.candidates import identity, notice_candidates

_REFERENCE = re.compile(r"\bAMRI\s?T\s?A\s?/\s?[A-Z]{2,5}\s?/[A-Z0-9/ .-]{4,40}\d", re.IGNORECASE)
# A date next to a word that makes it a deadline, not just any date in a sentence.
_DUE = re.compile(
    r"\b(?:last date|deadline|due|on or before|(?:no|not) later than|before|until|till|available from"
    r"|by (?:\w+day,? )?\d)\b",
    re.IGNORECASE,
)
_SUBJECT = re.compile(r"^\s*(?:sub(?:ject)?)\s*[:.-]\s*(.+)$", re.IGNORECASE)
_NAMED = re.compile(r"^\s*(?:circular|notification|notice|office order)\s*[\u2013\u2014:-]+\s*(.{8,})$", re.IGNORECASE)
_KIND_ONLY = re.compile(r"^\W*(?:circular|notification|notice|office order)\W*$", re.IGNORECASE)
_LETTERHEAD = re.compile(
    r"campus,|^\W*(?:\w+ )?campus\W*$|vidyapeetham|\bph:|fax|e-?mail|tamil nadu|pin\s?code", re.IGNORECASE
)
_SIGNED = re.compile(
    r"^\W*((?:deputy |assistant |vice |associate )?(?:dean|registrar|principal|director|controller of examinations"
    r"|chairperson|chief warden|librarian|head of the department)\b[^:;|]{0,60})$",
    re.IGNORECASE,
)
_OFFICE = re.compile(r"\b(academic coordinat(?:ion|or) office|office of the [a-z ]{4,50})\b", re.IGNORECASE)
_DEADLINE_HEADING = re.compile(r"\b(?:last date|end date|due date|deadline|closing|closes)\b", re.IGNORECASE)
_NUMBERING = re.compile(r"^(?:s\.?\s?no|sl\.?\s?no|no|#)\.?$", re.IGNORECASE)
_TIME = re.compile(r"\b(\d{1,2})(?:[:.]\s?(\d{2}))?\s*([ap])\.?\s?m\b", re.IGNORECASE)
_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_DAY_MONTH = re.compile(
    rf"\b(\d{{1,2}})\s*(?:st|nd|rd|th|[*\"'\u201d])?\s+({'|'.join(_MONTHS)})[a-z]*\b", re.IGNORECASE
)

_ROMAN = {"i": 1, "ii": 2, "iii": 3, "iv": 4, "v": 5, "vi": 6, "vii": 7, "viii": 8, "ix": 9, "x": 10}
_DEGREES = (
    ("IMSC", r"\bint(?:egrated)?\.?\s*m\.?\s?sc\b"),
    ("BTECH", r"\bb\.?\s?tech\b"),
    ("MTECH", r"\bm\.?\s?tech\b"),
    ("MSC", r"(?<!int )(?<!int\. )(?<!int\.)(?<!integrated )\bm\.?\s?sc\b"),
    ("BSC", r"\bb\.?\s?sc\b"),
    ("BSW", r"\bbsw\b"),
    ("MSW", r"\bmsw\b"),
    ("BA", r"\bb\.?a\b"),
    ("MA", r"\bm\.?a\b"),
    ("PHD", r"\bph\.?\s?d\b"),
    ("PGD", r"\b(?:pg ?dcp|pg diploma)\b"),
)
_SEMESTER = re.compile(
    r"\bsem(?:ester)?\s*-?\s*(10|[1-9])\b|\b(viii|vii|vi|iv|ix|iii|ii|v|x|i)\s*(?:th|nd|rd|st)?\s+sem", re.IGNORECASE
)
_ACADEMIC_YEAR = re.compile(r"\b(20\d{2})\s*[\u2013\u2014-]+\s*(?:20)?(\d{2})\b")
_BATCH = re.compile(
    r"\b(20[12]\d)\s*(?:admissions?|batch(?:es)?)\b|\bbatch(?:es)?\s*(?:of\s*)?(20[12]\d)\b", re.IGNORECASE
)
_VENUE = re.compile(r"\bvenue\s*[:\u2013-]\s*([^\n|)]{3,120})", re.IGNORECASE)


MIN_WORDS = 8
# "... on or before 4 January 2027, 5.00 PM." The deadline is kept in its own field.
_DATED_END = re.compile(
    r"\s*\b(?:on or before|(?:no|not) later than|before|by)\s+(?:\d{1,2}(?:st|nd|rd|th)?\s+[A-Za-z]{3,9},?\s+20\d\d"
    r"|\d{1,2}[./-]\d{1,2}[./-]20\d\d)(?:,?\s*(?:at |by |before )?\d{1,2}(?:[.:]\d\d)?\s*[ap]\.?\s?m\.?)?\s*\.?\s*$",
    re.IGNORECASE,
)


def title_from_filename(filename: str) -> str:
    return " ".join(re.sub(r"[-_]+", " ", filename.rsplit(".", 1)[0]).split()) or filename


def _tidy(line: str) -> str:
    # Scans join words and read a raised "th" as a quotation mark.
    line = re.sub(r"\b(\d{1,2})[*\"\u201d\u00b0]\s+(?=[A-Z][a-z]{2})", r"\1 ", line)
    return " ".join(line.split()).strip(" ;|")


def read_title(pages: list[str]) -> str | None:
    lines = [_tidy(line) for line in "\n".join(pages[:1]).splitlines()]
    lines = [line for line in lines if len(line) > 1]
    for number, line in enumerate(lines):
        if match := _SUBJECT.match(line) or _NAMED.match(line):
            title = match[1]
            # A long subject continues on the next line until a sentence starts.
            for following in lines[number + 1 : number + 3]:
                if (
                    len(line) < 60
                    or len(following) > 60
                    or re.match(r"(?:the|this|as|it|all|online|registration|students)\b", following, re.IGNORECASE)
                ):
                    break
                title, line = f"{title} {following}", following
            title = re.sub(r"\s*[\u2013\u2014-]*\s*reg\.?\s*$", "", title, flags=re.IGNORECASE)
            title = re.sub(r"\s*[\u2013\u2014-]\s*Coimbatore Campus\s*$", "", title)
            title = re.sub(r"\s*([\u2013\u2014])\s*(?=[A-Z(])", r" \1 ", title)
            return re.sub(r"(20\d\d)\s*[\u2013\u2014-]+\s*(20\d\d)", r"\1-\2", title).strip(" -\u2013\u2014")[:300]
    if len(re.findall(r"[A-Za-z]{4,}", " ".join(lines))) < MIN_WORDS:
        return None  # A poster whose lettering can't be read. Its file name says more.
    for line in lines[:12]:
        readable = sum(character.isalpha() for character in line)
        if (
            readable >= 8
            and not _LETTERHEAD.search(line)
            and not _KIND_ONLY.match(line)
            and not find_dates(line)
            and not _REFERENCE.search(line)
        ):
            return line.strip(" -\u2013\u2014")[:300]
    return None


def read_authority(pages: list[str]) -> str | None:
    lines = [_tidy(line) for line in "\n".join(pages).splitlines()]
    lines = [line for line in lines if line and not _LETTERHEAD.search(line)]
    for number, line in enumerate(lines):
        # A signature stands on a line of its own, near the sender's name or at the top.
        if (match := _SIGNED.match(line)) and not re.match(r"\s*to\b|.*[/&]|.* [-\u2013\u2014]", line, re.IGNORECASE):
            if number and re.match(r"\s*(?:to|copy to|for information)\b", lines[number - 1], re.IGNORECASE):
                continue
            return re.sub(r"\.\s", " ", match[1]).strip(" .,")[:255]
    found = _OFFICE.search("\n".join(lines))
    return found[1][:255] if found else None


def read_audience(title: str, text: str) -> dict[str, list[Any]]:
    """Whom the notice names. Empty lists mean everyone. Only the title and table rows are trusted for this."""
    rows = [line for line in text.splitlines() if " | " in line]
    batches: set[int] = set()
    degrees: set[str] = set()
    semester, year = _SEMESTER.search(title), _ACADEMIC_YEAR.search(title)
    if semester and year:
        number = int(semester[1]) if semester[1] else _ROMAN[semester[2].lower()]
        batches.add(int(year[1]) - (number - 1) // 2)
    unlimited = re.search(r"\ball (?:students|batches|programmes)\b|\bstaff\b", f"{title}\n{text}", re.IGNORECASE)
    if not batches and not unlimited and rows:
        for row in rows:
            degrees |= {code for code, _, _ in groups_named(row) if code}
            batches |= {batch for _, batch, _ in groups_named(row) if batch}
    roles = ["student", "faculty"]
    return {"roles": roles, "departments": [], "batch_years": sorted(batches), "degrees": sorted(degrees)}


def groups_named(text: str) -> list[tuple[str | None, int | None, bool]]:
    """(degree, batch, every batch) for the groups of students a line names, such as "M.Tech 2025, MSW 2025"."""
    found: list[tuple[str | None, int | None, bool]] = []
    cells = [cell for cell in text.split(" | ") if not _NUMBERING.match(cell.split(":", 1)[0].strip())]
    first = cells[0] if cells else ""
    marks = sorted(
        (match.start(), code) for code, pattern in _DEGREES for match in re.finditer(pattern, first, re.IGNORECASE)
    )
    named = [int(next(filter(None, match.groups()))) for match in _BATCH.finditer(first)]
    for number, (start, code) in enumerate(marks):
        end = marks[number + 1][0] if number + 1 < len(marks) else len(first)
        year = re.search(r"\b(20[12]\d)\b", first[start:end])
        found.append((code, int(year[1]) if year else None, year is None))
    # "B.Tech 2025, B.Sc., M.Sc.": a year is stated once for the first, and the others are named without one.
    if named and all(batch is None for _, batch, _ in found):
        return [(code, batch, False) for code, _, _ in found or [(None, None, False)] for batch in named]
    return found


def applies_to(text: str, degree: str | None, batch: int | None) -> bool | None:
    """Whether a line about one group of students is about this one. None when it names no group."""
    groups = groups_named(text)
    if not groups or degree is None:
        return None
    return any(code in (None, degree) and (every or year in (None, batch)) for code, year, every in groups)


def _time_after(text: str) -> time | None:
    found = _TIME.search(text)
    if not found or not 1 <= int(found[1]) <= 12:
        return None
    return time(int(found[1]) % 12 + (12 if found[3].lower() == "p" else 0), int(found[2] or 0))


def _dates_in(text: str, issued: date | None) -> list[date]:
    """Dates of a table cell. A day without a year belongs to the year after the notice was issued, at most."""
    if dates := find_dates(_tidy(text)):
        return dates
    found = _DAY_MONTH.search(text)
    if not found or issued is None:
        return []
    month = _MONTHS.index(found[2].lower()) + 1
    for year in (issued.year, issued.year + 1):
        try:
            if (day := date(year, month, int(found[1]))) >= issued:
                return [day]
        except ValueError:
            return []
    return []


def read_rows(layout: list[str], issued: date | None) -> list[dict[str, Any]]:
    """One action for each table row that has a closing date, such as each programme of a registration schedule."""
    actions = []
    for page, text in enumerate(layout, 1):
        lines = text.splitlines()
        for number, line in enumerate(lines):
            cells = [cell.split(":", 1) for cell in line.split(" | ")]
            named = [(name.strip(), value.strip()) for name, value in (cell for cell in cells if len(cell) == 2)]
            who = next((value for name, value in named if not _NUMBERING.match(name) and not find_dates(value)), None)
            if len(named) >= 2 and who:
                for heading, value in named:
                    if _DEADLINE_HEADING.search(heading) and (dates := _dates_in(value, issued)):
                        actions.append(_action(f"{heading}: {who}", dates[-1], _time_after(value), page, line))
            elif match := re.match(r"\s*(?:end date|last date|due date|deadline)\b[^:]*:\s*(.+)", line, re.IGNORECASE):
                if dates := _dates_in(match[1], issued):
                    # What closes is in the lines above, so the title says it better than this line.
                    actions.append(
                        _action(
                            "",
                            dates[-1],
                            _time_after(match[1]),
                            page,
                            f"{lines[number - 1]}\n{line}" if number else line,
                        )
                    )
    return actions


def _action(description: str, deadline: date | None, at: time | None, page: int | None, source: str) -> dict[str, Any]:
    return {
        "action_description": description[:500],
        "deadline": deadline,
        "deadline_time": at,
        "page_number": page,
        "source_text": source.strip()[:1000],
    }


def read_notice(pages: list[str], layout: list[str]) -> dict[str, Any]:
    pages = [re.sub(r"\b(\d{1,2})[*\"\u201d]\s+(?=[A-Z][a-z]{2})", r"\1th ", page) for page in pages]
    text = "\n".join(pages)
    simple = notice_candidates(pages)
    issued = date.fromisoformat(simple["issue_date_candidate"]) if simple["issue_date_candidate"] else None
    if issued is None:
        # A letterhead can come first. The date still stands before the first sentence.
        for line in [line for line in text.splitlines() if line.strip()][:14]:
            if (dates := find_dates(line)) and len(line.strip()) <= 60 and not _SUBJECT.match(line):
                issued = dates[0]
                break
    title = read_title(pages)
    reference = _REFERENCE.search(text)
    venue = _VENUE.search(text)
    actions = read_rows(layout or pages, issued)
    for action in actions:
        action["action_description"] = action["action_description"] or f"Last date: {title or 'this notice'}"[:500]
    covered = {action["deadline"] for action in actions}
    for item in simple["actions"]:
        deadline = date.fromisoformat(item["deadline"]) if item["deadline"] else None
        # Sentences without a date are left to the reader; as actions they are mostly noise.
        due = _DUE.search(item["description"])
        if deadline and due and deadline not in covered and deadline != issued:
            end = item["description"].rfind(str(deadline.year))
            actions.append(
                _action(
                    _DATED_END.sub("", item["description"]) or item["description"],
                    deadline,
                    _time_after(item["description"][end:]),
                    item["page"],
                    item["description"],
                )
            )
    unique = {(identity(action["action_description"]), action["deadline"]): action for action in actions}
    closing = [action["deadline"] for action in actions if action["deadline"]]
    return {
        "title": title,
        "reference_number": re.sub(r"\s", "", reference[0]).upper() if reference else None,
        "issuing_authority": read_authority(pages),
        "issue_date": issued,
        "effective_date": None,
        "expiry_date": max(closing, default=None),
        "venue": _tidy(venue[1]) if venue else None,
        "audience_scope": read_audience(title or "", "\n".join(layout or pages)),
        "plain_summary": None,
        "actions": list(unique.values())[:40],
    }
