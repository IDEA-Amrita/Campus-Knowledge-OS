"""What the pages of the college print about certificates, exams, accounts, hostels and the rules of the campus.

Every sentence names the words that its page has to print. When a page changes and no longer prints them, the sentence
is left out, so it can't become wrong unnoticed.
"""

import re
from dataclasses import dataclass

# The titles of the stored pages.
PAGES = {
    "network": "ICTS",
    "aums": "Amrita University Management System (AUMS)",
    "aums steps": "AUMS Course Registration - Help Document",
    "steps": "Standard Operating Procedure(SOP)",
    "cell": "Exam cell",
    "forms": "Forms - Exams related",
    "fees": "Fee & Contact Details for Certificates",
    "paying": "Fee & Contact Details for Certificates \u00b7 (Click Here - Procedure for Fee Payment)",
    "duplicate": "Forms - Exams related \u00b7 Application Forms \u00b7 Duplicate Certificate",
    "conversion": "Exam cell: CGPA conversion certificate",
    "controller": "Office of the Controller of Examinations (COE)",
    "charges": "Processing Charges on services related to COE\u2019s Office",
    "contacts": "Contact US",
    "bonafide": "How to apply for Bonafide Certificates online(Upto 2021 admissions only)",
    "paid": "Additional information on fee payment status update on my.amrita.edu portal.",
    "esanad": "eSanad certificate verification",
    "support": "ICTS Support contacts",
    "wifi": "How to login to Amrita WiFi",
    "android": "How to connect Amrita Wi-Fi from latest versions of Android. (Android 11 or Later)",
    "windows": "How to Connect to Amrita Wi-Fi on Windows 11",
    "ubuntu": "Ubuntu Instructions for Connecting to Amrita Campus Wi-Fi",
    "mac": "Register Laptop MAC address",
    "mac steps": "Register Laptop MAC address \u00b7 Mac-id-cms.pdf",
    "mac find": "Register Laptop MAC address \u00b7 Laptop-Mac-id_Collection_Guidelines.pdf",
    "password": "How to update your password for the Campus Management System (CMS)",
    "vpn": "VPN Access",
    "matlab": "MATLAB licensing for Amrita Faculty, Students and Research Scholars",
    "storage": "ICTS: Microsoft 365 account and storage policy",
    "mailbox": "ICTS: Mailbox storage limits in Microsoft 365",
    "hostel": "Hostel Related",
    "hostel join": "Hostel Related \u00b7 Procedure for conversion from Day scholar to Hosteller",
    "hostel items": "Hostel Related \u00b7 List of Essential items to be Brought to the hostel",
    "hostel rules": "Hostel Related \u00b7 Undertaking for Hostel Residents New",
    "hostel form": "Hostel Related \u00b7 Hostel Application Form",
    "home pass": "Hostel Related \u00b7 Declaration for home pass",
    "dress": "Dress Code for Students on Campus",
    "affairs": "Student Affairs & Welfare",
    "parents": "Guidelines for Parent Visit - Day Scholar Students",
    "vehicles": "Prohibition of Motorized Vehicle use inside the campus",
    "nss": "National Service Scheme",
    "ndl": "NDL Club",
    "guest": "Procedure for Booking of Transit Room at Annexe of Guest House at Coimbatore Campus",
    "nptel": "SWAYAM-NPTEL COURSES",
}

FEE = re.compile(r"\bfees?\b|\bcosts?\b|\bhow much\b|\bcharges?\b|\bprice\b|\bamount\b|\bpay(?:ment|ing)?\b|\brupees\b")
WHEN = re.compile(
    r"\blast dates?\b|\bdeadline\b|\bhow many days\b|\bhow long\b|\bby when\b|\btime limit\b|\bwithin\b|\bdates?\b"
    r"|\b(?:when|(?:at )?what times?) (?:is|are|was|will|do|does|did|can|could|should|must|to)\b|\btimings?\b"
    r"|\bvisiting hours\b"
)
WHO = re.compile(
    r"\bcontacts?\b|\bwhom?\b|\bphone\b|\bcall\b|\bnumbers?\b|\be-?mails?\b|\bmail id\b|\boffice\b|\bwhere\b"
    r"|\bwhich room\b"
)
FORM = re.compile(r"\bforms?\b")
ONLY_IN_FULL = re.compile(r"(?!)")  # For a sentence that only the whole list has.


@dataclass(frozen=True)
class Line:
    page: str
    printed: str  # What the page has to print, as a pattern.
    says: str  # The sentence, with {0} for the first group of what was found.
    on: re.Pattern[str] | None = None  # Asked for by these words. Then the other sentences are left out.
    verdict: str = ""  # "No" for a rule that forbids what "can I" asks for, "Yes" for what there is.
    must: str = ""  # The same for "do I have to".
    main: bool = False  # Part of the plain answer as well.
    about: re.Pattern[str] | None = None  # The one of several things it is about. Left out when another is named.
    every: bool = False  # One row for each place that prints it.


@dataclass(frozen=True)
class Guide:
    name: str
    asks: tuple[re.Pattern[str], ...]  # All of them have to be in the message.
    lines: tuple[Line, ...]
    or_asks: tuple[tuple[re.Pattern[str], ...], ...] = ()  # Other ways to ask for it.
    unless: re.Pattern[str] | None = None
    knows: frozenset[str] = frozenset()  # Words that only this guide understands.
    # What the pages leave open, for the words that ask for it.
    unsaid: tuple[tuple[re.Pattern[str], str], ...] = ()
    opening: str = ""
    steps: bool = False  # Its sentences follow each other, so they get numbers.
    urgent: bool = False  # What the pages leave open is said even when they can't be read.
    choices: tuple[str, ...] = ()


def patterns(*texts: str) -> tuple[re.Pattern[str], ...]:
    return tuple(re.compile(text) for text in texts)


def one(text: str) -> re.Pattern[str]:
    return re.compile(text)


def words(text: str) -> frozenset[str]:
    return frozenset(text.split())
