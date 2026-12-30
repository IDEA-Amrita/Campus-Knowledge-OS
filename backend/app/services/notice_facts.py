"""One circular or its dates, from the stored notices: "last date for course registration", "circular about fees"."""

import re
from collections.abc import Sequence
from datetime import date
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Document, Notice, NoticeChunk, NoticeExtractedAction
from app.processing.campus.calendar import say_date
from app.schemas.auth import CurrentUser
from app.services.lookup_service import Found, evidence_from
from app.services.notice_service import facts_text
from app.services.rbac import degree_code, reader_scope

Dated = tuple[Notice, Document, list[NoticeExtractedAction]]
_NOTICE = re.compile(r"\b(?:circulars?|notices?|announcements?|notifications?)\b")
_DATE = re.compile(
    r"\b(?:last dates?|last day|due dates?|deadlines?|when|dates?|till when|until when|open|opens|start|starts|started"
    r"|over|closed?|closes|end|ends|link|portal|extended|status)\b"
)
# What is asked, the words of the question, and the words in the titles of its circulars.
_SUBJECTS = (
    ("supplementary exam registration", r"supplementary|supply|supplies|arrears?|backlogs?", r"supplementary"),
    (
        "elective change",
        r"elective change|chang(?:e|ing) (?:of )?(?:my |the |an )?electives?|electives? (?:swap|changing)",
        r"elective change",
    ),
    (
        "fee payment",
        r"(?:tuition |semester |sem |college |course )?fees?(?: payments?)?"
        r"|pay(?:ing)? (?:the |my )?(?:tuition )?fees?",
        r"\bfees?\b",
    ),
    (
        "course registration",
        r"(?:course|courses|semester|sem|online|aums)?\s*(?:re-?)?registration|register (?:for )?(?:my |the )?courses?"
        r"|enrol\w*",
        r"course registration",
    ),
)
_FILLER = set(
    """a about am an and any are at be by can circular circulars college could date dates day deadline deadlines did do
    does due end ends even extended for from get give go has have hey how i in is it its last latest link me my new next
    notice notices notification notifications announcement announcements now of on open opens or our over pay paying
    payment please portal recent regarding registration related say semester sem show started start starts status still
    tell that the their there they this till to today until upcoming was we what when which will with year you your
    odd close closes closed issued came come released release current this college campus amrita university official
    aums tomorrow week month happening doing complete completed btech mtech first second third fourth final final-year
    one two three four five six seven eight 1st 2nd 3rd 4th 5th 6th 7th 8th more details detail information
    info""".split()
)
# Rules and amounts are not in a circular's dates.
_NOT_DATES = re.compile(
    r"\b(?:how much|amount|structure|procedure|process|steps|how (?:to|do|can)|rules?|policy|refund|scholarship|hostel"
    r"|exam|re-?valuation|hackathons?|workshops?|events?|library|certificates?|minimum|maximum|credits?|loan|receipt"
    r"|cost|hall ticket|late fee|fine|penalty|installments?|project|thesis|phd|gate|placement|company|companies)\b"
)


# "UG - Term out (All Programs) : Rs.1500/- per subject."
_PER_SUBJECT = re.compile(
    r"^\W*(?P<who>[A-Z][A-Za-z -]*?) *(?:\(All Programs\))? *(?::|-|\u2013) *Rs\.? ?(?P<fee>[\d,]+)(?:/-)? per subject",
    re.M,
)
_EXAM_FEE = re.compile(
    r"\b(?:supplementary|supply|arrears?|backlogs?|term ?-?outs?|exams?|examinations?|remedial)\b.*\b(?:fees?|cost"
    r"|pay)\b"
    r"|\b(?:fees?|cost|pay)\b.*\b(?:supplementary|supply|arrears?|backlogs?|exams?|examinations?|remedial)\b"
)
_FEE_WORDS = _FILLER | set(
    """supplementary supply arrear arrears backlog backlogs exam exams examination examinations remedial fee fees cost
    costs much many amount charge charges per each one subject subjects paper papers course ug pg regular student
    students
    term out attend write writing should must need needed failed register""".split()
)


