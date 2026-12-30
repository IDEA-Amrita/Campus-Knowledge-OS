"""Guides to the exam cell: revaluation, admit cards, the exam hall, certificates and how to pay for them."""

from app.services.guides import FEE, FORM, ONLY_IN_FULL, WHEN, WHO, Guide, Line, one, patterns, words

_EXAM = (
    r"\b(?:exams?|examinations?|(?:mid|end) ?-?(?:sem(?:ester)?s?|terms?)|midsems?|midterms?|endsems?|periodicals?)\b"
)
_LOST = (
    r"\b(?:lost|lose|losing|loss|missing|misplaced|forgot(?:ten)?|forget|stolen|damaged|torn|left|duplicates?|without"
    r"|don't have|not (?:have|having|with))\b"
)
_CERTIFICATE = r"\b(?:certificates?|grade ?-?(?:sheets?|cards?)|mark ?-?(?:sheets?|lists?|cards?)|transcripts?)\b"
_DEGREE = one(r"\bdegree\b")
_TRANSCRIPT = one(r"\btranscripts?\b|\bconsolidated\b")
_GRADE_SHEET = one(r"(?<!consolidated )\bgrade ?-?(?:sheets?|cards?)\b|\bmark ?-?(?:sheets?|lists?|cards?)\b")
_EXAM_OFFICE = Line(
    "contacts",
    r"Dy\. Controller.s Office : \+91-(\d+)-(\d+) Professor",
    "Exam office: 0{0} {1}, room W-201 in Academic Block 1.",
    WHO,
)
_BY_MAIL = Line(
    "steps",
    r"Student can send a request to (certificate@\S+) or approach the Office of Deputy Controller of Examinations"
    r" \(Room Number (W- ?201), Academic Block I\)",
    "Write to {0}, or go to the exam office, room W-201 in Academic Block 1.",
)

