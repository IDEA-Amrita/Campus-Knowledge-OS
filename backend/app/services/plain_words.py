"""Shorthand and common slips of the keyboard, written out, so that every lookup reads the same words.

Only the lookups that read the records see the result. A language model gets the message as it was typed.
"""

import re
from datetime import datetime, time, timedelta
from difflib import get_close_matches

from app.processing.common import text_dates
from app.services import local_words

_SHORT = {
    "the": "teh hte ghe tge tje thw rhe yhe hthe tthe",
    "and": "adn nad anf andd",
    "from": "frm frim fron",
    "should": "shd shud shuld shoud shld sould",
    "could": "cud cld culd",
    "would": "wud wuld",
    "with": "wth wiht",
    "after": "aftr aftre afetr afte",
    "books": "bks",
    "allowed": "alowed allwed alllowed allowd",
    "important": "importnt imprtant imporant importent imporatant",
    "this": "ths tis thsi",
    "that": "tht taht dat",
    "can": "cna",
    "class": "cls clas classs",
    "time": "tym tiem tme",
    "number": "nmbr numbr",
    "tomorrow": "tmrw tmr tmw tmrow tomo tomm tomorow tommorow tommorrow tomorrrow tommarow tomrw 2moro 2mrw tmro",
    "today": "tdy tday toda todayy 2day todat",
    "yesterday": "yday yesterdy ystrday",
    "what": "wat wht whta wot waht",
    "advisor": "adviser advicer advisr advisior adviosr advizor",
    "what is": "whats wats what's wat's whatz wahts whast whts wahst",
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
    "give me": "gimme gimmi gimmie",
    "let me": "lemme",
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
    "teaches": "teachs teches teachess",
    "between": "btwn betwn betwen beetween b/w",
    "difference": "diffrence diference differnce diffrnce diffrance",
    "monday": "munday",
    "tuesday": "tusday teusday",
    "wednesday": "wensday wednsday wedensday wednesda",
    "thursday": "thrusday thurday thusday",
    "saturday": "saterday satuday satarday",
    "january": "januray janaury",
    "february": "febuary feburary februrary",
}
WRITTEN = {short: full for full, shorts in _SHORT.items() for short in shorts.split()}
_ANY = re.compile(
    r"(?<![\w'-])(" + "|".join(sorted(map(re.escape, WRITTEN), key=len, reverse=True)) + r")(?![\w-]|'(?!s\b))"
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
_CAN = (re.compile(r"\bcn (?=(?:i|we|u|you)\b)"), "can ")  # "Cn" alone is Computer Networks.
_SHORT_DAYS = {"mon": "monday", "tue": "tuesday", "tues": "tuesday", "wed": "wednesday", "weds": "wednesday"}
_SHORT_DAYS |= {"thu": "thursday", "thur": "thursday", "thurs": "thursday", "fri": "friday", "sat": "saturday"}
_SHORT_DAYS |= {"sun": "sunday"}
# "Sun" and "sat" are words as well, so only where nothing but a day fits.
_SHORT_DAY = re.compile(
    rf"(?:^(?:(?:and|for|ok|then|what about|how about) )*|\b(?:on|this|next|coming|every|till|until|by) )"
    rf"(?P<day>{'|'.join(_SHORT_DAYS)})(?=$|[ ?.!,]*$| (?:morning|afternoon|evening|class|timetable|menu|lunch"
    rf"|dinner)\b)"
)
_BLOCKS = r"(?:the )?(?:ab ?[1-4]\b|asb\b|academic|block|(?:ground|first|second|third|top) floor)"
_IN_CONTEXT = (
    _CAN,
    (re.compile(r"\bcontact (?:details?|info(?:rmation)?)\b"), "contact"),
    (
        re.compile(
            r"\b(?:any|the) (?:other|more) "
            r"(?=(?:holidays?|events?|workshops?|hackathons?|quiz(?:zes)?|tests?|exams?)\b)"
        ),
        "any ",
    ),
    # "Cse sem 6 c" is "cse c sem 6".
    (re.compile(r"\b([a-z]{3}) ((?:sem(?:ester)? ?|s)[1-8]) ([a-h])\b(?! (?:grade|sec))"), r"\1 \3 \2"),
    (re.compile(r"\b(?:fr|forr|foor)\b(?= [a-z0-9])|(?<!and )(?<!to )\bfro\b(?= [a-z0-9])"), "for"),
    (
        re.compile(r"\bimp\b(?=.*\b(?:topics?|questions?|units?|chapters?|portions?|concepts?|dates?|notes?)\b)"),
        "important",
    ),
    (re.compile(r"^ans(?= (?:the |my |this |that |these |it\b|all\b|\d|first|second|third|fourth|last|q))"), "answer"),
    (re.compile(r"\b(\d{1,2}) ?hrs?\b"), r"\1 hours"),
    (
        re.compile(
            r"^who(?:'s| is) (?:my|our|the) (first|second|third|fourth|next|last) (class|period"
            r"|hour)(?:'?s)? (?:teacher|faculty|sir|mam)\b"
        ),
        r"who takes my \1 \2",
    ),
    (re.compile(r"^there (?!is\b|are\b|was\b|were\b|will\b|should\b)(?=[a-z]+ )"), "is there "),
    (
        re.compile(
            r"^(how many (?!.*\b(?:is|are|was|were|will)\b)[\w ]{2,40}?) there(?= (?:in|on|for|at|from|of)\b|$)"
        ),
        r"\1 are there",
    ),
    (
        re.compile(
            r"^(?:how is |how does |what is |show |plan )?my day (?:look )?(?:for )?(?=(?:today|tomorrow"
            r"|day after tomorrow|on|this"
            r"|next|(?:sun|mon|tues|wednes|thurs|fri|satur)day)\b)"
        ),
        "what do i have ",
    ),
    (re.compile(r"^(\d{1,2}) ?marks? (?=(?:for|of|from|in) )(?!of (?:attendance|attend))"), r"\1 mark questions "),
    (re.compile(r"\b(\d{1,2}) ?mins?\b"), r"\1 minutes"),
    (
        re.compile(r"\b((?:most )?(?:repeated|frequently asked)|most (?:asked|important)) (?=(?:of|in|from|for) )"),
        r"\1 questions ",
    ),
    # "Is there any free class now" wants a room to sit in, "do i have a free class" doesn't.
    (
        re.compile(
            r"^(?:(?:is|are) there )?(?:any |a )?(?:free|empty|vacant) class(?:es)?(?= (?:right )?(?:now|nearby"
            r"|available)$)"
        ),
        "free classrooms",
    ),
    (re.compile(rf"\b(?:free|empty|vacant) class(?:es)?\b(?=.*\b(?:in|at|near|on) {_BLOCKS})"), "free classrooms"),
    (re.compile(r"\blat (?=(?:sem(?:ester)?|year|week|class|bus|shuttle|date|day|working|month)\b)"), "last "),
    (re.compile(r"\b(which|what|free|empty|class|any) rom(s?)\b(?! memory| chip)"), r"\1 room\2"),
    (re.compile(r"^lst (?=(?:all|the|of|me|out|every|college)\b)"), "list "),
    (re.compile(r"\blst (?=(?:sem(?:ester)?|year|week|class|bus|shuttle|date|day|working|month)\b)"), "last "),
    (re.compile(r"\bhow (?:may|man|mani|mane|maney|amny|mnay|manh|mny|mamy|manu)\b"), "how many"),
    (re.compile(r"\b(is|are|was) (?:three|ther|thre|theer|their) (a|an|any|no)\b"), r"\1 there \2"),
    (re.compile(r"^(is|are|was|were|will) (?:tere|ther|thre|theer|tehre|thier|hter) "), r"\1 there "),
    (re.compile(r"^(when|where|what time|how|what|which \w+|who) (?:des|dos|deos|dose|doe|doea) "), r"\1 does "),
    (re.compile(r"^(?:dose|deos|doe) "), "does "),
    (re.compile(r"\bhw(?= (?:to|do|does|can|many|much|is|are|long|far|was|will)\b)"), "how"),
    (re.compile(r"(?<=\b(?:we|do|to) )hv\b|(?<=\bi )hv\b|(?<=\b(?:you|can) )hv\b"), "have"),
    (re.compile(r"\br (?=(?:you|we|there|the|they|my|our)\b)"), "are "),
    (re.compile(r"\b(what|when|where|who|how|which|these|they|we|you) r (?=[a-z])"), r"\1 are "),
    (re.compile(r"\bdiff\b(?= (?:between|of|in)\b)"), "difference"),
    (re.compile(r"(?<=[a-z?] )nd(?= [a-z])"), "and"),
    (re.compile(r"\btt\b(?!.*\b(?:court|room|table|board|bat|club|play)\b)(?<!play tt)"), "timetable"),
    # "Hod of eee's number" and "the email of cse a's advisor".
    (
        re.compile(
            r"\b(hods?|heads?|deans?|chair(?:person|man)|advis[eo]rs?|faculty|teacher|sir|mam)"
            r" of ([\w ]{2,25}?)'?s"
            r" (numbers?|phone|contact|extension|e?-?mails?|cabin|office|room|name)\b"
        ),
        r"\3 of \2 \1",
    ),
    # "What is the name of my os sir".
    (
        re.compile(
            r"^(?:(?:what|who)(?:'s| is)? )?(?:the )?names? of (?=(?:(?:my|our|the) )?[\w &]{2,40}?"
            r" (?:sir|mam|madam|ma'am|teacher|faculty|prof(?:essor)?)\b)"
        ),
        "who is ",
    ),
    (
        re.compile(
            r"^(?:(?:what|who)(?:'s| is)? )?(?:the )?names? of (?:the |my |our )?(sir|mam|madam|teacher|faculty) "
            r"(?=(?:of|for|who|teaching|taking|handling)\b)"
        ),
        r"who is the \1 ",
    ),
    # "Class after my next class" and "what do i have after the next one".
    (
        re.compile(
            r"^(?:(?:and|so|ok) )?(?:(?:what|which)(?:'s| is| do (?:i|we) have)? )?(?:the |my |our )?"
            r"(?:class |lecture |period |one |hour )?"
            r"(?:(?:that )?(?:is |comes )?after (?:the |my |our |that )?|next to (?:the )?)next"
            r"(?: (?:class|one|lecture|period|hour))?[ ?.!]*$"
        ),
        "what is my class after the next class",
    ),
)
# "Hey", "bro" and "I'm asking when the break ends": the question comes after them.
_ASKING_WORD = (
    r"(?=(?:when|what|which|where|who|whom|whose|how|why|is|are|am|do|does|did|can|could|will|would|should|has|have"
    r"|had|was|were|show|list|give|find|any|compare|explain|teach)\b)"
)
_CALL = (
    r"(?:h+e+y+|hi+|hai+|hell?o+|hlo+|yo+|bro+|bruh|dude|guys|buddy|pls+|plz+|please|kindly|good (?:morning|evening))"
)
_PAUSE = (
    r"(?:ok+|okay|okey|so|well|actually|sir|mam|ma'?am|madam|anna|chetta|chechi|machan?|machi|macha|da|dei|wait+|no+"
    r"|nah|nope|again|u+m+|h+m+|oh+|ah+|yes|yeah|listen|see)"
)
_INTRODUCED = (
    r"(?:(?:i'?m|i am|i was|im|we are|we're) (?:just |only )?(?:asking|wondering|curious)(?: (?:you|about|that|like"
    r"|if))*"
    r"|i (?:just |only |have )?(?:asked|meant|mean|said)(?: (?:you|that|like))*"
    r"|(?:what|all) (?:i|we) (?:asked|meant|mean|am asking|want(?:ed)?(?: to (?:know|ask))?)(?: (?:is|was))?(?: that)?"
    r"|(?:i (?:have|had|got) (?:a|one|another) |a |one |another |my |quick |small )+(?:small |quick )?"
    r"(?:question|doubt|query)(?: (?:is|was))?(?: that)?"
    r"|(?:i|we) (?:just |only |really )?(?:want(?:ed)?|need(?:ed)?|would like|'?d like|wish|have) to (?:know|ask"
    r"|find out)"
    r"(?: (?:about|that))?|i wonder|wondering|(?:just )?curious"
    r"|(?:can|could|will|would) (?:you|u|anyone|someone) (?:please |pls |just |also )?(?:tell|say|let)(?: me| us)?"
    r"(?: know)?(?: please| pls)?"
    r"|(?:please |pls |just |also )*(?:tell|let|say)(?: me| us)?(?: know)?(?: please| pls)?"
    r"|(?:do|does) (?:you|u|anyone|anybody|any one|someone) know|any ?(?:one|body) knows?|any idea(?: about| on)?)"
)
_CALLED = re.compile(rf"^(?:{_CALL}[ ,.!-]+)+(?=\w)", re.I)
_LEAD_IN = re.compile(rf"^(?:(?:{_CALL}|{_PAUSE}|{_INTRODUCED})[ ,:.!-]+)+{_ASKING_WORD}", re.I)
_ONLY_CALLS = re.compile(rf"(?:(?:{_CALL}|{_PAUSE}|there|all|everyone|how are you|how r u)[ ,.!?]*)+", re.I)
_LEAD_OUT = re.compile(
    r"[ ,.]+(?:bro+|bruh|dude|yaar|asap|thanks(?: a lot| in advance)?|thank you|thanku|thx|ty|please|pls+|plz+|guys)"
    r"(?=[ .!?]*$)",
    re.I,
)
# "Tell me if tomorrow is a holiday" is "is tomorrow a holiday".
_WHETHER = re.compile(
    rf"^(?:{_INTRODUCED}|check|find out|(?:i am|i'?m|im) not sure)[ ,]+(?:if|whether) (?P<what>[^,?]+?)"
    r" (?P<verb>is|are|was|were|can|will|should|must) (?P<rest>[^?]+?)[ ?.!]*$",
    re.I,
)
_BRO = re.compile(r"(?<=\w)[ ,]+(?:bro+|bruh|dude)\b(?=[ ,])", re.I)
# "Form ab1 to ab3" has two letters swapped.
_FORM = re.compile(r"\bform (?=(?:the |my |our )?[a-z0-9 ]{2,25} to\b)(?!\w+ to (?:be|fill|submit|get|apply))")
# "My os lab is on thursday right?" is "is my os lab on thursday".
_TAGGED = re.compile(
    r"^(?:(?:so|ok|okay|hey|hi|bro|but|then|and) )*"
    r"(?P<what>(?!(?:is|are|was|were|do|does|did|has|have|had|can|could|will|would|should|what|which|when|where|who"
    r"|whom|whose|why|how|any|show|give|list|tell|find|get|explain|if|please)\b)[^,?!.]+?)"
    r" (?P<verb>is|are|was|were|has|have|had|will|can) (?P<rest>[^?!]+?)[ ,]+"
    r"(?:right|correct|no|na|true|yes|isn't it|isnt it|aren't they|is it|alle)[ ?!.]*$"
)
_ASKED_AS = {"has": "does", "have": "do", "had": "did"}
_ORDINALS = dict(
    zip(
        "first second third fourth fifth sixth seventh eighth".split(),
        "1st 2nd 3rd 4th 5th 6th 7th 8th".split(),
        strict=True,
    )
)
_ORDINAL = re.compile(rf"\b({'|'.join(_ORDINALS)})(?=[ -]sem(?:ester)?\b)")
_NAMED_DAY = re.compile(r"\b(today|tomorrow|yesterday|tonight)'?s\b|\b((?:sun|mon|tues|wednes|thurs|fri|satur)day)'s\b")


_DATA_SCIENCE = re.compile(r"\b(?:daya|days|datta|dat|dta|daat|dataa|dara|dsta) sci[a-z]*\b", re.IGNORECASE)


# "Does he have any class? we were not talking about cse g" and "i didn't ask about the mess, when is os".
_NOT_ABOUT = (
    r"(?:(?:i|we)(?:'?m|'?re| am| are| was| were)? |were |was )?"
    r"(?:not (?:talking|asking|speaking)|(?:didn'?t|did not) ask) (?:about|for) "
)
_NOT_ABOUT_THAT = re.compile(
    rf"(?<=\w)\s*[?.,!;]+\s*{_NOT_ABOUT}[^?.,!;]+[?.!]*$|^(?:no,? )?{_NOT_ABOUT}[^?.,!;]+[?.,!;]+\s*(?=\w)",
    re.IGNORECASE,
)


# "I'm going to the library now, is it open" asks whether the library is open.
_ON_THE_WAY = re.compile(
    r"^(?:i'?m|i am|we are|we'?re|i was|i want to|i will be|i'?ll be)? ?"
    r"(?:going|goin|heading|headed|walking|planning to go|about to go|on (?:my|the|our) way|go) (?:to|towards)"
    r" (?P<where>(?:the )?[\w' ]{2,30}?)(?P<when> (?:now|right now|today|tomorrow|tonight))?[ ,.;]+(?:so |but |and )?"
    r"(?P<asks>(?:is|will|does|when|till when|until when|how long|what time)\b[^,;]*?)\bit\b(?P<rest>[^,;]*)$",
    re.IGNORECASE,
)


_RIDE_THERE = re.compile(
    r"^(?:i'?m|i am|we are|we'?re|i want to|i have to|i need to)? ?(?:going|goin|heading|headed|go|get|reach)(?: to)?"
    r" (?P<where>(?:the )?[\w' ]{2,30}?)(?P<when> (?:now|right now|today|tomorrow))?[ ,.;]+(?:so |but |and )?"
    r"(?P<asks>(?:is there|are there|when is|when does|any|which|what)\b[^,;?]*?\b(?:shuttles?|bus(?:es)?)\b[^,;?]*?)"
    r"[ ?.!]*$",
    re.IGNORECASE,
)


# "Diff btw cse and aie". At the start, or before a question, it is "by the way".
_BTW = re.compile(
    r"(?<=\w )btw(?= (?!(?:what|when|where|who|how|is|are|can|do|does|i|we|the exam)\b)[\w.-]+(?: [\w.-]+){0,4}"
    r" (?:and|&|n|vs) \w)",
    re.IGNORECASE,
)


def opened(message: str) -> str:
    """The question without what is said around it. "Bro can u tell me when it leaves pls" is "when it leaves"."""
    text = _DATA_SCIENCE.sub("data science", " ".join(message.replace("\u2019", "'").split()))
    text = _BTW.sub("between", text)
    if _ONLY_CALLS.fullmatch(text):
        return message
    text = _NOT_ABOUT_THAT.sub("", _CALLED.sub("", _BRO.sub("", text)))
    while (shorter := _LEAD_IN.sub("", _LEAD_OUT.sub("", text))) != text:
        text = shorter
    if whether := _WHETHER.match(text):
        text = f"{whether['verb']} {whether['what']} {whether['rest']}"
    if way := _RIDE_THERE.match(text):
        to = "" if re.search(r"\bto\b", way["asks"]) else f" to {way['where']}"
        text = f"{way['asks']}{to}{way['when'] or ''}?"
    elif way := _ON_THE_WAY.match(text):
        when = way["when"] or ""
        text = f"{way['asks']}{way['where']}{way['rest'].rstrip(' ?.!')}{'' if when.strip() in way['rest'] else when}?"
    return text


# "Tomorrow class is there?", "mid sem when" and "where my class is": the words are there, only in another order.
_DAY = (
    r"(?:(?:on )?(?:today|tomorrow|tonight|(?:this |next )?(?:week|(?:sun|mon|tues|wednes|thurs|fri|satur)day)s?)"
    r"(?: (?:morning|afternoon|evening|night))?)"
)
_NO_QUESTION_YET = (
    r"(?!(?:what|when|where|which|who|whom|whose|why|how|is|are|am|was|were|do|does|did|can|could|will|would|should|has"
    r"|have|if|any|show|give|list|tell|find|explain|teach|compare)\b)"
)
_IS_THERE = re.compile(
    rf"^{_NO_QUESTION_YET}(?!(?:i|we|he|she|they|you|i'?m|we'?re)\b)(?:(?P<day>{_DAY}) )?"
    rf"(?P<what>[^,?!]{{2,50}}?) (?:is |are )?there(?P<rest>(?: [^,?!]*)?)[ ?!.]*$"
)
_ASKED_LAST = re.compile(
    rf"^{_NO_QUESTION_YET}(?P<what>[^,?!]{{2,50}}?)(?P<verb> (?:is|are|starts?|begins?|ends?|opens?|closes?|comes?"
    rf"|leaves?))?"
    r" (?:on |at )?(?P<asks>when|where|who|what|how much|how many|which day|what day|what time)(?: (?:is )?it)?[ ?!.]*$"
)
_VERB = re.compile(
    r"\b(?:is|are|was|were|am|do|does|did|can|could|will|would|should|has|have|be|been|goes?|get|gets|find|held|to"
    r"|happens?|located|conducted|starts?|begins?|ends?|opens?|closes?|comes?|leaves?|teach(?:es)?|takes?)\b"
)
_WHERE = re.compile(r"^(?P<asks>where|who|when|what time) (?=(?:(?:the|my|our|your) )?[a-z0-9])(?!it\b|else\b|all\b)")
_I_CAN = re.compile(
    r"^(?P<asks>(?:how|where|when|what|why|which)(?: [\w-]+){0,2}?) (?P<who>i|we|students) (?P<can>can|could|should"
    r"|must|will)\b"
)
_I_DO = re.compile(
    r"^(?P<asks>(?:how|where|when|what|why|which)"
    r"(?: (?!(?:can|could|should|must|will|would|may|might|shall|do|does|did|to|if)\b)[\w-]+){0,2}?)"
    r" (?P<who>i|we|students) "
    r"(?=(?:get|go|have|need|apply|pay|find|contact|reach|meet|know|connect|submit|take|attend|use|book|buy|see|check"
    r"|register|reset|change|eat|print|sit|study|learn|write|prepare|join|cancel|drop|return|renew|report|call|mail)\b)"
)
_VERB_LAST = re.compile(
    r"^(?P<asks>where|who|what|when|which [\w-]+) (?P<what>(?:my|our|the|this|that) [^,?!]+?) (?P<verb>is|are)[ ?!.]*$"
)
_OR_NOT = re.compile(r"(?:,? or (?:not|no|what)| ah| aa+h?| uh)(?=[ ?!.]*$)")


_TILL_WHEN = re.compile(
    rf"^{_NO_QUESTION_YET}(?!.* and )(?P<what>[^,?!]{{2,40}}?)(?: is| are)?(?: open(?:s|ed)?| runs?)?"
    r" (?:up ?to|until|till) (?:when|what time)"
    r"(?: is it)?(?: open)?[ ?!.]*$"
)
_A_DATE = rf"(?:\d{{1,2}}(?:st|nd|rd|th)? (?:of )?{text_dates.MONTH}|{text_dates.MONTH} \d{{1,2}}(?:st|nd|rd|th)?)"
_DAY_IS = re.compile(rf"^(?P<day>{_DAY}|{_A_DATE}) (?:is )?(?:a )?(?P<what>working|holiday|off|leave)(?: day)?[ ?!.]*$")
_WORKING_ON = re.compile(rf"^working (?:on )?(?P<day>{_A_DATE})[ ?!.]*$")
_AFTER_THIS = re.compile(
    r"^(?:and )?(?:next|after (?:this|that)) (?:what|which) (?P<what>class|lecture|period)\b[ ?!.]*$"
)


def _mended(text: str) -> str:
    text = re.sub(r"\bup ?to (?:what time|when)\b", "till when", _OR_NOT.sub("", text))
    text = _SHORT_DAY.sub(lambda found: found[0][: -len(found["day"])] + _SHORT_DAYS[found["day"]], text)
    if re.match(r"(?:from|till|until|since|to|at|in|for|by) (?:where|when)\b", text):
        return text
    text = _AFTER_THIS.sub(r"what is my next \g<what>", text)
    if found := _TILL_WHEN.match(text):
        return f"till when is {found['what']} open"
    if found := _WORKING_ON.match(text):
        return f"is {found['day']} a working day"
    if found := _DAY_IS.match(text):
        return f"is {found['day']} {'a working day' if found['what'] == 'working' else found['what']}"
    if len(text.split()) > 14:
        return text
    if found := _IS_THERE.match(text):
        return " ".join(f"is there {found['what']} {found['day'] or ''} {found['rest']}".split())
    if found := _ASKED_LAST.match(text):
        verb = (found["verb"] or " is").strip()
        if verb in ("is", "are"):
            return f"{found['asks']} {verb} {found['what']}"
        return f"{found['asks']} does {found['what']} {verb.removesuffix('s')}"
    if found := _VERB_LAST.match(text):
        return f"{found['asks']} {found['verb']} {found['what']}"
    text = _I_CAN.sub(r"\g<asks> \g<can> \g<who>", text)
    text = _I_DO.sub(r"\g<asks> do \g<who> ", text)
    text = re.sub(r"^what time it\b", "what time is it", text)
    return _WHERE.sub(r"\g<asks> is ", text) if _WHERE.match(text) and not _VERB.search(text) else text


_FROM_NOW = re.compile(
    r"\b(?:after|in|within) (?P<count>\d{1,2}|an?|one|two|three|half an) (?P<unit>hours?|minutes?)(?: from now"
    r"| time)?\b"
    r"(?! (?:of|before|class|lab|exam|paper|slot))"
    r"|\b(?P<later>\d{1,2}|an?|one|two|half an) (?P<later_unit>hours?|minutes?) (?:later|from now)\b"
)
_COUNTS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "half an": 0.5}