async def _fee(db: AsyncSession, user: CurrentUser, text: str) -> Found | None:
    """ "How much is the supplementary exam fee", from the newest circular that prints it."""
    if not _EXAM_FEE.search(text) or any(word not in _FEE_WORDS for word in re.findall(r"[a-z0-9-]+", text)):
        return None
    remedial = "remedial" in text
    rows = await db.execute(
        select(NoticeChunk, Notice, Document)
        .join(Notice, Notice.id == NoticeChunk.notice_id)
        .join(Document, Document.id == Notice.document_id)
        .where(reader_scope(user), Document.status == "indexed", NoticeChunk.content.ilike("%per subject%"))
        .order_by(Notice.issue_date.desc().nulls_last())
    )
    for chunk, notice, document in rows:
        fees = [(one["who"].strip(" -"), one["fee"]) for one in _PER_SUBJECT.finditer(chunk.content)]
        fees = [(who, fee) for who, fee in fees if who.lower().startswith("remedial") == remedial]
        if not fees:
            continue
        issued = f" of {notice.issue_date.day} {notice.issue_date:%B %Y}" if notice.issue_date else ""
        source = [evidence_from(document, chunk.page_number, "Notice", chunk.content)]
        noted = {"tool": "notices"}
        if remedial:
            said = f"The remedial fee is **\u20b9{fees[0][1]}** per subject"
            said = f"{said}, says the circular{issued} on course registration. [1]"
            return Found(source, direct=said, computed=True, noted=noted)
        lines = [f"- {re.sub(r' - ', ', ', who)}: **\u20b9{fee}** per subject [1]" for who, fee in fees]
        head = f"This is the fee for **supplementary exams**, from the circular{issued}:"
        return Found(
            source, direct="\n".join([head, "", *lines]), choices=["Latest notices"], computed=True, noted=noted
        )
    return None


_PAY_WORDS = _FEE_WORDS | set(
    """how to can could i do does we my our the in for of is are where pay paying paid payment payments tuition college
    sem semester course annual yearly year fee fees structure amount much cost online portal link website steps process
    procedure method late fine penalty delay delayed after installment installments instalment instalments emi part
    parts details about what which way ways upi card net banking neft university campus this next even odd if not don't
    dont be made""".split()
)
# What the circular prints about paying, and the sentence for it.
_HOW_TO_PAY = (
    (
        r"Payment of tuition fees shall be made only through the MyAmrita Portal",
        "Pay the tuition fee only through the **MyAmrita portal**:",
    ),
    (
        r"Access the portal at (my\.amrita\.edu) and log in using your University Email ID",
        "- Open **{0}** and log in with your university e-mail address.",
    ),
    (
        r"Step-by-step instructions for fee payment are available under the Services tab",
        "- The steps are shown there under **Services**.",
    ),
    (
        r"Fee receipts will be available for download in the portal",
        "- After the payment you can download the receipt there.",
    ),
    (
        r"Registration for Odd Semester courses through AUMS will be enabled only for students who have paid",
        "- You can register for courses in AUMS only when the fee is paid.",
    ),
    (r"due on or before (\d+ \w+ \d{4}) for all higher-semester", "- It was due by {0} for all higher semesters."),
)  # fmt: skip
_NOT_SAID = (
    (r"\b(?:how much|structure|amount|cost)\b", "None of the circulars I have prints how much the fee is."),
    (r"\b(?:late|fine|penalty|delay\w*|not paid|don'?t pay)\b", "The circular names no fine for paying late."),
    (r"\b(?:instal\w+|emi|parts?)\b", "The circular says nothing about paying in parts."),
)


async def _payment(db: AsyncSession, user: CurrentUser, text: str) -> Found | None:
    """ "How do I pay the fees", from the newest circular that says so."""
    if not re.search(r"\bfees?\b", text) or _DATE.search(text):
        return None
    if _NOTICE.search(text) and not re.search(r"\b(?:how|pay\w*|online|portal|link|steps)\b", text):
        return None  # "Any circular about fees" wants the circulars.
    if any(word not in _PAY_WORDS for word in re.findall(r"[a-z0-9'-]+", text)):
        return None
    rows = await db.execute(
        select(NoticeChunk, Notice, Document)
        .join(Notice, Notice.id == NoticeChunk.notice_id)
        .join(Document, Document.id == Notice.document_id)
        .where(reader_scope(user), Document.status == "indexed", NoticeChunk.content.ilike("%MyAmrita Portal%"))
        .order_by(Notice.issue_date.desc().nulls_last())
    )
    for chunk, notice, document in rows:
        printed = " ".join(chunk.content.split())
        found = [(re.search(pattern, printed, re.IGNORECASE), says) for pattern, says in _HOW_TO_PAY]
        lines = [f"{says.format(*match.groups())} [1]" for match, says in found if match]
        if not lines:
            continue
        open_points = [says for pattern, says in _NOT_SAID if re.search(pattern, text)]
        issued = f" of {notice.issue_date.day} {notice.issue_date:%B %Y}" if notice.issue_date else ""
        said = "\n".join(
            [*(["".join(open_points), ""] if open_points else []), *lines, "", f"This is from the circular{issued}."]
        )
        source = [evidence_from(document, chunk.page_number, "Notice", chunk.content)]
        choices = ["Last date to pay the fees", "Where is the student certificates and fee office?"]
        return Found(source, direct=said, computed=True, noted={"tool": "notices"}, choices=choices)
    return None


