"""Office phone numbers from the campus intercom address book."""

import re

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import CampusChunk, Document
from app.schemas.auth import CurrentUser
from app.services.lookup_service import Found, evidence_from
from app.services.rbac import reader_scope

CATEGORY = "intercom"
_ASKS = re.compile(
    r"\bintercom\b|\bextension (?:number|no)\b|\bextension (?:of|for)\b|\bland\s?line\b|\btelephone\b"
    r"|\b(?:phone|contact) (?:number|no)\b"
)
_FILLER = set(
    """what whats is the are of for number no intercom extension phone contact telephone landline line land i need want
    give me tell please can get a an to in at how do and our campus office department dept dr mr ms mrs prof sir mam
    madam""".split()
)
MOST = 8


def _stem(word: str) -> str:
    return re.sub(r"(?:ies|y|ian|s)$", "", word) if len(word) > 4 else word


async def asked_about(db: AsyncSession, user: CurrentUser, message: str) -> Found | None:
    text = message.lower()
    if not _ASKS.search(text) or len(text.split()) > 14:
        return None
    wanted = {_stem(word) for word in re.findall(r"[a-z]+", text.replace("'s", "")) if word not in _FILLER}
    if not wanted:
        return None
    rows = await db.execute(
        select(CampusChunk.content, CampusChunk.page_number, Document)
        .join(Document, Document.id == CampusChunk.document_id)
        .where(reader_scope(user), Document.metadata_json["category"].astext == CATEGORY)
    )
    found: dict[str, tuple[Document, int]] = {}
    for content, page, document in rows:
        for line in content.splitlines():
            if " | " in line and wanted <= {_stem(word) for word in re.findall(r"[a-z]+", line.lower())}:
                found.setdefault(line, (document, page))
    if not found:
        return None
    # The office itself comes before the people and rooms around it.
    lines = sorted(found, key=lambda line: ("office" not in line.lower(), len(line)))[:MOST]
    document, page = found[lines[0]]
    shown = "\n".join(f"- {line.replace(' | ', ', ')} [1]" for line in lines)
    more = f"\n\n{len(found) - MOST} more match. Add a name or a department." if len(found) > MOST else ""
    evidence = evidence_from(document, page, "Intercom", "\n".join(lines))
    return Found([evidence], direct=f"From the campus intercom address book:\n\n{shown}{more}", settled=True)
