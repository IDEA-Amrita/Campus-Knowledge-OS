"""A mail as text: who sent it, whether that is proven, and what it says without personal parts."""

import hashlib
import re
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from email import message_from_bytes, policy
from email.message import EmailMessage
from email.utils import parseaddr
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

MOST_CHARACTERS = 12_000
MOST_FILES = 3
SMALLEST_PICTURE = 20_000  # Smaller ones are logos.
MOST_LINKS = 25
FILES = {
    "application/pdf": ".pdf",
    "image/jpeg": ".jpg",
    "image/png": ".png",
}

_URL = re.compile(r"https?://[^\s<>\"')\]]+")
_PHONE = re.compile(
    r"(?<![\w/])(?:\+?91[\s-]?|0)?[6-9]\d{4}[\s-]?\d{5}(?![\w/])|(?<![\w/])[6-9]\d{2}[\s-]\d{3}[\s-]\d{4}\b"
)
_ADDRESS = re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b")
_ROLL = re.compile(r"\b[a-z]{2}\.[a-z]{2}\.[a-z]\d[a-z]{3}\d{5}\b", re.I)
_HEADER = re.compile(r"^\s*(from|sent|to|cc|bcc|date|subject|importance|attachments)\s*:", re.I)
_GREETING = re.compile(
    r"^\s*(?:dear|hi|hello|respected|greetings|good (?:morning|afternoon|evening))\b(?:[\s,/&.]+[^\d\s]+){0,6}\s*$",
    re.I,
)
_CLOSING = re.compile(
    r"^\s*(?:thanks|thank you|thanking you|(?:with |warm |best |kind )*(?:regards|wishes)|sincerely|yours \w+)\b"
    r".{0,40}$",
    re.I,
)
_CONTACT = re.compile(
    r"^\s*(?:for (?:any |more )?(?:quer|detail|info|clarif)\w*.*contact|contact"
    r"|(?:student |faculty )?co-?ordinators?)\b",
    re.I,
)
_PERSONAL = re.compile(
    r"\bone[- ]time (?:password|code)\b|\botp\b|\bverification code\b|\breset (?:your|the) password\b"
    r"|\byour (?:marks?|grades?|cgpa|password|hall ticket|leave (?:request|application))\b"
    r"|\byour results? (?:is|are|has|have)\b"
    r"|\byour attendance (?:is (?:below|low|only|less|\d)|percentage|shortage)"
    r"|\byour (?:\w+ )?fees? (?:is |are |payment |of )?(?:due|pending|overdue|received|rs)",
    re.I,
)


@dataclass
class Mail:
    key: str
    sender: str
    proven: bool
    subject: str
    body: str
    received: datetime
    personal: bool


def read_mail(raw: bytes, checked_by: str, file_text: Callable[[Path, str], str]) -> Mail:
    """`checked_by` is the server that received the mail and checked its signature."""
    message = message_from_bytes(raw, policy=policy.default)
    sender = parseaddr(str(message.get("From", "")))[1].lower()
    identity = str(message.get("Message-ID", "")).strip() or hashlib.sha256(raw).hexdigest()
    subject = _tidy(re.sub(r"^\s*(?:(?:fwd?|re|fw)\s*:\s*)+", "", str(message.get("Subject", "")), flags=re.I))
    text, links = _written(message)
    whole = f"{subject}\n{text}"
    files = _files(message, file_text)
    personal = bool(_PERSONAL.search(whole) or _ROLL.search(whole) or _ROLL.search("\n".join(files)))
    parts = [without_people(text), *(f"In the attached file:\n{without_people(file)}" for file in files)]
    body = "\n\n".join(part for part in parts if part.strip())[:MOST_CHARACTERS]
    listed = [f"Link {number}: {name} {url}" for number, (name, url) in enumerate(links, 1)]
    return Mail(
        key=hashlib.sha256(identity.encode()).hexdigest(),
        sender=sender[:320],
        proven=proven(message, sender, checked_by),
        subject=without_people(subject)[:300] or "(no subject)",
        body="\n".join([body, *listed]).strip(),
        received=_received(message),
        personal=personal,
    )