def _names_reader(text: str, user: CurrentUser) -> bool:
    """Whether a date is for the reader. A date that names no batch is for everybody, and staff see all of them."""
    if user.role != "student":
        return True
    years = re.findall(r"\b20[12]\d\b", re.sub(r"\b20\d\d ?[-\u2013] ?(?:20)?\d\d\b", " ", text))
    # "2026 admissions" and "B.Tech 2025" name a batch, "22 November 2026" does not.
    named = [year for year in years if re.search(rf"(?:[a-z.)] {year}\b|\b{year} (?:admission|batch))", text, re.I)]
    named = [year for year in named if not re.search(rf"\b\d{{1,2}}(?:st|nd|rd|th)? [A-Z][a-z]+,? {year}\b", text)]
    if named and (user.batch_year is None or str(user.batch_year) not in named):
        return False
    degrees = {
        "BTECH": r"b\.? ?tech",
        "MTECH": r"m\.? ?tech",
        "MSW": r"\bmsw\b",
        "BSW": r"\bbsw\b",
        "MSC": r"(?<!int\. )(?<!int )m\.? ?sc",
        "BSC": r"b\.? ?sc",
        "IMSC": r"int\.? ?m\.? ?sc",
        "BA": r"\bba\b",
        "MA": r"\bma\b",
        "PHD": r"ph\.? ?d",
    }
    said = {degree for degree, printed in degrees.items() if re.search(printed, text, re.IGNORECASE)}
    return not said or degree_code(user) in said


def _is_own(action: NoticeExtractedAction, user: CurrentUser) -> bool:
    return bool(user.batch_year) and re.search(rf"\b{user.batch_year}\b", action.action_description) is not None


async def _with_actions(db: AsyncSession, rows: Sequence[Any]) -> list[Dated]:
    found = []
    for notice, document in rows:
        actions = await db.scalars(
            select(NoticeExtractedAction)
            .where(NoticeExtractedAction.notice_id == notice.id)
            .order_by(NoticeExtractedAction.deadline.nulls_last(), NoticeExtractedAction.deadline_time.nulls_last())
        )
        found.append((notice, document, list(actions)))
    return found


def _until(action: NoticeExtractedAction) -> str:
    clock = action.deadline_time
    at = f", {clock.hour % 12 or 12}:{clock:%M %p}" if clock else ""
    return f"{say_date(action.deadline)}{at}" if action.deadline else ""


def _source(notice: Notice, document: Document, actions: Sequence[NoticeExtractedAction]) -> Any:
    lines = [facts_text(notice, []), *(f"{one.action_description} - {_until(one)}" for one in actions if one.deadline)]
    if notice.plain_summary:
        lines.append(notice.plain_summary)
    return evidence_from(document, 1, "Notice", "\n".join(lines))


async def _dates(db: AsyncSession, user: CurrentUser, text: str, today: date) -> Found | None:
    subject = next(((name, titles) for name, asked, titles in _SUBJECTS if re.search(rf"\b(?:{asked})\b", text)), None)
    if subject is None:
        return None
    name, titles = subject
    plain = re.sub("|".join(rf"\b(?:{asked})\b" for _, asked, _ in _SUBJECTS), " ", text)
    if any(word not in _FILLER and not word.isdigit() for word in re.findall(r"[a-z0-9-]+", plain)):
        return None
    rows = await db.execute(
        select(Notice, Document)
        .join(Document, Document.id == Notice.document_id)
        .where(reader_scope(user), Notice.title.op("~*")(titles.replace(r"\b", r"\y")))
        .order_by(Notice.issue_date.desc().nulls_last())
        .limit(6)
    )
    dated = []
    for notice, document, actions in await _with_actions(db, rows.all()):
        # A circular on registration can also have the fee dates in it, and the other way round.
        mine = [one for one in actions if one.deadline and _names_reader(one.action_description, user)]
        # Of several dates the ones that name the reader's batch count, unless something else is asked for.
        again = re.search(r"\bre-?registration\b", text)
        own = [
            one
            for one in mine
            if (re.search(r"re-?registration", one.action_description, re.IGNORECASE) if again else _is_own(one, user))
        ]
        mine = own or mine
        if mine:
            dated.append((notice, document, mine))
    if not dated:
        nothing = f"None of the circulars I can show you has a date for {name}"
        return Found(missing=nothing, choices=["Latest notices"], final=True, noted={"tool": "notices"})
    ahead = [one for one in dated if any(action.deadline and action.deadline >= today for action in one[2])]
    shown = ahead or dated[:1]
    evidence, lines = [], []
    for number, (notice, document, actions) in enumerate(shown, 1):
        evidence.append(_source(notice, document, actions))
        lines.append(f"**{notice.title}** [{number}]")
        for action in actions[:6]:
            over = " (over)" if action.deadline and action.deadline < today else ""
            what = re.sub(r"\s*-?\s*(?:Online Registration )?End Date:\s*", "", action.action_description)
            what, day = what.strip(" ."), action.deadline
            printed = day and re.search(rf"\b{day.day}(?:st|nd|rd|th)? {day:%B}\b", what)
            lines.append(f"- {what}{over}" if printed else f"- {what}: **{_until(action)}**{over}")
        lines.append("")
    if not ahead:
        lines.insert(0, f"No date for {name} is ahead of us. The latest circular I have for you is:\n")
    lines.append("I read the dates from the circular automatically, so open it before you rely on them.")
    noted = {"tool": "notices"}
    return Found(evidence, direct="\n".join(lines).strip(), choices=["Latest notices"], computed=True, noted=noted)


