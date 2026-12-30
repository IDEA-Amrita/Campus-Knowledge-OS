"""A message with nothing but a topic, such as "clinic" or "wifi", and the question that stands behind it."""

import re

from app.services import place_service, question_parts

# The words, and what most readers want to know about them.
_TOPICS = tuple(
    (re.compile(names), question)
    for names, question in (
        (r"(?:central )?library", "library timings and where is the library"),
        (r"library rules?|rules (?:of|in) (?:the )?library", "library rules"),
        (r"(?:upcoming )?workshops?", "any workshops coming up"),
        (r"mess|food|hostel food|mess food", "mess menu today"),
        (
            r"clinic|hospital|medical(?: (?:cent(?:re|er)|room|help|aid))?|health cent(?:re|er)|dispensary|doctors?"
            r"|first aid",
            "where is the clinic and clinic number",
        ),
        (r"ambulance", "ambulance number"),
        (r"gym(?:nasium)?", "where is the gym and gym timings"),
        (r"(?:swimming )?pool|swimming", "where is the swimming pool and swimming pool timings"),
        (r"hostels?", "which hostels are there"),
        (r"curfew|in-? ?time|gate ?-?(?:time|timings?|pass)", "hostel gate time"),
        (r"wi-? ?fi|internet|network", "how to connect to wifi"),
        (r"(?:lost|missing) (?:my )?id(?:entity)? ?cards?", "i lost my id card"),
        (r"(?:new |student )?id(?:entity)? ?cards?", "where do i get my id card"),
        (r"quiz(?:zes)?|evals?|evaluations?|lab evals?|assignments?|submissions?", "upcoming evaluations for my class"),
        (r"credits?", "how many credits do i need"),
        (r"atms?", "where is the atm"),
        (r"xerox|photocop(?:y|ies)|print ?outs?|printing|print", "where is xerox"),
        (r"parking", "where can i park"),
        (r"minors?|minor (?:degree|programme|program)s?", "what is a minor and which minors are there"),
        (r"hall ?tickets?|admit cards?", "how to get hall ticket"),
        (r"sports?|games|grounds?|play ?grounds?", "sports facilities"),
        (r"cir|placements?(?: (?:cell|office|details))?", "where is cir and placement office number"),
        (r"wardens?", "who is the warden"),
        (r"security", "security number"),
        (r"(?:anti-? ?)?ragging", "anti ragging number"),
        (
            r"(?:tuition |college |semester |sem |course )?fees?(?: (?:payments?|structure))?|payments?",
            "how to pay the fees",
        ),
        (r"(?:exam |sem |semester )?results?", "how to see my results"),
        (r"aums", "how to login to aums"),
        (r"(?:cms )?password|cms", "how to reset my cms password"),
        (r"transcripts?|certificates?", "how to get a transcript"),
        (r"projects?", "projects in my curriculum"),
        (r"internships?", "internship in my curriculum"),
        (r"mac(?: (?:id|address))?", "how to register my mac address"),
        (r"vpn", "how to use the vpn"),
        (r"matlab", "how to get matlab"),
        (r"exam (?:hall|rules)", "exam hall rules"),
        (r"syllabus|portions?", "syllabus of my subjects"),
        (r"calculators?", "is calculator allowed in the exam hall"),
        (r"dress(?: ?code)?", "what is the dress code"),
        (r"outing|(?:out|home) ?-?pass", "outing rules for the hostel"),
        (r"complaints?|grievances?", "where can i complain"),
        (r"counsell?(?:ing|or)s?", "who can i talk to about stress"),
    )
)
# These are read as they are.
_CLEAR = re.compile(
    r"bona ?-?fides?(?: (?:certificates?|letter))?|transfer certificates?|tc|no ?-?dues?(?: certificate)?"
)
_A_DAY = re.compile(rf"(?:{question_parts.DAY.pattern}|{question_parts.DATE})")
_MARKS = re.compile(r"(\d{1,2}) ?marks?(?: (?:questions?|ones?))?")
_A_TERM = re.compile(r"sem(?:ester)? ?[1-8]|[1-8](?:st|nd|rd|th) sem(?:ester)?")
_SAYS_MORE = re.compile(
    r"\b(?:what|when|where|which|who|whom|how|why|is|are|am|do|does|did|can|could|will|should|open\w*|clos\w+|today|now"
    r"|tomorrow|get|go|going|reach|find|lost|numbers?|phone|contact|mail|email|time|timings?|hours|far|near\w*|to|from"
    r"|there|need|want|give|show|help|pay|apply|join|visit\w*|free|book\w*|rules?|fees?)\b"
)
_AROUND = re.compile(r"^(?:the|my|our|about|college|campus|any|on|for) | (?:please|pls|info|information|details?)$")


def meant(message: str) -> str | None:
    """The question behind "library" or "ab1". None when the message says more than that, or something else."""
    text = " ".join(re.sub(r"[?!.,]", " ", message.lower()).split())
    while (shorter := _AROUND.sub("", text)) != text:
        text = shorter
    if not text or len(text.split()) > 5 or _CLEAR.fullmatch(text):
        return None
    if question := next((question for names, question in _TOPICS if names.fullmatch(text)), None):
        return question
    if _A_DAY.fullmatch(text):
        return f"what do i have {'on ' if re.search(r'day$|[0-9]', text) and 'to' not in text[:2] else ''}{text}"
    if _A_TERM.fullmatch(text):
        return f"subjects of {text}"
    if marks := _MARKS.fullmatch(text):
        return f"{marks[1]} mark questions"
    said = place_service.read(text)
    if not said.places or said.left or said.room or any(place.kind == "canteen" for place, _ in said.places):
        return None
    if _SAYS_MORE.search(text):
        return None  # "Library closes when" and "clinic number" ask for something else than the way.
    return f"where is {text}"