EXAM_CELL = (
    Guide(
        "revaluation",
        patterns(r"\bre-? ?(?:valuation|evaluation|totall?ing|check(?:ing)?)\b|\breval\b"),
        (
            Line(
                "steps",
                r"Revaluation is applicable only for the theory courses",
                "Only **theory courses** can be revalued.",
            ),
            Line(
                "forms",
                r"Application Forms Revaluation",
                "Take the revaluation form from the exam cell's forms page and fill it in.",
                FORM,
            ),
            Line(
                "steps",
                r"Complete the application form and pay the fee, Payment option: Online",
                "Pay the fee online through SBI Collect.",
                FEE,
            ),
            Line(
                "steps",
                r"Revaluation form along with the payment receipt to be submitted within (\d+) days from the date of"
                r" publication of results in person/ ?mail to (\S+@[\w.]+\w)",
                "Hand in the form with the payment receipt **within {0} days of the results**, at the exam office or by"
                " mail to {1}.",
                WHEN,
            ),
            Line(
                "steps",
                r"the student will be notified by the department about the date and time of revaluation",
                "Your department tells you the date and time. The faculty, the chairperson and you are there for it.",
            ),
            Line(
                "steps",
                r"The amount paid by the student will be refunded if there is a grade change after revaluation",
                "If your grade changes, you get the fee back.",
                FEE,
            ),
            _EXAM_OFFICE,
        ),
        knows=words("answer script scripts paper papers sheet mark marks result results grade course courses subject"),
        unsaid=((FEE, "The pages of the exam cell don't print how much the revaluation fee is."),),
        opening="Revaluation of an end semester paper:",
        choices=("How do I pay with SBI Collect?", "What happens if I fail a course?"),
    ),
    Guide(
        "lost admit card",
        patterns(r"\b(?:admit|hall) ?-?(?:cards?|tickets?)\b", _LOST),
        (
            Line(
                "steps",
                r"Approach the office of Dy\. CoE, W 201-Academic Block 1",
                "Go to the exam office, **room W-201 in Academic Block 1**.",
                WHO,
            ),
            Line(
                "steps",
                r"Apply for duplicate admit card and pay the necessary fees online",
                "Ask for a duplicate admit card and pay the fee online through SBI Collect.",
                FEE,
            ),
            Line(
                "steps",
                r"Will be issued immediately after the verification",
                "You get it **right after they have checked your details**, so you can still write the exam.",
                WHEN,
            ),
        ),
        knows=words("home exam exams write hostel tomorrow today fee fees mid end sem semester midterm supplementary"),
        unsaid=((FEE, "The page doesn't print how much a duplicate admit card costs."),),
        opening="If the admit card is lost or left at home:",
    ),
    Guide(
        "admit card",
        patterns(
            r"\b(?:admit|hall) ?-?(?:cards?|tickets?)\b",
            r"\b(?:get|gets|collect|download|issued?|given|give|where|when|who|receive)\b",
        ),
        (
            Line(
                "cell",
                r"Dy\.CoE Office is responsible for the issue of : Exam Admit Cards",
                "The exam office gives out the admit cards: room W-201 in Academic Block 1.",
            ),
            Line(
                "steps",
                r"Separate exam admit card will be issued for midterm and end semester"
                r" \(including supplementary registrations\) examinations",
                "There is one for the mid term and another one for the end semester exams.",
            ),
        ),
        unless=one(r"\b(?:nptel|swayam|gate|cat)\b"),
        knows=words("exam exams mid end sem semester midterm term"),
        unsaid=((WHEN, "The pages don't print the day on which they are given out."),),
    ),
    Guide(
        "exam without id card",
        patterns(r"\bid(?:entity)? ?-?cards?\b", rf"{_EXAM}|\bhall\b"),
        (
            Line(
                "steps",
                r"Admit Card, ID Card, Uniform \(UG- ?mandatory, PG . formal dress code\)",
                "You need your **ID card** and your admit card for every exam.",
            ),
            Line(
                "steps",
                r"If the identity card is lost, the student can make a request to Deputy Controller of Examinations"
                r" with"
                r" the recommendation from Department Chairperson with the proof that the student has applied for new"
                r" ID"
                r" card",
                "If it is lost, ask the Deputy Controller of Examinations. Bring a recommendation of your department"
                " chairperson and the proof that you applied for a new ID card.",
            ),
            Line(
                "contacts",
                r"ID Card - Students , Scholars, Alumni \| Ext Number: ([\d-]+) \| Email ID: (\S+@\S+) \| AB-1"
                r" Location:"
                r" (\w+)",
                "A new ID card comes from the academic administration office: room {2} in Academic Block 1, {0}, {1}.",
            ),
        ),
        knows=words(
            "lost lose missing forgot without write attend sit enter home don't have mandatory compulsory needed new"
            " still duplicate mid end sem semester tomorrow today next week admit"
        ),
        opening="",
    ),
    Guide(
        "new id card",
        patterns(
            r"\bid(?:entity)? ?-?cards?\b",
            r"\b(?:lost|lose|losing|missing|misplaced|stolen|damaged|broken|torn|new|duplicate|replace\w*|renew\w*"
            r"|re-?issue|correct\w*|wrong|change|get|collect|apply|where|fees?|cost|who|whom|contact)\b",
        ),
        (
            Line(
                "contacts",
                r"ID Card - Students , Scholars, Alumni \| Ext Number: ([\d-]+) \| Email ID: (\S+@\S+) \| AB-1"
                r" Location:"
                r" (\w+)",
                "ID cards are made by the academic administration office: **room {2} in Academic Block 1**, phone {0},"
                " {1}.",
            ),
        ),
        unless=one(r"\blibrary\b|\bbooks?\b"),
        knows=words("name photo wrong old card mine student's lost"),
        unsaid=((FEE, "The pages don't print what a new ID card costs."), (WHEN, "They don't say how long it takes.")),
        choices=("Can I write an exam without my ID card?",),
    ),
    Guide(
        "missed midterm",
        patterns(
            r"\b(?:mid ?-?(?:sem(?:ester)?s?|terms?)|midsems?|midterms?|periodicals?)\b",
            r"\b(?:miss(?:ed|ing)?|absent|couldn't|could not|cannot|can't|unable|sick|ill|fever|unwell|medical"
            r"|hospital\w*|re-?tests?|re-?exams?|make-?up|rewrite|again)\b",
        ),
        (
            Line(
                "steps",
                r"Allowed only for the students missed their midterm on genuine medical reasons only",
                "You can write a missed mid term exam later, but only for a **genuine medical reason**.",
            ),
            Line(
                "steps",
                r"Apply for the missed midterm exams within (\w+) working days from the date of last exam",
                "Apply **within {0} working days** after the last mid term exam.",
                WHEN,
            ),
            Line(
                "forms",
                r"Application Forms .*Missed Midterm",
                "Take the form for missed midterms from the exam cell's forms page and attach the medical certificate.",
                FORM,
            ),
            Line(
                "steps",
                r"Get the approval from the concerned faculty and submit the same to your department office",
                "Get it approved by the faculty of the course and hand it in at your department office.",
            ),
            Line(
                "steps",
                r"The admit card issued for the midterm has to be used to appear for the missed midterm exam",
                "Keep the admit card of the mid term. You need it for the missed exam too.",
            ),
        ),
        unless=one(
            r"\b(?:schedule|time ?table|syllabus|marks?|portions?|topics?|results?)\b|\bwhen (?:is|are)\b"
            r"|\bmissed (?:midterms?|mid sem) (?:exam )?dates?\b"
        ),
        knows=words(
            "exam exams due to because of was test write later next one another there happens happen hospital reason"
            " reasons certificate form fever health accident os subject if"
        ),
        choices=("When is the missed midterm?",),
    ),
    Guide(
        "what to bring to an exam",
        patterns(_EXAM, r"\b(?:bring|carry|uniforms?|dress(?: code)?|wear|admit card|things)\b"),
        (
            Line(
                "steps",
                r"Admit Card, ID Card, Uniform \(UG- ?mandatory, PG . formal dress code\)",
                "For every exam you need your **admit card, your ID card and the uniform**. PG students come in formal"
                " dress.",
                one(r"\b(?:uniforms?|dress|wear|formal)\b"),
                must="Yes",
                main=True,
            ),
            Line(
                "steps",
                r"Answers should be in blue/black pen, and for diagrams pencils and other drawing aids can be use",
                "Write with a blue or black pen. Pencils and drawing aids are for diagrams.",
            ),
            Line(
                "steps",
                r"Exchange of any materials, pencils, mathematical instruments etc, is strictly prohibited",
                "Bring your own instruments, because nothing may be exchanged in the hall.",
            ),
            Line(
                "steps",
                r"Mobile phone, tablet, smart watch, programmable calculators or any other electronic communication"
                r" gadgets are strictly prohibited inside the exam hall",
                "Leave out phones, tablets, smart watches and programmable calculators. They are strictly prohibited in"
                " the hall.",
            ),
        ),
        unless=one(r"\b(?:lab|calculators?|watch(?:es)?|phones?|mobiles?|tablets?|books?|notes)\b"),
        knows=words("hall end mid sem semester compulsory mandatory needed necessary write items pg ug"),
    ),
    Guide(
        "rules in the exam hall",
        patterns(
            r"\b(?:exams?|examinations?|(?:exam )?hall)\b",
            r"\b(?:calculators?|mobiles?|phones?|smart ?-?watch(?:es)?|watch(?:es)?|tablets?|gadgets?|electronics?"
            r"|laptops?|earphones?|headphones?|ear ?buds?|air ?pods?|bluetooth|ipads?|cell"
            r"|pencils?|pens?|ink|breaks?|toilet|washroom|restroom|leave|leaving|early|borrow\w*|exchange|instructions?"
            r"|rules?|late|enter|entry|allow(?:ed)? inside)\b",
        ),
        (
            Line(
                "steps",
                r"Mobile phone, tablet, smart watch, programmable calculators or any other electronic communication"
                r" gadgets are strictly prohibited inside the exam hall",
                "Mobile phones, tablets, smart watches, **programmable calculators** and other electronic gadgets are"
                " strictly prohibited in the exam hall.",
                one(
                    r"\b(?:programmable(?: calculators?)?|mobiles?|phones?|smart ?-?watch(?:es)?|watch(?:es)?|tablets?"
                    r"|gadgets?|electronics?|laptops?|earphones?|headphones?|ear ?buds?|air ?pods?|bluetooth|ipads?)\b"
                ),
                "No",
            ),
            Line(
                "steps",
                r"programmable calculators or any other electronic communication gadgets are strictly prohibited inside"
                r" the exam hall",
                "**Programmable** calculators are strictly prohibited in the exam hall. The rules say nothing about"
                " other calculators, so ask the teacher of the course whether you need one.",
                one(r"(?<!programmable )\bcalculators?\b"),
            ),
            Line(
                "steps",
                r"not permitted to leave the exam hall before half of the exam duration\."
                r" \(example: for a (\d)-hour exam, you will not be permitted to leave the hall before ([\d.]+)"
                r" hours\)",
                "You can leave only after **half of the exam time**. In a {0}-hour exam that is after {1} hours.",
                one(r"\b(?:leave|leaving|early)\b"),
            ),
            Line(
                "steps",
                r"No bio break during the exam duration, if you have any health issue, contact the office of Dy\.CoE"
                r" well"
                r" in advance with the necessary medical proof for a separate hall arrangement",
                "There is no bio break during the exam. With a health issue, go to the exam office well before the exam"
                " with medical proof, and you get a separate hall.",
                one(r"\b(?:breaks?|toilet|washroom|restroom|health)\b"),
                "No",
            ),
            Line(
                "steps",
                r"Answers should be in blue/black pen, and for diagrams pencils and other drawing aids can be use",
                "Write with a blue or black pen. Pencils and other drawing aids are for diagrams.",
                one(r"\b(?:pencils?|pens?|ink|colou?r)\b"),
            ),
            Line(
                "steps",
                r"Exchange of any materials, pencils, mathematical instruments etc, is strictly prohibited",
                "Nothing may be exchanged with others, not even pencils or instruments.",
                one(r"\b(?:borrow\w*|exchange|share)\b"),
                "No",
            ),
            Line(
                "steps",
                r"Place your Admit Card and Student ID card on your desk",
                "Your admit card and ID card lie on your desk.",
                ONLY_IN_FULL,
            ),
            Line(
                "steps",
                r"Check the course code and course title of the question paper received against the admit card",
                "Check the course code and title of the question paper against your admit card.",
                ONLY_IN_FULL,
            ),
        ),
        unless=one(
            r"\b(?:take|on|medical|sick|duty|apply|for|study) leave\b|\bopen book\b|\blab\b|\bbunk\w*\b|\b(?:grad"
            r"|pass)\w*\b"
        ),
        unsaid=((one(r"\blate\b"), "The exam rules I have don't say how late you may come in."),),
        knows=words(
            "into inside sit seat session start started starts after begins begin minutes mins wired wireless reach"
            " reached come coming came happens happen traffic bus delayed"
            " programmable scientific normal simple casio end mid sem semester during half time hours blue black colour"
            " color write go carry wear bring share friend health issue inside"
        ),
    ),
    Guide(
        "seating plan",
        patterns(
            r"\bseat(?:ing|s)?\b",
            r"\b(?:exams?|examinations?|hall|plan|arrangements?|chart|mid ?sem|end ?sem|midterms?)\b",
        ),
        (
            Line(
                "steps",
                r"Exam Timetable \(Mid Term and End Semester\) and Seating Plan Will be available in our intranet page",
                "The exam cell puts the **seating plan** and the exam timetable on its intranet page,"
                " intranet.cb.amrita.edu/exam-cell.",
            ),
            Line(
                "contacts",
                r"Dy\. Controller.s Office : \+91-(\d+)-(\d+) Professor",
                "The plan itself has not been added here, so open that page or ask the exam office at 0{0} {1}.",
            ),
        ),
        unless=one(r"\b(?:library|bus|capacity|available seats)\b"),
        knows=words("see find check my number which end mid sem semester sit published"),
    ),
    Guide(
        "scribe",
        patterns(r"\bscribes?\b"),
        (
            Line(
                "steps",
                r"Student can request for scribe to write the exam in case of hand injury",
                "With a hand injury you can ask for a **scribe** who writes the exam for you.",
            ),
            Line(
                "steps",
                r"Application with the medical proof to be submitted to the head of the d.partement",
                "Give an application with the medical proof to the head of your department.",
            ),
            Line(
                "steps",
                r"Recommendation of the department along with the scribe allotment will be communicated to the exam"
                r" office",
                "The department names the scribe and tells the exam office.",
            ),
            Line(
                "steps",
                r"Report to the exam office at Academic Block 1, (\d+) min prior to the commencement of examinations",
                "Be at the exam office in Academic Block 1 {0} minutes before the exam.",
            ),
            Line(
                "steps",
                r"Extra time will be provided based on the maximum duration of the exam",
                "You get extra time, which depends on the length of the exam.",
            ),
            Line(
                "steps",
                r"If the student is unable to walk/move to the first floor due to injury, then the exam seating will be"
                r" provided in any one of the classrooms on the ground floor",
                "If you can't walk to the first floor, you get a seat on the ground floor.",
                one(r"\b(?:leg|walk|stairs|ground floor)\b"),
            ),
        ),
        or_asks=(
            patterns(r"\bsomeone (?:to |else )?write\b", _EXAM),
            patterns(
                r"\b(?:broke|broken|injured|injury|fractured?|hurt)\b", r"\b(?:hand|arm|wrist|fingers?|leg)\b", _EXAM
            ),
        ),
        knows=words(
            "exam exams write i've can't walk right left extra time next week tomorrow happen happens hand arm wrist"
            " leg"
            " finger injury injured broken broke fracture hurt mid end sem semester"
        ),
    ),
    Guide(
        "duplicate certificates",
        patterns(_CERTIFICATE, _LOST),
        (
            Line(
                "steps",
                r"Duplicate copies of semester grade sheets and transcripts\(consolidated\) will be issued by the"
                r" office"
                r" of Dy\.CoE\. For duplicate degree certificate the student has to contact the office of CoE"
                r" \((\S+@[\w.]+\w)\)",
                "Duplicate grade sheets and transcripts come from the exam office, room W-201 in Academic Block 1. For"
                " a"
                " duplicate **degree certificate** write to {0}.",
                WHO,
            ),
            Line(
                "forms",
                r"Application Forms .*Duplicate Certificate",
                "Fill in the form for duplicate certificates from the exam cell's forms page.",
                FORM,
            ),
            Line(
                "steps",
                r"Complete the form, notary affidavit and make the necessary payment through SBI collect",
                "Add a notary affidavit and pay through SBI Collect.",
            ),
            Line(
                "steps",
                r"If the original certificate is damaged, along with the duplicate request, the damaged certificate"
                r" also"
                r" need to be submitted, in such cases the notary affidavit is not required",
                "If the original is only damaged, hand it in with the form. Then you need no affidavit.",
            ),
            Line(
                "duplicate",
                r"\(i\) Original FIR related to the loss of the certificate",
                "A lost degree certificate also needs the original FIR and a newspaper advertisement about the loss.",
                about=_DEGREE,
            ),
            Line(
                "fees",
                r"Duplicate Degree Certificate Rs\.\d+\+18% GST \(Rs\. ?(\d+)/-\)",
                "Duplicate degree certificate: **\u20b9{0}** with GST.",
                FEE,
                about=_DEGREE,
            ),
            Line(
                "fees",
                r"Duplicate / Name Change - Transcript or Consolidated Grade Sheet Rs\.\d+\+18% GST \(Rs\. ?(\d+)/-\)",
                "Duplicate transcript or consolidated grade sheet: **\u20b9{0}** with GST.",
                FEE,
                about=_TRANSCRIPT,
            ),
            Line(
                "fees",
                r"Duplicate / Name Change - per Grade Sheet Rs\.\d+\+18% GST \(Rs\. ?(\d+)/-\)",
                "Each duplicate grade sheet: **\u20b9{0}** with GST.",
                FEE,
                about=_GRADE_SHEET,
            ),
        ),
        unless=one(r"\bwithout (?:the )?originals?\b|\battest\w*\b|\bwithout (?:a |the )?(?:medical )?certificates?\b"),
        knows=words("degree semester copy original another provisional consolidated how of 1st first year"),
        choices=("How do I pay with SBI Collect?",),
    ),
    Guide(
        "transcript",
        patterns(r"\btranscripts?\b"),
        (
            Line(
                "steps",
                r"Application form for Transcript can be downloaded from our intranet page",
                "Fill in the application form for transcripts from the exam cell's forms page.",
                FORM,
            ),
            Line(
                "steps",
                r"11\.Transcript Application .*Complete the form, and make the necessary payment through SBI collect",
                "Pay through SBI Collect.",
            ),
            Line(
                "fees",
                r"Transcript For First Copy \+ Rs\.\d+\+18 ?% GST \(Rs\. ?(\d+)/-\) For each Additional Copy"
                r" Rs\.\d+\+18 ?% GST ?\(Rs\. ?(\d+)/-\)",
                "The first copy costs **\u20b9{0}** and each further copy **\u20b9{1}**, with GST.",
                FEE,
            ),
            Line(
                "fees",
                r"Local \(within India\) Rs\.\d+\+18 ?% GST \(Rs\. ?(\d+)/-\)",
                "Post within India costs \u20b9{0} more.",
                FEE,
            ),
            Line(
                "steps",
                r"Submit the form with the payment proof and other necessary documents in person to exam office or by"
                r" speed post addressing to Office of Deputy Controller of Examinations or Send a mail to"
                r" (transcript@[\w.]+\w)",
                "Hand in the form with the payment proof at the exam office (W-201, Academic Block 1), or send both by"
                " speed post or to {0}.",
                WHO,
            ),
            Line(
                "steps",
                r"The student will receive a reply from (transcript@[\w.]+\w) once the transcript is ready",
                "You get a mail from {0} when it is ready. You can fetch it or have it sent by speed post.",
                WHEN,
            ),
            Line(
                "steps",
                r"If a student want transcript to be in the sealed envelope, He/she has to provide a cloth cover\."
                r" \(A4 size\)",
                "For a sealed envelope bring an A4 cloth cover.",
            ),
        ),
        unless=one(r"\b(?:wes|iqas|ices|foreign|abroad|attest\w*|attested|esanad)\b"),
        knows=words(
            "copy copies official sealed envelope semester apply consolidated days take receive one another exam cell"
        ),
        unsaid=((WHEN, "The page doesn't say how many days it takes."),),
        opening="A transcript from the exam office:",
        choices=("How do I pay with SBI Collect?", "How do I send transcripts to WES?"),
    ),
    Guide(
        "attestation",
        patterns(r"\battest(?:ed|ation|ations|ing)?\b"),
        (
            Line(
                "steps",
                r"For attestation, students can submit Xerox copies of their certificates to the Office of Deputy"
                r" Controller of Examination",
                "Hand in photocopies of your certificates at the exam office, **room W-201 in Academic Block 1**. They"
                " are checked and attested there.",
                WHO,
            ),
            Line(
                "steps",
                r"Certificate attestation can be done in two ways: either by submitting the original certificates for"
                r" direct verification or by providing copies of the certificates without originals",
                "Bring the originals if you can. It works without them too, but costs more.",
            ),
            Line(
                "fees",
                r"Degree Certificate produced with Original Degree Certificate\. \(Each Copy\) Rs\.\d+\+18% GST"
                r" \(Rs\. ?(\d+)/-\) Degree Certificate produced without Original Degree Certificate\. \(Each Copy\)"
                r" Rs\.\d+\+18% GST \(Rs\. ?(\d+)/-\)",
                "Degree certificate, each copy: **\u20b9{0}** with the original, \u20b9{1} without it.",
                FEE,
                about=_DEGREE,
            ),
            Line(
                "fees",
                r"Transcript or Consolidated Grade Sheet produced with Original Certificate\. \(Each Copy\)"
                r" Rs\.\d+\+18% GST \(Rs\. ?(\d+)/-\) Transcript or Consolidated Grade Sheet produced without Original"
                r" Certificate\. \(Each copy\) Rs\.\d+\+18% GST \(Rs\. ?(\d+)/-\)",
                "Transcript or consolidated grade sheet, each copy: **\u20b9{0}** with the original, \u20b9{1} without"
                " it.",
                FEE,
                about=_TRANSCRIPT,
            ),
            Line(
                "fees",
                r"Grade Sheets produced with Original Certificate\. ?\(Per Set\) Rs\.\d+\+18% GST \(Rs\. ?(\d+)/-\)"
                r" Grade Sheets produced without Original Certificate\. ?\( ?Per Set\) Rs\.\d+\+18% GST"
                r" \(Rs\. ?(\d+)/-\)",
                "Grade sheets, each set: **\u20b9{0}** with the originals, \u20b9{1} without them.",
                FEE,
                about=_GRADE_SHEET,
            ),
            Line("fees", r"Contact Email id: (certificate@[\w.]+\w)", "Questions go to {0}.", WHO),
        ),
        unless=one(r"\b(?:esanad|sanad|mea|hrd|foreign|abroad|wes)\b"),
        knows=words(
            "certificate certificates copy copies degree grade sheet sheets original originals transcript done"
            " documents"
        ),
    ),
    Guide(
        "rank, no backlog and grade explanation",
        patterns(
            r"\b(?:rank|no[ -]?(?:back ?-?logs?|arrears?)|back ?-?logs?|arrears?|grade explanation) (?:certificates?"
            r"|letters?)\b|\bgrade explanation\b"
        ),
        (
            Line(
                "steps",
                r"Rank Certificate and No Backlog Certificate and Grade Explanation Letter will be issued by the office"
                r" of Dy\.CoE",
                "The exam office gives out rank certificates, no backlog certificates and grade explanation letters.",
            ),
            _BY_MAIL,
        ),
        unsaid=((FEE, "The pages don't print a fee for it."), (WHEN, "They don't say how long it takes.")),
    ),
    Guide(
        "cgpa conversion certificate",
        patterns(r"\bconversion (?:certificates?|letters?|form)\b"),
        (
            Line(
                "steps",
                r"The Conversion Certificate is available for the students on our Intranet page as a ready download"
                r" document",
                "The conversion certificate from CGPA to percentage is a **ready download** on the exam cell's intranet"
                " page. You don't have to apply for it.",
            ),
            Line(
                "conversion",
                r"multiplying the CGPA,? earned by the candidate by 10,? may arrive at percentage of marks",
                "It says that the CGPA multiplied by 10 gives the percentage.",
            ),
        ),
        or_asks=(patterns(r"\bcertificates?\b", r"\bpercentage\b"),),
        knows=words("cgpa percentage percent get convert sgpa certificate"),
    ),
    Guide(
        "course completion certificate",
        patterns(r"\b(?:course|programme|program|degree) completion\b|\bcompletion certificates?\b"),
        (
            Line(
                "steps",
                r"Student can apply for a course completion certificate if he/she has completed all the credit"
                r" requirements\. It is an interim arrangement before the issue of provisional certificate",
                "You can apply once you have **all credits** of your programme. The certificate serves until you get"
                " the"
                " provisional certificate.",
            ),
            Line(
                "steps",
                r"Student can send a request to (certificate@\S+) or approach the approach the Office of Deputy"
                r" Controller of Examinations",
                "Write to {0}, or go to the exam office, room W-201 in Academic Block 1.",
                WHO,
            ),
            Line(
                "steps",
                r"The student will receive a reply from (certificate@[\w.]+\w) once the Course completion certificate"
                r" is"
                r" ready",
                "You get a mail from {0} when it is ready.",
                WHEN,
            ),
        ),
        knows=words("certificate certificates online days take final year"),
        unsaid=((FEE, "The pages don't print a fee for it."),),
    ),
    Guide(
        "name change",
        patterns(
            r"\bnames?\b|\bspelling\b",
            r"\b(?:change|changing|correct\w*|wrong|spelling|spelt|spelled|mistakes?|misspell?ed|misspelt)\b",
            rf"{_CERTIFICATE}|\bdegree\b",
        ),
        (
            Line(
                "duplicate",
                r"Requests for Name Change in the Degree Certificate: through the Deputy Controller of Examinations"
                r" \(DyCoE\) of the concerned campus to the CoE",
                "You ask for a corrected name through the exam office: room W-201 in Academic Block 1.",
                WHO,
            ),
            Line(
                "fees",
                r"Name Change / Re-issue - Degree Certificate Rs\.\d+\+18% GST \(Rs\. ?(\d+)/-\)",
                "Degree certificate: **\u20b9{0}** with GST.",
                FEE,
                about=_DEGREE,
            ),
            Line(
                "fees",
                r"Duplicate / Name Change - Transcript or Consolidated Grade Sheet Rs\.\d+\+18% GST \(Rs\. ?(\d+)/-\)",
                "Transcript or consolidated grade sheet: **\u20b9{0}** with GST.",
                FEE,
                about=_TRANSCRIPT,
            ),
            Line(
                "fees",
                r"Duplicate / Name Change - per Grade Sheet Rs\.\d+\+18% GST \(Rs\. ?(\d+)/-\)",
                "Each grade sheet: **\u20b9{0}** with GST.",
                FEE,
                about=_GRADE_SHEET,
            ),
            Line("fees", r"Contact Email id: (certificate@[\w.]+\w)", "Questions go to {0}.", WHO),
        ),
        knows=words("degree father's mother's initial printed"),
    ),
    Guide(
        "sbi collect",
        patterns(r"\bsbi\b|\bi ?collect\b"),
        (
            Line(
                "paying",
                r"Visit the SBI Collect through the following link https://(www\.onlinesbi\.sbi/sbicollect/)",
                "Open SBI Collect: {0}",
            ),
            Line(
                "paying",
                r"select the state name as .Tamil Nadu. and under Type of Corporate / Institution name select"
                r" .Educational Institutions",
                "Choose the state **Tamil Nadu** and the type **Educational Institutions**.",
            ),
            Line(
                "paying",
                r"Under Educational Institutions Name select the institution as .(AMRITA VISHWA VIDYAPEETHAM CBE)",
                "Choose the institution **{0}**.",
            ),
            Line(
                "paying",
                r"select the desired payment category \(Attestation of Certificates/Duplicate Grade"
                r" sheets/Revaluation/Transcript\)",
                "Choose what you pay for: attestation, duplicate grade sheets, revaluation or transcript.",
            ),
            Line(
                "paying",
                r"After the successful payment download the fee payment receipt and note down the payment reference"
                r" number",
                "Download the receipt after the payment and note the reference number.",
            ),
        ),
        unless=one(r"\b(?:tuition|hostel|mess|semester) fees?\b"),
        or_asks=(
            patterns(
                r"\bpay(?:ing|ment)?\b", r"\b(?:exam|revaluation|transcripts?|certificates?|attestation|duplicate)\b"
            ),
        ),
        knows=words(
            "fee fees online exam through pay with revaluation transcript certificate certificates steps make collect"
            " sbi"
            " payment"
        ),
        opening="Paying the exam cell with SBI Collect:",
        steps=True,
    ),
    Guide(
        "fee payment not shown",
        patterns(
            r"\bfees?\b|\bpayments?\b",
            r"\b(?:status|not (?:updated|showing|shown|reflect\w*|visible)|pending|deducted|debited|payment history"
            r"|receipt)\b",
        ),
        (
            Line(
                "paid",
                r"Login to MyAmrita portal using your Amrita Outlook ID and password\. \(https://(my\.amrita\.edu)\)",
                "Log in to {0} with your Amrita Outlook ID and password.",
            ),
            Line(
                "paid",
                r"Go to .Payment history. under .Payment. tab Click on .Check Status. button for all pending"
                r" transactions",
                "Open **Payment history** under the Payment tab and click **Check Status** for every pending"
                " transaction.",
            ),
            Line(
                "paid",
                r"Then all payment attempts will be verified and successful ones will be updated",
                "The payments that went through are then updated.",
            ),
            Line(
                "paid",
                r"Mail id: (\S+@\S+) Contact No: (0422 268 \d{4}) (?:/ \d{4} )*/ \d{4} Location : Room No\. (\w+)",
                "Still wrong? Ask the academic administration office: room {2} in Academic Block 1, {1}, {0}.",
                WHO,
            ),
        ),
        unless=one(r"\b(?:revaluation|transcripts?|exam|supplementary|sbi)\b"),
        knows=words(
            "money amount paid but account still my portal amrita fee fees bank semester updated update see check"
            " online"
        ),
        opening="When a payment doesn't show:",
        steps=True,
    ),
)