def proven(message: EmailMessage, sender: str, checked_by: str) -> bool:
    """Whether the mail really comes from the domain of its sender. Anybody can write any name into "From"."""
    domain = sender.rpartition("@")[2]
    results = message.get_all("Authentication-Results") or []
    if not domain or not results or not checked_by:
        return False
    # Every server puts its own result on top. The ones below can be made up by the sender.
    said = re.sub(r'"[^"]*"|\([^()]*\)', " ", str(results[0]).lower())
    server, *clauses = [clause.strip() for clause in said.split(";")]
    if server.split()[:1] != [checked_by.lower()]:
        return False
    for clause in clauses:
        if clause.startswith("dmarc=pass") and re.search(rf"\bheader\.from={re.escape(domain)}(?![\w.-])", clause):
            return True
        if clause.startswith("dkim=pass"):
            signed = re.search(r"\bheader\.(?:i=\S*@|d=)([\w.-]+)", clause)
            if signed and "." in signed[1] and (domain == signed[1] or domain.endswith(f".{signed[1]}")):
                return True
    return False


def _received(message: EmailMessage) -> datetime:
    now = datetime.now(UTC)
    try:
        sent = message["Date"].datetime
    except (AttributeError, TypeError, ValueError):
        return now
    if sent is None:
        return now
    return min(sent if sent.tzinfo else sent.replace(tzinfo=UTC), now)


def _tidy(text: str) -> str:
    return " ".join(text.split())


def _content(part: EmailMessage) -> str:
    try:
        return str(part.get_content())
    except (LookupError, UnicodeError, ValueError):
        payload = part.get_payload(decode=True)
        return payload.decode("utf-8", "replace") if isinstance(payload, bytes) else ""


def _written(message: EmailMessage) -> tuple[str, list[tuple[str, str]]]:
    """The text, and its links with their names."""
    links: list[tuple[str, str]] = []
    part = message.get_body(preferencelist=("html", "plain"))
    if part is None:
        return "", links
    text = _content(part)
    if part.get_content_type() == "text/html":
        page = _Html()
        page.feed(text)
        page.close()
        text = page.text()
        for name, address in page.links:
            _add(links, name, address)
    for url in _URL.findall(text):
        _add(links, "", url)
    text = _URL.sub(lambda found: _plain_link(found[0]) or "", text)
    lines = [_tidy(line) for line in text.replace("\r", "").split("\n")]
    return "\n".join(line for line in lines if line), links


class _Html(HTMLParser):
    """The lines of an HTML mail. Mails use tables for facts and also for their whole layout, so a row becomes one line
    only when its cells are short."""

    BREAKS = frozenset("p div br li ul ol h1 h2 h3 h4 h5 h6 section article blockquote hr table center".split())
    HIDDEN = frozenset(("script", "style", "head", "title"))
    SHORT = 150

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.links: list[tuple[str, str]] = []
        self._link: tuple[str, list[str]] | None = None
        self._hidden = 0
        # The page itself, then the cells and rows that are open.
        self._parts: list[list[str]] = [[]]
        self._rows: list[list[str]] = []

    def text(self) -> str:
        while self._rows:
            self._end_row()
        return "".join(self._parts[0])

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self.HIDDEN:
            self._hidden += 1
        elif tag == "tr":
            self._rows.append([])
        elif tag in ("td", "th") and self._rows:
            self._parts.append([])
        elif tag in self.BREAKS:
            self._parts[-1].append("\n")
        elif tag == "a" and (address := dict(attrs).get("href")):
            self._link = (address, [])

    def handle_endtag(self, tag: str) -> None:
        if tag in self.HIDDEN:
            self._hidden = max(self._hidden - 1, 0)
        elif tag in ("td", "th"):
            self._end_cell()
        elif tag == "tr" and self._rows:
            self._end_row()
        elif tag in self.BREAKS:
            self._parts[-1].append("\n")
        elif tag == "a" and self._link:
            self.links.append(("".join(self._link[1]), self._link[0]))
            self._link = None

    def _end_cell(self) -> None:
        if self._rows and len(self._parts) > 1:
            self._rows[-1].append("".join(self._parts.pop()).strip())

    def _end_row(self) -> None:
        if len(self._parts) > len(self._rows):
            self._end_cell()
        cells = [cell for cell in self._rows.pop() if cell]
        short = len(cells) > 1 and all(len(cell) <= self.SHORT for cell in cells)
        joined = ": ".join(cells) if len(cells) == 2 else " | ".join(cells)
        self._parts[-1].append("\n" + (_tidy(joined) if short else "\n".join(cells)) + "\n")

    def handle_data(self, data: str) -> None:
        if self._hidden:
            return
        # Line ends in the source mean nothing in HTML.
        plain = re.sub(r"\s+", " ", data)
        self._parts[-1].append(plain)
        if self._link:
            self._link[1].append(plain)


