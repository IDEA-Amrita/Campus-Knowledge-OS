"""Reads the mailbox of the app over IMAP. It is opened read-only: nothing is marked, moved or deleted."""

import imaplib
import re
from dataclasses import dataclass, field
from datetime import date, timedelta

IMAP_SECONDS = 30
FIRST_DAYS = 14  # How far back the first look goes.
MOST_AT_ONCE = 40
LARGEST = 15 * 1024 * 1024


class MailboxProblem(Exception):
    """In words an administrator can use."""


@dataclass
class Fetched:
    # Which mails were looked at: the number of the mailbox and the last mail in it.
    validity: str
    last: int
    messages: list[bytes] = field(default_factory=list)
    too_large: int = 0


def fetch(host: str, user: str, password: str, seen: tuple[str, int] | None, today: date) -> Fetched:
    """The mails after the last one seen, the oldest first."""
    try:
        box = imaplib.IMAP4_SSL(host, timeout=IMAP_SECONDS)
    except OSError as problem:
        raise MailboxProblem("The mail server can't be reached") from problem
    try:
        try:
            box.login(user, password)
        except imaplib.IMAP4.error as problem:
            raise MailboxProblem("The mail server refused the address or its app password") from problem
        box.select("INBOX", readonly=True)
        validity = (box.response("UIDVALIDITY")[1] or [b"0"])[0] or b"0"
        name = validity.decode()
        last = seen[1] if seen and seen[0] == name else 0
        since = (today - timedelta(FIRST_DAYS)).strftime("%d-%b-%Y")
        wanted = f"UID {last + 1}:*" if last else f"SINCE {since}"
        found = box.uid("SEARCH", wanted)[1][0] or b""
        # "9:*" also gives the last mail when there is none after it.
        numbers = sorted(number for number in map(int, found.split()) if number > last)[:MOST_AT_ONCE]
        result = Fetched(name, last)
        for number in numbers:
            size = box.uid("FETCH", str(number), "(RFC822.SIZE)")[1][0] or b""
            printed = re.search(rb"RFC822\.SIZE (\d+)", size if isinstance(size, bytes) else size[0])
            if printed and int(printed[1]) > LARGEST:
                result.too_large += 1
            else:
                parts = box.uid("FETCH", str(number), "(BODY.PEEK[])")[1]
                result.messages += [part[1] for part in parts if isinstance(part, tuple)]
            result.last = number
        return result
    except (OSError, imaplib.IMAP4.error) as problem:
        raise MailboxProblem("The mail server stopped answering") from problem
    finally:
        try:
            box.logout()
        except (OSError, imaplib.IMAP4.error):
            pass
