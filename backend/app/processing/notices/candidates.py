"""Extract unverified notice candidates. Nothing here is authoritative."""
import re

from app.processing.common.text_dates import find_dates

_ACTION = re.compile(r"\b(submit|register|apply|pay|attend|bring|upload|complete|report|return|renew"
                     r"|collect|confirm|enrol|enroll|deposit|vacate|download|fill)\b", re.I)
_DEADLINE = re.compile(r"\b(?:by|before|until|till|due|deadline|last\s+date|end\s+date|closes?|(?:from|between)\b.*\b(?:to|and)|no(?:t)?\s+later\s+than)\b", re.I)
_WINDOW = re.compile(r"\b(?:from|between)\b.*\d.*\b(?:to|and|till|until)\b.*\d", re.I)
_NEW_ITEM = re.compile(r"\s*(?:\(?\w{1,3}[.)]\s|[-*\u2022])")
_BULLET = re.compile(r"^[\s\u2022\u25cf\u25aa\uf0a7\uf0b7\uf0d8*-]+")
_OBLIGED = re.compile(r"\b(?:must|should|shall|have to|has to|need to|required to|requested to|advised to|mandatory to|kindly|please)\b", re.I)
_INTERFACE_STEP = re.compile(r"\b(?:click|captcha|screen|button)\b", re.I)
_ISSUED = re.compile(r"^\s*(?:date|dated|issued\s+on)\s*[:\-]?\s*(.+)$", re.I)
_AUTHORITY = re.compile(r"\b(controller of examinations|registrar|dean[^,.\n]{0,60}|principal|director[^,.\n]{0,60}"
                        r"|head of (?:the )?department[^,.\n]{0,60}|office of [^,.\n]{3,60})", re.I)


def identity(description: str) -> str:
    """Normalize like the uq_notice_actions_identity database index."""
    return " ".join(description.split()).lower()


def _sentences(page: str) -> list[str]:
    """Rejoin a sentence that a page wraps over several lines."""
    joined: list[str] = []
    for raw in page.splitlines():
        line = " ".join(_BULLET.sub("", raw).split())
        if not line:
            continue
        bulleted = bool(raw.strip()) and bool(_BULLET.match(raw.strip()))
        labelled = joined and (line[0] == ":" or (joined[-1][-1] == ":" and find_dates(line)))
        continues = labelled or joined and not bulleted and joined[-1][-1] not in ".:;!?" and not joined[-1][-1].isdigit() and not _NEW_ITEM.match(line) and (
            line[0].islower() or re.search(r"\b(?:by|before|on|the|of|to|and|until|till|is|than)$|,$", joined[-1], re.I))
        if continues:
            joined[-1] += " " + line
        else:
            joined.append(line)
    return joined


def _deadline(sentence: str, dates: list) -> str | None:
    """One date, or the end of a "from X to Y" window. Anything else is ambiguous."""
    distinct = sorted(set(dates))
    if len(distinct) == 1:
        return distinct[0].isoformat()
    if len(distinct) == 2 and dates == distinct and _WINDOW.search(sentence):
        return distinct[1].isoformat()
    return None


def notice_candidates(pages: list[str]) -> dict:
    text = "\n".join(pages)
    actions: dict[str, dict] = {}
    for page_number, page in enumerate(pages, 1):
        for sentence in _sentences(page):
            description = sentence[:2000]
            dates = find_dates(description)
            verb = _ACTION.search(description)
            wanted = (dates and _DEADLINE.search(description)) or (
                verb and not _INTERFACE_STEP.search(description) and (verb.start() < 4 or _OBLIGED.search(description)))
            if wanted and not _ISSUED.match(description) and identity(description) not in actions:
                actions[identity(description)] = {
                    "description": description, "page": page_number,
                    "deadline": _deadline(description, dates)}
    issue_date = None
    for line in text.splitlines():
        if (match := _ISSUED.match(line)) and (dates := find_dates(match[1])):
            issue_date = dates[0].isoformat()
            break
    if issue_date is None:
        # Many circulars print the date alone above the title.
        for line in [line for line in text.splitlines() if line.strip()][:4]:
            dates = find_dates(line)
            if len(dates) == 1 and len(line.strip()) <= 25:
                issue_date = dates[0].isoformat()
                break
    authority = _AUTHORITY.search(text)
    return {"dates": [item.isoformat() for item in find_dates(text)],
            "action_candidates": [item["description"] for item in actions.values()],
            "actions": list(actions.values()), "issue_date_candidate": issue_date,
            "issuing_authority_candidate": " ".join(authority[0].split()) if authority else None,
            "verified": False}