def from_now(text: str, now: datetime) -> str:
    """ "Free classrooms after 1 hour" at 14:10 is "free classrooms at 15:10"."""

    def clock(found: re.Match[str]) -> str:
        count, unit = found["count"] or found["later"], found["unit"] or found["later_unit"]
        minutes = (_COUNTS.get(count) or int(count)) * (60 if unit.startswith("hour") else 1)
        then = now + timedelta(minutes=minutes)
        said = f"{then.hour % 12 or 12}:{then:%M} am" if then.hour < 8 else f"{then:%H:%M}"
        return f"at {said}" if then.date() == now.date() else found[0]

    return _FROM_NOW.sub(clock, text)


_CLOCK = r"\d{1,2}(?:[:.]\d{2})?(?: ?[ap]\.?m\b\.?)?"
_OF_THE_WEEK = re.compile(
    r"\b(?:free|busy|available|class(?:es)?|labs?|rooms?|halls?|lectures?|periods?|occupied|empty|vacant|gaps?"
    r"|time ?tables?|schedule)\b"
)
_NO_CLOCK = (
    r"(?! ?(?:hours?|hrs?|min\w*|days?|weeks?|months?|class\w*|periods?|slots?|labs?|marks?|credits?|years?|sem\w*"
    r"|(?:st|nd|rd|th)\b|jan\w*|feb\w*|mar\w*|apr\w*|may|june?|july?|aug\w*|sep\w*|oct\w*|nov\w*|dec\w*))"
)
_SPAN = re.compile(
    rf"(?<!\bsem )(?<!\bunit )(?<!\bunits )(?<!\bslot )(?<!\bslots )(?<!\bsemester )(?<!\bmodule )(?<![\w:./-])"
    rf"(?:(?P<how>between|btw|from|at) )?(?P<starts>{_CLOCK}) ?(?P<link>-|to|and|n|&|till|until) ?(?P<ends>{_CLOCK})"
    rf"(?![\w:/-]|\.\d){_NO_CLOCK}"
)
_TILL = re.compile(rf"\b(?:till|until|up ?to) (?={_CLOCK}(?![\w:]){_NO_CLOCK})")
_FROM = re.compile(rf"\bfrom (?={_CLOCK}(?![\w:]){_NO_CLOCK})")
# "Tomorrow 2pm" and "monday 14:00".
_BARE_CLOCK = re.compile(
    r"(?<![\w:.-])(?:(?P<word>\S+) )?"
    r"(?P<clock>(?:1[0-2]|0?[1-9])(?:[:.]\d\d)? ?[ap]\.?m\b|(?:[01]?\d|2[0-3]):[0-5]\d\b)"
    r"(?! ?(?:-|to|till|until)\b)"
)
_BEFORE_A_CLOCK = frozenset(
    "at to by or is the and for till from after until before between around about since than upto my a an - of".split()
)


