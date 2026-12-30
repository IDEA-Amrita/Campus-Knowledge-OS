"""Shorthand and common slips of the keyboard, written out, so that every lookup reads the same words.

Only the lookups that read the records see the result. A language model gets the message as it was typed.
"""

import re
from difflib import get_close_matches

_SHORT = {
    "tomorrow": "tmrw tmr tmw tmrow tomo tomm tomorow tommorow tommorrow tomorrrow tommarow tomrw 2moro 2mrw tmro",
    "today": "tdy tday toda todayy 2day todat",
    "yesterday": "yday yesterdy ystrday",
    "what": "wat wht whta wot waht",
    "what is": "whats wats what's wat's whatz",
    "what are": "what're",
    "when": "wen whn whem",
    "when is": "whens when's wens",
    "where": "wer whr wher whre",
    "where is": "wheres where's wers",
    "who is": "whos who's",
    "which": "wich whch wch whic",
    "how": "hou",
    "how many": "howmany",
    "how much": "howmuch",
    "about": "abt abot abut",
    "please": "pls plz plss plzz plez pleas",
    "you": "u",
    "your": "ur",
    "want": "wnt wanna",
    "there": "thr ther",
    "next": "nxt nex",
    "have": "hav",
    "before": "b4 befor",
    "question": "qn qstn questn quesion queston",
    "questions": "qns qstns ques quesions questons questins",
    "syllabus": "sylabus syllabous silabus sylabbus syllubus syllabys syllbus sylllabus slybus syllabu",
    "timetable": "timtable timetabel timetabl timetble timetabe tymtable ttable time-table timetables",
    "semester": "semster semister semister sememster semestr semster semesters",
    "attendance": "attendence attandance attendnce attendace atendance attendanc",
    "faculty": "facutly faculity falculty facuty faculy facluty",
    "library": "libary libarary liberary librery libray lib",
    "canteen": "cantene cantin canten canteeen kanteen",
    "hostel": "hostal hostle hostl",
    "shuttle": "shuttel shutle shuttl",
    "calendar": "calender calander calandar calendr",
    "holiday": "holidy holyday hoilday holday holliday",
    "holidays": "holidys holydays hoildays holdays hollidays",
    "exams": "exms examz xams",
    "exam": "exm xam",
    "credits": "credts credis creditts",
    "elective": "electve electvie elctive",
    "electives": "electves electvies elctives",
    "assignment": "assignmnt asignment assigment assignement",
    "assignments": "asignments assigments assignements",
    "schedule": "schdule shedule schedual scheduel",
    "professor": "proffesor profesor proffessor",
    "prerequisites": "prerequisits prerequisities prerequsites prerequistes prereqs",
    "registration": "registraion regestration registeration",
    "certificate": "certficate certifcate cirtificate",
    "breakfast": "brkfast breakfst brekfast",
    "dinner": "diner dinnr",
    "address": "adress",
    "monday": "munday",
    "tuesday": "tusday teusday",
    "wednesday": "wensday wednsday wedensday wednesda",
    "thursday": "thrusday thurday thusday",
    "saturday": "saterday satuday satarday",
    "january": "januray janaury",
    "february": "febuary feburary februrary",
}
_WRITTEN = {short: full for full, shorts in _SHORT.items() for short in shorts.split()}
_ANY = re.compile(
    r"(?<![\w'-])(" + "|".join(sorted(map(re.escape, _WRITTEN), key=len, reverse=True)) + r")(?![\w-]|'(?!s\b))"
)
# Long words that are easy to mistype and look like nothing else a student writes.
_LONG = (
    "syllabus timetable attendance evaluation prerequisites assignment assignments supplementary certificate "
    "scholarship placement placements revaluation registration photocopy calendar holidays semester laboratory "
    "examination examinations convocation"
).split()
_SPELT_RIGHT = {
    *_LONG,
    *"evaluations evaluating valuation prerequisite certificates scholarships registrations calendars".split(),
    *"replacement replacements reassignment reevaluation reregistration".split(),
}
# "HW lab", "high voltage (hv)" and "tt court" are real names, so these depend on the words around them.
_IN_CONTEXT = (
    (re.compile(r"\bhw(?= (?:to|do|does|can|many|much|is|are|long|far|was|will)\b)"), "how"),
    (re.compile(r"(?<=\b(?:we|do|to) )hv\b|(?<=\bi )hv\b|(?<=\b(?:you|can) )hv\b"), "have"),
    (re.compile(r"\br (?=(?:you|we|there|the|they)\b)"), "are "),
    (re.compile(r"\btt\b(?!.*\b(?:court|room|table|board|bat|club|play)\b)(?<!play tt)"), "timetable"),
)
_ORDINALS = dict(
    zip(
        "first second third fourth fifth sixth seventh eighth".split(),
        "1st 2nd 3rd 4th 5th 6th 7th 8th".split(),
        strict=True,
    )
)
_ORDINAL = re.compile(rf"\b({'|'.join(_ORDINALS)})(?=[ -]sem(?:ester)?\b)")
_NAMED_DAY = re.compile(r"\b(today|tomorrow|yesterday|tonight)'?s\b|\b((?:sun|mon|tues|wednes|thurs|fri|satur)day)'s\b")


def plain(message: str) -> str:
    """ "wats tmrw's timtable??" is "what is tomorrow timetable??"."""
    text = " ".join(message.lower().replace("\u2019", "'").replace("\u2018", "'").split())
    text = _ANY.sub(lambda found: _WRITTEN[found[1]], text)
    for short, written in _IN_CONTEXT:
        text = short.sub(written, text)
    text = _NAMED_DAY.sub(lambda found: found[1] or found[2], text)
    text = _ORDINAL.sub(lambda found: _ORDINALS[found[1]], text)
    return re.sub(r"[a-z]{8,}", _spelt, text)


def _spelt(found: re.Match[str]) -> str:
    word = found[0]
    near = [] if word in _SPELT_RIGHT else get_close_matches(word, _LONG, 1, 0.89)
    return near[0] if near else word