def _add(links: list[tuple[str, str]], name: str, address: str) -> None:
    url = _plain_link(address)
    if url and len(links) < MOST_LINKS and url not in [known for _, known in links]:
        name = "" if _URL.search(name) else _ADDRESS.sub("", _PHONE.sub("", _tidy(name)))[:80]
        links.append((name, url))


def _plain_link(address: str) -> str | None:
    """The page a link really opens. Outlook wraps links, with the address of the reader inside."""
    address = address.strip().rstrip(".,;")
    try:
        parts = urlsplit(address)
        if parts.hostname and parts.hostname.endswith("safelinks.protection.outlook.com"):
            address = parse_qs(parts.query).get("url", [""])[0]
            parts = urlsplit(address)
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or not parts.hostname or "." not in parts.hostname:
        return None
    if "unsubscribe" in address.lower():
        return None
    if "@" in parts.query or "%40" in parts.query:
        address = address.split("?")[0]
    return address if len(address) <= 1500 else None


def _files(message: EmailMessage, file_text: Callable[[Path, str], str]) -> list[str]:
    """What posters and short PDF files say."""
    found: list[str] = []
    for part in message.walk():
        kind = part.get_content_type()
        if kind not in FILES or len(found) == MOST_FILES:
            continue
        content = part.get_payload(decode=True)
        if not isinstance(content, bytes) or (kind != "application/pdf" and len(content) < SMALLEST_PICTURE):
            continue
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / f"file{FILES[kind]}"
            path.write_bytes(content)
            text = file_text(path, kind)
        if text.strip():
            found.append(text.strip()[: MOST_CHARACTERS // 2])
    return found


def without_people(text: str) -> str:
    """Leaves out greetings, signatures, phone numbers and the addresses of single people."""
    given = text.split("\n")
    lines, closed, head = [], False, False
    for index, line in enumerate(given):
        # The head of a mail that was passed on. Its text comes after it. "Date: 5 January" alone is about an event.
        head = bool(_HEADER.match(line)) and (head or _starts_head(given[index : index + 4]))
        if head:
            closed = False
            continue
        if closed or _GREETING.match(line):
            continue
        if _CLOSING.match(line):
            closed = True
            continue
        if _CONTACT.match(line) and len(line) < 160:
            continue
        if _PHONE.search(line) and len(line) < 60:
            continue
        line = _PHONE.sub("[phone removed]", line)
        lines.append(_ADDRESS.sub(lambda found: "[address removed]" if _private(found[0]) else found[0], line))
    return "\n".join(lines).strip()


def _starts_head(lines: list[str]) -> bool:
    names = [found[1].lower() for line in lines if (found := _HEADER.match(line))]
    return bool(names) and names[0] == "from" and bool({"sent", "to", "subject"} & set(names[1:]))


def _private(address: str) -> bool:
    """Addresses with numbers or at public services belong to people, the others mostly to offices."""
    name, _, domain = address.lower().partition("@")
    return bool(re.search(r"\d", name)) or domain.split(".")[0] in ("gmail", "yahoo", "outlook", "hotmail")