# "Is it open at 7 pm", "till 20:00" and "after 5 on friday". "After 5 books" names no time.
_AT_A_TIME = re.compile(
    rf"\b(?P<how>at|by|around|after|before|till|until|from|past) (?P<clock>{_CLOCK})(?![\w:]){_NO_CLOCK}"
    r"(?:(?<=m)|(?<=m\.)|(?<=[:.]\d\d)|(?=\W*$| (?:o'?clock|on|in|today|tomorrow|tonight|yesterday|this|next|the|for"
    r"|and|or|if|is|are|then|also|too|please|to|till|until|(?:mon|tue|wed|thu|fri|sat|sun)\w*)\b))(?: ?o'?clock\b)?"
)


def clock_in(text: str) -> tuple[str, time] | None:
    """The time of day that a plain message names, with the word before it."""
    found = _AT_A_TIME.search(text)
    numbers = [int(number) for number in re.findall(r"\d+", found["clock"])] if found else []
    if not found or numbers[0] > 23 or max(numbers[1:], default=0) > 59:
        return None
    minute = _minute(found["clock"], _half(found["clock"]))
    return found["how"], time(minute // 60 % 24, minute % 60)


def without_clock(text: str) -> str:
    return " ".join(_AT_A_TIME.sub(" ", text).split())


def _half(clock: str) -> str:
    return next(iter(re.findall(r"[ap]", clock)), "")


def _minute(clock: str, half: str) -> int:
    """The minute of the day. Classes run from 8 to 18:15, so a 2 without more is in the afternoon."""
    hour, _, minutes = re.sub(r"[^\d:.]", "", clock).strip(".").replace(".", ":").partition(":")
    number = int(hour)
    if half and number <= 12:
        number = number % 12 + (12 if half == "p" else 0)
    elif number < 8:
        number += 12
    return number * 60 + int(minutes or 0)


def _limits(found: re.Match[str]) -> str:
    """ "Between 2 and 4" and "2-4 pm" are "after 14:00 before 16:00"."""
    first, last = found["starts"], found["ends"]
    if not (found["how"] or re.search(r"[:apm]", first + last)):
        return found[0]  # "Class 10 to 12" may be about the years of a school.
    if found["link"] in ("and", "n", "&") and found["how"] not in ("between", "btw"):
        return found[0]
    ends = _minute(last, _half(last))
    starts = _minute(first, _half(first))
    if not _half(first) and (alike := _minute(first, _half(last))) < ends:
        starts = alike  # "8 to 10 pm" starts at 8 in the evening, and "10 to 2 pm" before noon.
    if not starts < ends <= 24 * 60:
        return found[0]
    return f"after {starts // 60:02}:{starts % 60:02} before {ends // 60:02}:{ends % 60:02}"


def _timed(text: str) -> str:
    if _OF_THE_WEEK.search(text):
        text = _FROM.sub("after ", _TILL.sub("before ", _SPAN.sub(_limits, text)))

    def dated(found: re.Match[str]) -> str:
        word = found["word"]
        return found[0] if word in _BEFORE_A_CLOCK else f"{word} at {found['clock']}" if word else f"at {found[0]}"

    return _BARE_CLOCK.sub(dated, text)


def plain(message: str) -> str:
    """ "wats tmrw's timtable??" is "what is tomorrow timetable??"."""
    text = " ".join(message.lower().replace("\u2019", "'").replace("\u2018", "'").split())
    if local := local_words.clauses(text):
        text = " and ".join(local)
    text = _ANY.sub(lambda found: WRITTEN[found[1]], text)
    text = _FORM.sub("from ", text) if re.search(r"\b(?:shuttle|bus|walk|way|far|distance|go|ab ?\d)\b", text) else text
    for short, written in _IN_CONTEXT:
        text = short.sub(written, text)
    text = _mended(_NAMED_DAY.sub(lambda found: found[1] or found[2], text))
    text = _timed(_ORDINAL.sub(lambda found: _ORDINALS[found[1]], text))
    if len(text.split()) <= 15 and (told := _TAGGED.match(text)):
        verb = told["verb"]
        text = (
            f"{_ASKED_AS[verb]} {told['what']} have {told['rest']}"
            if verb in _ASKED_AS
            else f"{verb} {told['what']} {told['rest']}"
        )
    return re.sub(r"[a-z]{8,}", _spelt, text)


def _spelt(found: re.Match[str]) -> str:
    word = found[0]
    near = [] if word in _SPELT_RIGHT else get_close_matches(word, _LONG, 1, 0.89)
    return near[0] if near else word