def _about(notice: Notice, number: int, actions: Sequence[NoticeExtractedAction], today: date, long: bool) -> str:
    said = f"**{notice.title}**"
    if notice.issue_date:
        said += f", issued {notice.issue_date.day} {notice.issue_date:%B %Y}"
    said += f" [{number}]"
    if long and notice.plain_summary:
        said += f"\n\n{notice.plain_summary}"
    ahead = [one for one in actions if one.deadline and one.deadline >= today]
    if ahead:
        said += f"\n\nNext date: **{_until(ahead[0])}** ({ahead[0].action_description})"
    return said


async def _by_words(db: AsyncSession, user: CurrentUser, text: str, today: date) -> Found | None:
    """ "Circular about hostel": the circulars that have the words in their title or text."""
    words = [word for word in re.findall(r"[a-z0-9-]+", text) if word not in _FILLER and not word.isdigit()]
    words = [re.sub(r"(?<=[a-z]{4})s$", "", word) for word in words]
    query = select(Notice, Document).join(Document, Document.id == Notice.document_id)
    query = query.where(reader_scope(user), Document.doc_type == "notice")
    order = (Notice.issue_date.desc().nulls_last(), Notice.created_at.desc())
    if not words:
        if not re.search(r"\b(?:last|latest|newest|recent|new)\b.*\babout\b|\babout what\b", text):
            return None
        rows = await _with_actions(db, (await db.execute(query.order_by(*order).limit(1))).all())
    else:
        for word in words:
            like = f"%{word}%"
            inside = select(NoticeChunk.notice_id).where(NoticeChunk.content.ilike(like))
            query = query.where(or_(Notice.title.ilike(like), Notice.plain_summary.ilike(like), Notice.id.in_(inside)))
        in_title = func.bool_and(Notice.title.ilike(f"%{words[0]}%")).over(partition_by=Notice.id)
        rows = await _with_actions(db, (await db.execute(query.order_by(in_title.desc(), *order).limit(4))).all())
    if not rows:
        named = " ".join(words)
        said = f"None of the circulars I can show you names {named}"
        return Found(missing=said, choices=["Latest notices"], final=True, noted={"tool": "notices"})
    evidence, parts = [], []
    for number, (notice, document, actions) in enumerate(rows, 1):
        evidence.append(_source(notice, document, actions))
        parts.append(_about(notice, number, actions, today, long=len(rows) == 1 or number == 1))
    head = "" if len(rows) == 1 else f"{len(rows)} circulars fit, the closest first:\n\n"
    direct = head + "\n\n".join(parts)
    return Found(evidence, direct=direct, choices=["Latest notices"], computed=True, noted={"tool": "notices"})


async def asked_about(db: AsyncSession, user: CurrentUser, message: str, today: date) -> Found | None:
    text = " ".join(re.sub(r"[?!,.']", " ", message.lower()).split())
    if len(text.split()) > 16:
        return None
    if fee := await _fee(db, user, text) or await _payment(db, user, text):
        return fee
    named = _NOTICE.search(text) is not None
    if _DATE.search(text) and not _NOT_DATES.search(text) and (found := await _dates(db, user, text, today)):
        return found
    return await _by_words(db, user, text, today) if named else None
