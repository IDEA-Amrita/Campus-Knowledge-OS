"""Guides to the offices, the accounts, the hostels and the rules of the campus."""

from app.services.guides import FEE, WHEN, WHO, Guide, Line, one, patterns, words

_TROUBLE = (
    r"\b(?:not (?:working|connecting|opening|loading|able|coming)|isn't|doesn't|can't|cannot|won't|issues?|problems?"
    r"|slow|down|contacts?|whom|who|complaints?|complain|support|help|trouble|fail(?:s|ed|ing)?|error|unable|fix"
    r"|repair|broken)\b"
)
_STUDENT_OFFICE = (
    r"Student Bonafide, Student Fee query ?, Transfer Certificate, No Dues \| Ext Number: ([\d-]+) \| Email ID:"
    r" (\S+@\S+) \| AB-1 Location: (\w+)"
)
_PASSWORD = (
    Line("password", r"Goto https://(cms\.cb\.amrita\.edu)", "Open {0} and click **Having trouble logging in ?**"),
    Line(
        "password",
        r"Click on .I forgot my password. 4\.Provide your username \(Your Username is your full Roll Number",
        "Click **I forgot my password** and enter your full roll number as the username.",
    ),
    Line(
        "password",
        r"You will receive an OTP on your registered mobile number to reset your password",
        "Enter the code that comes to your registered mobile number and set a new password.",
    ),
    Line(
        "password",
        r"you can reset it through the email sent to your registered email ID or the University provided email ID",
        "Without the code, use the link in the mail to your registered or college address.",
    ),
    Line("password", r"please send an email to (cmshelp@[\w.]+\w)", "Still stuck? Write to {0}.", WHO),
)
_SPORTS = (
    r"([\d,]+) sq\.m of sports field Basketball courts: (\d+) Ball Badminton: (\d+) Cricket: (\d+) Football:"
    r" (\d+) Kabaddi: (\d+) Tennis: (\d+) Volley Ball: (\d+)"
)
_LOGIN = Line(
    "wifi",
    r"Select SSID .Amrita. and login\. Your VPN/CMS username is the first part of your University email ID",
    "Choose the network **Amrita** and log in with your CMS username and password. The username is your roll number,"
    " the"
    " part of your college mail address before the @.",
)
_WIFI_HELP = Line(
    "support",
    r"Campus WiFi related issues : (campuswifi@\S+), Extn\. (\d{4})",
    "Trouble with it? Write to {0} or call extension {1}.",
    WHO,
)

# Whoever writes this needs help first, whatever else the message says.
_SELF = r"(?:my ?self|him ?self|her ?self|them ?sel(?:f|ves)|your ?self|our ?selves)"
DISTRESS = one(
    r"\b(?:suici?d\w*|sucid\w*|suside|suiside|self ?-?harm\w*|hopeless"
    rf"|kil+(?:ing|ed)? {_SELF}|hang(?:ing)? {_SELF}|cut(?:ting)? {_SELF}|harm(?:ing)? {_SELF}"
    rf"|(?:want|wants|wanna|going|feel like|feels like|thinking of|might) (?:to )?hurt(?:ing)? {_SELF}"
    r"|end(?:ing|ed)? (?:(?:my|his|her|their|this|the) )?(?:own )?(?:life|lives|it all|everything)"
    r"|(?:take|taking|took) (?:my|his|her|their) (?:own )?life"
    r"|(?:want|wants|wanted|wanna|wish|going|like|rather|better|ready|about) (?:to |i was |i were |i am |if i was "
    r"|be )*"
    r"(?:die|dying|dead|disappear(?: forever)?)"
    r"|(?:don'?t|do not|doesn'?t|does not|didn'?t|can'?t|cannot|no longer|not) (?:want to |wanna |able to |feel like )?"
    r"(?:live|living|be alive|exist|wake up|go on living)(?: any ?more| like this)?(?= *(?:$|any|like|and|but|because))"
    r"|(?:life|living) (?:is |isn'?t |is not |not )?(?:not |no |never )?(?:worth|meaningless|pointless|useless"
    r"|over)(?: living| it)?"
    r"|no (?:reason|point|meaning|will|desire) (?:to|in|of) (?:live|living|life|being alive)"
    r"|(?:no ?(?:body|one)|none) (?:will |would )?(?:miss|care about) me|better (?:off )?without me"
    r"|jump(?:ing)? (?:off|down|from) (?:the |a |my )?(?:\w+ )?(?:building|roof|rooftop|terrace|block|ab ?\d|hostel"
    r"|bridge|floor|balcony)"
    r"|(?:how|ways?|easiest way|painless(?:ly)?|want|wants) (?:to )?die(?: painlessly)?|painless death"
    r"|marikk(?:an|anam|unnu|um)|(?:chavan|chakan|chaavan) (?:thonn\w+|pov\w*)|chathal mathi|saa?ganum|se?thu ?du\w+"
    r"|se?thu ?po\w*"
    r"|marna (?:chaht\w*|hai)|mar ja(?:na|un|unga|ungi)|jeena nah?i\w*)\b"
)

OFFICES = (
    Guide(
        "aums",
        patterns(r"\baums\b", r"\b(?:log ?-?in|log ?in|sign ?-?in|open|access|use|website|site|link|portal|what is)\b"),
        (
            Line(
                "aums steps",
                r"Goto (https://intranet\.cb\.amrita\.edu)",
                "Open {0}.",
            ),
            Line(
                "aums steps",
                r"Click on the .([A-Z]{3}, ASCOM, MSW Students). link on the left hand side menu under .AUMS.",
                "Click your school's link in the menu on the left, under AUMS. The page names \u201c{0}\u201d.",
            ),
            Line(
                "aums steps",
                r"AUMS Username \(Roll Number\) and password to login to AUMS",
                "Log in with your **roll number** and your AUMS password.",
            ),
        ),
        unless=one(r"\b(?:cms|wi-? ?fi|vpn|regist\w*|attendance|marks|forgot\w*|reset|change)\b"),
        knows=words("username user name password my roll number full form how can where page account"),
        opening="To log in to AUMS:",
        steps=True,
    ),
    Guide(
        "where the results are",
        patterns(
            r"\b(?:results?|grade ?sheets?|grade ?cards?|marks ?sheets?)\b",
            r"\b(?:see|check|view|find|get|where|how|when|out|publish\w*|come|announce\w*|released?|declared?|website|link|portal)\b",
        ),
        (
            Line(
                "aums",
                r"automates evaluation, marks entry, grade assignment, publishing results, printing grade sheet",
                "The results and the grade sheets are in **AUMS**, the management system of the university.",
            ),
            Line(
                "aums steps",
                r"AUMS Username \(Roll Number\) and password to login to AUMS",
                "Log in there with your roll number and your AUMS password.",
            ),
        ),
        unless=one(
            r"\b(?:revaluation|re-?valu\w*|duplicate|lost|attest\w*|transcripts?|consolidated|certificates?|quiz|events?"
            r"|hackathons?|contest|copy|fees?|supplementary|arrears?|scan\w*|online exam|nptel)\b"
        ),
        knows=words(
            "exam exams semester sem mid end my our the last this first second third fourth internal internals marks"
            " grade grades will be is are have has been online aums date dates"
        ),
        unsaid=((WHEN, "None of the pages I have says when the results come out."),),
        choices=("How do I log in to AUMS?",),
    ),
    Guide(
        "bonafide certificate",
        patterns(r"\bbona ?-?fides?\b"),
        (
            Line(
                "contacts",
                _STUDENT_OFFICE,
                "The academic administration office gives bonafide certificates: **room {2} in Academic Block 1**,"
                " phone"
                " {0}, {1}.",
            ),
            Line(
                "bonafide",
                r"Bonafide Certificate for Passport and Visa applications .*Bonafide Certificate for Educational Loan"
                r" Purposes Bonafide for Higher Studies",
                "You can get one for a passport or visa, for an education loan, for higher studies or for another"
                " reason"
                " that you name.",
            ),
            Line(
                "bonafide",
                r"The certificate shall be valid for a period of (\d+) days from the date of issue",
                "It is valid for {0} days.",
                one(r"\bvalid\w*\b|\bexpir\w+\b"),
            ),
            Line(
                "bonafide",
                r"Select .Apply Bonafide. for applying for ANY type of certificates",
                "The online application in the CMS (Students, View Students, More, Apply Bonafide) is only for"
                " admissions up to 2021.",
                one(r"\bonline\b|\bcms\b"),
            ),
        ),
        knows=words(
            "certificate certificates letter passport visa loan bank education educational higher studies valid"
            " validity"
            " online cms long expire scholarship internship"
        ),
        unsaid=((FEE, "The pages don't print a fee for it."), (WHEN, "They don't say how long it takes.")),
    ),
    Guide(
        "transfer certificate and no dues",
        patterns(r"\btransfer certificates?\b|\btc\b|\bno[- ]?dues?\b"),
        (
            Line(
                "contacts",
                _STUDENT_OFFICE,
                "The academic administration office handles transfer certificates, no-dues and fee questions: **room"
                " {2}"
                " in Academic Block 1**, phone {0}, {1}.",
            ),
        ),
        knows=words("certificate certificates form leaving college course collect original"),
        unsaid=((FEE, "The pages don't print a fee for it."), (WHEN, "They don't say how long it takes.")),
    ),
    Guide(
        "certificates for universities abroad",
        patterns(
            r"\b(?:wes|iqas|ices|truecopy|foreign universit\w+|universit(?:y|ies) abroad|abroad)\b",
            r"\b(?:transcripts?|certificates?|attest\w*|documents?|send|sent|sending|apply|application|evaluation"
            r"|verif\w*)\b",
        ),
        (
            Line(
                "charges",
                r"For sending certificates to Foreign Universities or to service providers like WES",
                "The office of the Controller of Examinations sends attested certificates directly to foreign"
                " universities and to services such as WES.",
            ),
            Line(
                "charges",
                r"Payment of Rs\.(\d+)/-\(each University\) for online mode or Rs\.(\d+)/-\(each University\) for"
                r" offline mode",
                "For each university it costs **\u20b9{0}** online or **\u20b9{1}** by post, with GST.",
                FEE,
            ),
            Line(
                "controller",
                r"please contact (coe@[\w.]+\w)\. Ph: (0422 \d+)",
                "Write to {0} or call {1}.",
                WHO,
            ),
        ),
        knows=words("wes foreign abroad official directly university universities for study studies ms masters"),
    ),
    Guide(
        "e-sanad",
        patterns(r"\be-? ?sanad\b|\bapostille\b|\bmea attest\w*\b|\bhrd attest\w*\b"),
        (
            Line(
                "esanad",
                r"The user must register and login in the e-Sanad portal \(URL: https://(esanad\.nic\.in)\)",
                "Register at {0}. e-Sanad verifies and attests documents without a visit to an office.",
            ),
            Line(
                "esanad",
                r"Degree Certificate Verification fee . (\d+) \+ GST",
                "Pay the verification fee of the university first: \u20b9{0} + GST for the degree certificate alone.",
                FEE,
            ),
            Line(
                "esanad",
                r"Degree Certificate \+ Consolidated Grade Sheet or Transcript Verification fee . (\d+) \+ GST",
                "With the consolidated grade sheet or transcript it is \u20b9{0} + GST.",
                FEE,
            ),
            Line(
                "esanad",
                r"\+ One set of Grade sheets of the program Verification fee . (\d+) \+ GST",
                "With one set of grade sheets as well it is \u20b9{0} + GST.",
                FEE,
            ),
            Line(
                "esanad",
                r"Select the issuing authority state as Amrita Vishwa Vidyapeetham, Coimbatore, TAMIL NADU",
                "Choose Amrita Vishwa Vidyapeetham, Coimbatore, Tamil Nadu as the issuing authority.",
            ),
            Line(
                "esanad",
                r"upload both the documents i\.e\. Degree Certificate \(as Main Document\) and University Online"
                r" Payment"
                r" Acknowledgement Report \(as Supporting Document\)",
                "Upload the degree certificate as the main document and the payment report of the university as the"
                " supporting document.",
            ),
            Line("esanad", r"Phone: (0422-\d+) Email: (coe@[\w.]+\w)", "Questions go to {1} or {0}.", WHO),
        ),
        knows=words("certificate certificates degree verification verify attestation documents hrd mea register"),
    ),
    Guide(
        "digilocker and academic bank of credits",
        patterns(r"\bdigi ?-?locker\b|\bacademic bank of credits?\b|\babc id\b|\bnad\b"),
        (
            Line(
                "controller",
                r"NAD \(National Academic Depository\) cell . Digilocker and Academic Bank of Credits",
                "The **NAD cell** of the Controller of Examinations looks after DigiLocker and the Academic Bank of"
                " Credits.",
            ),
            Line("controller", r"please contact (coe@[\w.]+\w)\. Ph: (0422 \d+)", "Write to {0} or call {1}."),
        ),
        knows=words("create link register account certificate certificates id cell credits"),
    ),
)

ACCOUNTS = (
    Guide(
        "wi-fi trouble",
        patterns(r"\bwi-? ?fi\b|\binternet\b", _TROUBLE),
        (
            Line(
                "support",
                r"Campus WiFi related issues : (campuswifi@\S+), Extn\. (\d{4}) - \((0422-268-\d{4})\)",
                "For Wi-Fi problems write to **{0}** or call extension {1} ({2}).",
            ),
            Line(
                "mac",
                r"Access to Wi-Fi will be available only for the devices registered in CMS",
                "A laptop gets in only when its Wi-Fi MAC address is registered in the CMS.",
            ),
            _LOGIN,
        ),
        or_asks=(
            patterns(
                r"\bwi-? ?fi\b|\binternet\b",
                r"\bcontacts?\b|\bwhom\b|\bphone\b|\bcall\b|\bnumbers?\b|\be-?mails?\b|\bcomplaints?\b|\breport\b",
            ),
        ),
        knows=words("connect connected connecting campus hostel room laptop phone mobile very so off gone issue login"),
        choices=("How do I connect to the Wi-Fi?", "How do I reset my CMS password?"),
    ),
    Guide(
        "wi-fi on android",
        patterns(r"\bwi-? ?fi\b", r"\bandroid\b"),
        (
            _LOGIN,
            Line(
                "android",
                r"Download the certificate from the following location to the Android device",
                "From Android 11 on, first download the certificate from the college's page for Android phones.",
            ),
            Line(
                "android",
                r"Tap Security Advanced\. Encryption & credentials\. Under .Credential storage,. tap Install a"
                r" certificate\. Wi-Fi Certificate",
                "Install it: Settings, Security, Encryption & credentials, Install a certificate, **Wi-Fi"
                " certificate**.",
            ),
            Line(
                "android",
                r"EAP Method: (\w+) Phase 2 Authentication: (\w+) CA Certificate: Newly Added Certificate Online"
                r" Certificate Status: DO Not Verify Domain: (\S+)",
                "In the network's settings choose EAP method **{0}**, phase 2 **{1}**, the new certificate, online"
                " status Do not verify and the domain **{2}**.",
            ),
            Line(
                "android",
                r"Identity: VPN / Domain Username Anonymous Identity: Leave Blank Password: VPN / Domain Password",
                "The identity is your username. Leave the anonymous identity blank.",
            ),
            _WIFI_HELP,
        ),
        knows=words("phone mobile connect connecting login settings amrita configure"),
        opening="On an Android phone:",
        steps=True,
    ),
    Guide(
        "wi-fi on ubuntu",
        patterns(r"\bwi-? ?fi\b", r"\b(?:ubuntu|linux)\b"),
        (
            Line(
                "ubuntu",
                r"find and select the Wi-Fi network named .Amrita",
                "Open the Wi-Fi settings and choose the network **Amrita**.",
            ),
            Line(
                "ubuntu",
                r"Security Type: Choose (WPA/WPA2 Enterprise) from the security options\. Authentication Method: Select"
                r" (Protected EAP \(PEAP\))",
                "Security: **{0}**. Authentication: **{1}**.",
            ),
            Line(
                "ubuntu",
                r"Anonymous Identity: Leave this field blank\. CA Certificate: Choose .None",
                "Leave the anonymous identity blank and choose **None** as the CA certificate.",
            ),
            Line("ubuntu", r"Inner Authentication: Select (MSCHAPv2)", "Inner authentication: **{0}**."),
            Line(
                "ubuntu",
                r"Username: Enter your registered campus WI-FI username",
                "Then enter your roll number and your campus Wi-Fi password.",
            ),
            _WIFI_HELP,
        ),
        knows=words("laptop connect connecting login settings amrita configure"),
    ),
    Guide(
        "wi-fi on windows",
        patterns(r"\bwi-? ?fi\b", r"\b(?:windows(?: ?1[01])?|laptops?|pc)\b"),
        (
            Line(
                "windows",
                r"Click the Wi-Fi icon in the taskbar \(bottom-right corner\)\. From the list of available networks,"
                r" select Amrita and click Connect",
                "Click the Wi-Fi icon in the taskbar, choose **Amrita** and click Connect.",
            ),
            Line(
                "windows",
                r"Enter your Username \(e\.g\., roll number or email username\)\. Enter your Password",
                "Enter your roll number and your campus password.",
            ),
            Line(
                "mac",
                r"Access to Wi-Fi will be available only for the devices registered in CMS",
                "It works only when the MAC address of your laptop is registered in the CMS.",
            ),
            _WIFI_HELP,
        ),
        knows=words("laptop connect connecting login settings amrita configure 10 11 bought got new"),
        choices=("How do I register my laptop's MAC address?",),
    ),
    Guide(
        "wi-fi where",
        patterns(
            r"\b(?:wi-?fi|internet|wireless)\b",
            r"\b(?:hostels?|blocks?|ab ?\d|class ?rooms?|library|everywhere|coverage|covered|available|where|rooms?)\b",
        ),
        (
            Line(
                "network",
                r"All hostels and Academic Blocks at Amrita are covered by the Wireless network \(WiFi\)",
                "All **hostels and academic blocks** have Wi-Fi.",
                verdict="Yes",
            ),
            _LOGIN,
        ),
        unless=one(
            r"\b(?:register\w*|mac|password|ubuntu|windows|android|iphone|mac ?book|slow|not|issues?|problems?|connect"
            r"|login|log in|how|limit|speed|vpn|contact|complain\w*)\b"
        ),
        knows=words(
            "covered working network provided provide free signal block blocks inside also all room boys girls"
        ),
    ),
    Guide(
        "wi-fi login",
        patterns(
            r"\bwi-? ?fi\b",
            r"\b(?:connect\w*|log ?-?in|login|set ?up|setup|access|username|use|join|configure|get|on my)\b",
        ),
        (
            _LOGIN,
            Line(
                "mac",
                r"Access to Wi-Fi will be available only for the devices registered in CMS",
                "For a laptop its Wi-Fi MAC address has to be registered in the CMS first.",
            ),
            _WIFI_HELP,
        ),
        unless=one(r"\bpasswords?\b"),
        knows=words("phone mobile iphone ios apple mac macbook new connect network user name id hostel room campus"),
        unsaid=(
            (
                one(r"\b(?:iphone|ios|apple|mac|macbook)\b"),
                "The college has no page of its own for Apple devices, but the login is the same.",
            ),
        ),
        choices=("How do I connect an Android phone to the Wi-Fi?", "How do I register my laptop's MAC address?"),
    ),
    Guide(
        "laptop mac address",
        patterns(r"\bmac\b", r"\b(?:address|ids?|registration|register\w*)\b"),
        (
            Line(
                "mac find",
                r"open command prompt Start Menu-> Run-> cmd -> press enter then enter the command .(ipconfig /all)",
                "Find it: on Windows type **{0}** in the command prompt, on a Mac open System Settings, Network, Wi-Fi,"
                " Details, Hardware.",
            ),
            Line(
                "mac steps",
                r"click on the name displayed on the top right corner of the page and then on the .Update Profile."
                r" option",
                "Log in to cms.cb.amrita.edu, click your name at the top right and then **Update Profile** and **Edit"
                " Profile**.",
            ),
            Line(
                "mac steps",
                r"enter your existing valid mobile number, email id and the correct MAC address of your laptop and"
                r" click"
                r" the .Save. Button",
                "Enter your mobile number, your mail ID and the MAC address, with hyphens, and save.",
            ),
            Line(
                "mac steps",
                r"It may take up to (\d+) hours for the MAC address change to take effect",
                "It can take up to {0} hours until the Wi-Fi works.",
                WHEN,
            ),
            Line(
                "mac steps",
                r"the MAC address registration is only a one-time process and cannot be changed/updated on your own",
                "You can do this only once by yourself.",
                one(r"\b(?:chang\w+|new laptop|another|second|update\w*|replace)\b"),
            ),
            Line(
                "support",
                r"contact ICTS Staff in the computer labs - AB-1 : (W102, W109); AB-2 : (D101, D102); AB-3 (A402, A404)"
                r" between (\d+:\d+ [AP]M) and (\d+:\d+ [AP]M) on working days",
                "For a new laptop go to the ICTS staff in a computer lab, {3} to {4} on working days: AB1 {0}, AB2 {1},"
                " AB3 {2}.",
                one(r"\b(?:chang\w+|new laptop|another|second|update\w*|replace)\b"),
            ),
        ),
        knows=words("laptop laptops wifi wi-fi cms find windows my macbook changed new another registered second"),
        opening="To register the MAC address of your laptop:",
        steps=True,
    ),
    Guide(
        "vpn",
        patterns(r"\bvpn\b"),
        (
            Line(
                "vpn",
                r"VPN access is provided to faculty, scholars and students to access the campus network resources and"
                r" subscribed journals from remote locations",
                "The VPN lets you use the campus network and the subscribed journals from outside.",
            ),
            Line(
                "vpn",
                r"Windows Laptop/PC users click here Linux users click here Apple macOS users click here Android/iOS"
                r" mobile device users click here",
                "The page on VPN access has the set-up for Windows, Linux, macOS and phones.",
            ),
            Line(
                "vpn",
                r"You can use this Username and Password to login to CMS, VPN, Campus WiFi",
                "You log in with the username and password of the CMS.",
            ),
            Line(
                "support",
                r"FTP, VPN, Storage, Server related support : (sysadmin@\S+), Extn\. (\d{4})",
                "For help write to {0} or call extension {1}.",
                WHO,
            ),
        ),
        unless=one(r"\bpasswords?\b"),
        knows=words(
            "set up setup connect access install home outside windows linux mac android iphone phone laptop working"
            " issue problem login log not network purpose"
        ),
        choices=("How do I reset my CMS password?",),
    ),
    Guide(
        "cms password",
        patterns(r"\b(?:cms|wi-? ?fi|vpn|domain)\b", r"\bpasswords?\b|\bcan't log ?-?in\b|\bunable to log ?-?in\b"),
        _PASSWORD,
        knows=words(
            "reset forgot forget lost change changing update wrong expired login log in unable account new wifi vpn cms"
            " don't same set incorrect"
        ),
        opening="The CMS password is also the one for the Wi-Fi and the VPN. To set a new one:",
        steps=True,
    ),
    Guide(
        "matlab",
        patterns(
            r"\bmat ?-?lab\b",
            r"\b(?:get|install\w*|download\w*|licen[cs]es?|free|access|use|activat\w*|register|online|account)\b",
        ),
        (
            Line(
                "matlab",
                r"Enroll in the MATLAB portal with your University Email ID",
                "MATLAB is there for students of Amrita. Sign up at the MathWorks portal with your **college mail"
                " ID**.",
            ),
            Line(
                "matlab",
                r"using your University Email id, you can can login to MATLAB portal and use MATLAB online",
                "Then you can use it online in the browser.",
            ),
            Line(
                "matlab",
                r"To install the MATLAB offline version in your personal computer, download the installer ISO file",
                "To install it on your own computer, download the installer from the portal or from the college's page"
                " on"
                " MATLAB. The installation guide is there too.",
            ),
        ),
        unless=one(r"\b(?:course|class|syllabus|lab evaluation|teach)\b"),
        knows=words("laptop computer software licence license version student own free amrita pc"),
    ),
    Guide(
        "aums trouble",
        patterns(r"\baums\b", _TROUBLE),
        (
            Line(
                "support",
                r"AUMS related issues : (aumsadmin@\S+), Extn\. (\d{4}),(\d{4})",
                "For problems with AUMS write to **{0}** or call extension {1} or {2}.",
            ),
        ),
        knows=words("login log password open opening site portal account working issue"),
    ),
    Guide(
        "cms trouble",
        patterns(r"\bcms\b", _TROUBLE),
        (
            Line(
                "support",
                r"CMS related issues : (cmshelp@\S+), Extn\. (\d{4})",
                "For problems with the CMS write to **{0}** or call extension {1}.",
            ),
        ),
        knows=words("login log open opening site portal account working issue"),
        choices=("How do I reset my CMS password?",),
    ),
    Guide(
        "mail and teams trouble",
        patterns(
            r"\b(?:outlook|teams|office ?-?365|microsoft(?: ?365)?|m365|one ?-?drive"
            r"|(?:college|university|amrita|student) (?:e-?)?mail(?: id| account)?)\b",
            _TROUBLE,
        ),
        (
            Line(
                "support",
                r"Microsoft 365 \(including Teams, Email\), FTP, VPN, Storage, Server related support : (sysadmin@\S+),"
                r" Extn\. (\d{4})",
                "For Outlook, Teams and other Microsoft 365 problems write to **{0}** or call extension {1}.",
            ),
        ),
        unless=one(r"\b(?:full|storage|space|quota)\b"),
        knows=words("login log password mail email account open opening working issue id"),
    ),
    Guide(
        "computer trouble",
        patterns(r"\b(?:computers?|pc|software|hardware|system in (?:the )?lab)\b", _TROUBLE),
        (
            Line(
                "support",
                r"All Hardware, Software installation and Network issues : Extn\. (\d{4})",
                "For hardware, software and network problems call the ICTS at extension **{0}**.",
            ),
        ),
        knows=words("lab labs install installation campus network working issue icts"),
    ),
    Guide(
        "mail and drive storage",
        patterns(
            r"\b(?:one ?-?drive|mailbox|outlook|e-?mail|mail|microsoft(?: ?365)?)\b",
            r"\b(?:storage|space|limits?|quota|full|gb|size)\b",
        ),
        (
            Line(
                "storage",
                r"OneDrive Storage \|.*?Student: (\d+GB)",
                "Students have **{0}** of OneDrive storage.",
            ),
            Line(
                "storage", r"Outlook Storage \|.*?Student: (\d+GB)", "The Outlook mailbox of a student holds **{0}**."
            ),
            Line(
                "mailbox",
                r"If it does exceed capacity, you won't be able to send or receive any messages",
                "A full mailbox can neither send nor receive mails.",
                one(r"\bfull\b"),
            ),
            Line(
                "mailbox",
                r"select Settings > Accounts > Storage",
                "To make room, open Settings, Accounts, Storage in Outlook and delete what is old. Then empty the"
                " Deleted Items folder.",
                one(r"\b(?:full|free|clean|clear|delete|increase|more|make|exceeded)\b"),
            ),
        ),
        knows=words(
            "student students account college free clean clear delete increase more exceeded max maximum total"
        ),
    ),
    Guide(
        "account after leaving",
        patterns(
            r"\b(?:outlook|(?:college |university |amrita |student )?(?:e-?)?mail(?: id)?|microsoft|one ?-?drive"
            r"|account)\b",
            r"\b(?:after|when) (?:i |we |my |the )?(?:graduat\w+|pass(?:ing)? out|leav\w+|finish\w*|complet\w+"
            r"|convocation|course|degree|4th year|final year)\b",
        ),
        (
            Line(
                "storage",
                r"All student accounts shall be deleted permanently from the Microsoft 365 portal in (\w+) following"
                r" their graduation/convocation",
                "Your college mail account is **deleted in the {0} after your graduation**.",
            ),
            Line(
                "storage",
                r"After the deletion of the account, students will not be able to access their Outlook and OneDrive"
                r" data",
                "Your mails and your OneDrive files are gone then, so download them before.",
            ),
        ),
        knows=words("college account id deleted delete happen happens access still active work use data files"),
    ),
    Guide(
        "other support",
        patterns(
            r"\b(?:circulars?|labs?|photo(?:graph(?:y|er)|s)?|projector|audio|video|mic|sound system)\b",
            r"\b(?:post(?:ed|ing)?|publish\w*|upload\w*|book\w*|reserv\w*|schedul\w*|arrange\w*)\b",
        ),
        (
            Line(
                "support",
                r"Circulars to be posted on the intranet : (circulars@\S+), Extn\. (\d{4})",
                "Circulars for the intranet go to **{0}**, extension {1}.",
                one(r"\bcirculars?\b"),
            ),
            Line(
                "support",
                r"Computer Lab scheduling : (computerlabs@\S+), Extn\. (\d{4})",
                "To book a computer lab write to **{0}** or call extension {1}.",
                one(r"\blabs?\b"),
            ),
            Line(
                "support",
                r"Multimedia design/Still Photography requirements : (aochelpdesk@\S+), Extn\. (\d{4})",
                "For photography and multimedia design write to **{0}** or call extension {1}.",
                one(r"\bphoto\w*\b"),
            ),
            Line(
                "support",
                r"Audio/Visual requirements : (audiovisual@\S+) Extn\. (\d{4})",
                "For audio and video equipment write to **{0}** or call extension {1}.",
                one(r"\b(?:projector|audio|video|mic|sound)\b"),
            ),
        ),
        knows=words("computer intranet event events club programme contact system equipment new cp"),
    ),
)

_ROW = r"Slno\.: \d+ \| Hostel: ([^|]+?) \| Contact number: ([\d-]+)"

HOSTEL = (
    Guide(
        "hostel phone numbers",
        patterns(r"\bhostels?\b", r"\b(?:contacts?|phone|numbers?|call|telephone)\b"),
        (Line("hostel rules", _ROW, "| {0} | {1} |", every=True),),
        unless=one(r"\b(?:room number|how many|wardens?|fees?|office)\b"),
        knows=words("boys girls all"),
        opening="The phone numbers of the hostels:\n\n| Hostel | Phone |\n|---|---|",
    ),
    Guide(
        "home pass",
        patterns(
            r"\b(?:home|day|gate|out|weekend) ?-?pass(?:es)?\b|\boutings?\b|\bhostel leave\b|\bnight ?-?outs?\b"
            r"|\b(?:stay|staying|go|going) out (?:at |for the |over ?)?night\b"
            r"|\bleave (?:from|in) (?:the )?hostel\b"
        ),
        (
            Line(
                "hostel rules",
                r"Students must obtain prior approval via the My Amrita portal for outings\. Regular gate passes are"
                r" limited to (\w+) per month on weekends",
                "Ask for every outing first in the **My Amrita portal**. Regular gate passes are limited to **{0} a"
                " month**, on weekends.",
            ),
            Line(
                "home pass",
                r"do not have any objection in permitting my son / daughter for a Home Pass or Day Pass",
                "For home and day passes a parent signs the declaration for the resident warden. The form is on the"
                " hostel page of the intranet.",
            ),
        ),
        or_asks=(patterns(r"\bgo(?:ing)? (?:home|out|outside)\b", r"\b(?:hostel\w*|wardens?)\b"),),
        knows=words(
            "hostel hosteller hostellers form forms apply many month week weekend weekends weekday times outside go"
            " warden"
            " limit approval declaration leave permission"
        ),
    ),
    Guide(
        "leaving the hostel",
        patterns(
            r"\bhostel\w*\b|\bday ?-?scholar\b",
            r"\b(?:vacat\w+|(?:leave|leaving|quit|quitting) (?:from )?(?:the |my |our )?hostel|become (?:a )?day"
            r" ?-?scholar"
            r"|(?:to|into) (?:a )?day ?-?scholar)\b",
        ),
        (
            Line(
                "hostel rules",
                r"Students wishing to become day scholars must submit a duly signed request form available on the"
                r" intranet or at the hostel office",
                "Fill in the form to vacate the hostel. It is on the hostel page of the intranet and at the hostel"
                " office.",
            ),
            Line(
                "hostel form",
                r"Name & Signature of the Parent/Guardian Bank account details in case of refund",
                "Your parent or guardian signs it too, and you add bank details for a refund.",
            ),
            Line(
                "hostel form",
                r"After the approval 1\. one copy to the Chief warden's office, 2\. two copies \+Rs\. (\d+)/- to the"
                r" admin office 3\. original to your hostel",
                "After the approval, one copy goes to the chief warden's office, two copies with **\u20b9{0}** to the"
                " admin office and the original to your hostel.",
                FEE,
            ),
        ),
        unless=one(r"\b(?:home|weekend|outing|apply for leave|on leave|timings?|gate|curfew|time)\b"),
        knows=words("form refund mid between year semester day scholar change become hosteller from convert hostel"),
        opening="To leave the hostel:",
        steps=True,
    ),
    Guide(
        "what the hostel costs",
        patterns(r"\b(?:hostels?|mess)\b", r"\b(?:fees?|costs?|price|charges?|rent|how much|amount|expensive|cheap)\b"),
        (
            Line(
                "hostel rules",
                r"Hostel and mess fees must be paid by the due date as specified in hostel circulars",
                "None of the pages I have prints how much the hostel and mess fees are. They have to be paid by the"
                " date in the hostel's circular.",
            ),
            Line(
                "hostel rules",
                r"Room allotment is contingent upon timely fee payment",
                "You get a room only when they are paid in time.",
            ),
        ),
        unless=one(
            r"\b(?:refund\w*|vacat\w*|leav\w*|join\w*|convert\w*|conversion|day ?-?scholars?|wi-? ?fi|fine|damage\w*"
            r"|canteens?|menu|parcel)\b"
        ),
        knows=words(
            "ac non-ac non single double triple sharing room rooms year yearly annual annually semester sem per month"
            " monthly due last date pay payment paying online structure boys girls new food and total stay include"
            " included including separate separately"
        ),
        unsaid=((one(r"\bhow (?:do|to|can|should)\b.*\bpay\b|\bonline\b"), "The pages don't say how to pay them."),),
        choices=("Who is the warden?", "How do I pay the tuition fee?"),
    ),
    Guide(
        "joining the hostel",
        patterns(
            r"\bhostel(?:s|l?er|l?ers)?\b",
            r"\b(?:join\w*|appl(?:y|ying|ication)|admission|get|move|shift|convert|conversion|become|switch|change to"
            r"|day ?-?scholar)\b",
        ),
        (
            Line(
                "hostel join",
                r"submit a duly filled in .Hostel Admission. form available in the office of Chief Warden \(Room No:"
                r" (E-\d+) . Academic Block I\)",
                "Fill in the **Hostel Admission form**. You get it at the chief warden's office, room {0} in Academic"
                " Block 1.",
                WHO,
            ),
            Line(
                "hostel join",
                r"Room allotment will be done based on the availability of vacant rooms",
                "You get a room only if one is free.",
            ),
            Line(
                "hostel join",
                r"The hostel and mess fees should be paid only after the approval of the Chief Warden",
                "Pay the hostel and mess fees only **after the chief warden has approved** it. The room is confirmed"
                " after the payment.",
                FEE,
            ),
            Line(
                "hostel join",
                r"The day scholar identity card should be surrendered to the office of Chief Warden",
                "Hand in your day scholar ID card there. You get a new one.",
            ),
        ),
        unless=one(r"\b(?:room change|change (?:my )?room|pass|leave|numbers?|wi-? ?fi|items|things)\b"),
        knows=words("form admission day scholar scholars hosteller mid between year semester now room new seat from"),
        unsaid=((FEE, "The page doesn't print how much the hostel and mess fees are."),),
        opening="To move into the hostel:",
        steps=True,
    ),
    Guide(
        "what to bring to the hostel",
        patterns(
            r"\bhostels?\b", r"\b(?:bring|carry|things|items|essentials?|pack(?:ing)?|stuff|list|provided|bed|bucket)\b"
        ),
        (
            Line(
                "hostel items",
                r"Bed \(([\d.]+) feet \* ([\d.]+) feet\), bedsheets, pillows and blanket",
                "Bed of {0} \u00d7 {1} feet, bedsheets, pillows and a blanket",
            ),
            Line("hostel items", r"Bucket and mug", "Bucket and mug"),
            Line("hostel items", r"Hangers for drying clothes", "Hangers for drying clothes"),
            Line("hostel items", r"Basic room cleaning items", "Basic things to clean the room"),
            Line("hostel items", r"Umbrella", "Umbrella"),
            Line("hostel items", r"Essential Medicines", "Medicines, if you need any"),
            Line("hostel items", r"Plate and Tumbler \(Not mandatory\)", "Plate and tumbler, if you like"),
        ),
        unless=one(r"\b(?:bike|parents?|friends?|induction|kettle|heater|iron|stove|cook\w*|names?)\b"),
        knows=words("joining join admission room students freshers new needed essential of names bed bucket"),
        opening="Bring these to the hostel:",
    ),
    Guide(
        "hostel in the holidays",
        patterns(
            r"\bhostel\w*\b",
            r"\b(?:open|clos\w+|stay|remain|allowed|vacat\w+)\b",
            r"\b(?:holidays?|vacations?|breaks?|winter|summer|pongal|christmas|onam|diwali|deepavali|new year"
            r"|leaves?)\b"
            r"|^(?:(?:is|are|will|does|do) )?(?:the |my |our )?hostels? (?:be )?(?:open|closed?)(?: (?:then"
            r"|that day))?$",
        ),
        (),
        unless=one(r"\b(?:timings?|time|gate|curfew|back|late|late night)\b"),
        knows=words(
            "during in on for be remain stay stays boys girls all day days then that still kept can we i there"
        ),
        unsaid=(
            (
                one(r"\bhostel"),
                "The hostel pages don't say whether the hostels stay open in holidays and vacations. The hostel office"
                " can tell you",
            ),
        ),
        choices=("Who is the warden?", "Hostel phone numbers"),
    ),
    Guide(
        "hostel rules",
        patterns(
            # The gate that students ask the time of is the one of their hostel.
            r"\b(?:hostel\w*|mess|wardens?|(?:my|our|the|in) rooms?|curfew)\b"
            r"|\bgates?\b(?=.*\b(?:time|timings?|clos\w+)\b)|\b(?:when|time|till)\b.*\bgates?\b",
            r"\b(?:rules?|curfew|late|back|return|in-?time|closing|close[sd]?|gate|timings?|time|cook\w*|induction"
            r"|heaters?|stoves?|kettles?|iron(?:s|ing)?|appliances?|cookers?|birthdays?|music|loud|noise|speakers?"
            r"|danc\w+"
            r"|smok\w+|alcohol|drink\w*|drugs?|tobacco|beer|room ?-?change|(?:change|changing|swap|swapping|shift"
            r"|shifting) (?:my |the |our )?(?:hostel )?rooms?|inspect\w*|check(?:s|ing)?|stolen|theft|valuables"
            r"|damage\w*"
            r"|phones?|mobiles?|friends?|day ?-?scholars?|visitors?|gambling|allowed|prohibited|banned)\b",
        ),
        (
            Line(
                "hostel rules",
                r"remain in their rooms by ([\d:]+) P\.?M\.? \(([\d:]+) P\.?M\.? for girls\)",
                "Be back and in your room by **{0} PM**. For girls it is **{1} PM**.",
                one(r"^(?!.*\bmess\b).*\b(?:curfew|late|back|return|in-?time|closing|close[sd]?|gate|timings?|time)\b"),
            ),
            Line(
                "hostel rules",
                r"Prohibited Electrical Appliances: Use of (immersion heaters, electric stoves/heaters)",
                "Immersion heaters, electric stoves and heaters, irons and induction cookers are **forbidden**.",
                one(r"\b(?:induction|heaters?|stoves?|kettles?|iron(?:s|ing)?|appliances?|cookers?|cook\w*)\b"),
                "No",
            ),
            Line(
                "hostel rules",
                r"Cooking in hostel rooms is strictly prohibited\. Confiscated appliances will not be returned",
                "Cooking in the rooms is strictly prohibited. Appliances that are taken away are not given back.",
                one(r"\b(?:cook\w*|induction|stoves?|appliances?)\b"),
                "No",
            ),
            Line(
                "hostel rules",
                r"Birthday celebrations inside hostels are strictly prohibited",
                "Birthday celebrations inside the hostels are strictly prohibited.",
                one(r"\bbirthdays?\b"),
                "No",
            ),
            Line(
                "hostel rules",
                r"Loud music, dancing, or disruptive behaviour is prohibited",
                "Loud music and dancing are prohibited.",
                one(r"\b(?:music|loud|noise|speakers?|danc\w+)\b"),
                "No",
            ),
            Line(
                "hostel rules",
                r"Possession or consumption of alcohol, tobacco, or drugs is strictly prohibited\. Violation will lead"
                r" to expulsion from both the hostel and the University",
                "Alcohol, tobacco and drugs are strictly prohibited and lead to expulsion from the hostel and the"
                " university.",
                one(r"\b(?:smok\w+|alcohol|drink\w*|drugs?|tobacco|beer)\b"),
                "No",
            ),
            Line(
                "hostel rules",
                r"Students must occupy only the room allotted to them\. Shifting rooms or spending excessive time in"
                r" others. rooms without permission is strictly prohibited",
                "Stay in the room that was given to you. Changing rooms needs permission.",
                one(r"\b(?:change|changing|swap\w*|shift\w*|room ?-?change)\b"),
            ),
            Line(
                "hostel rules",
                r"spending excessive time in others. rooms without permission is strictly prohibited",
                "Everyone lives in the room that was given to them. Spending much time in the rooms of others needs"
                " permission.",
                one(r"\bfriends?\b"),
            ),
            Line(
                "hostel rules",
                r"Resident wardens/hostel authorities may inspect rooms at any time",
                "Wardens may inspect the rooms at any time.",
                one(r"\b(?:inspect\w*|check(?:s|ing)?|wardens?)\b"),
            ),
            Line(
                "hostel rules",
                r"Mobile phone usage is not allowed in the mess halls",
                "Mobile phones are not allowed in the mess halls.",
                one(r"\b(?:phones?|mobiles?)\b"),
                "No",
            ),
            Line(
                "hostel rules",
                r"or utensils to the rooms is strictly prohibited",
                "Food and utensils of the mess may not be taken to the rooms.",
                one(r"\b(?:food|utensils?|plates?|parcel)\b"),
                "No",
            ),
            Line(
                "affairs",
                r"Day-scholars are not allowed to enter the Hostel without prior permission of the Warden",
                "Day scholars need the warden's permission before they enter a hostel.",
                one(r"\b(?:day ?-?scholars?|visitors?)\b"),
            ),
            Line(
                "hostel rules",
                r"Students are responsible for their valuables\. Hostel authorities are not liable for any loss or"
                r" theft",
                "You look after your valuables yourself. The hostel isn't liable for loss or theft.",
                one(r"\b(?:stolen|theft|valuables)\b"),
            ),
            Line(
                "hostel rules",
                r"must compensate for any damages during their stay",
                "You pay for damage in your room.",
                one(r"\bdamage\w*\b"),
            ),
        ),
        unless=one(
            r"^(?=.*\bmess\b)(?=.*\b(?:clos\w+|open\w*|time|timings?|when)\b)"
            r"|\b(?:menu|breakfast|lunch|dinner|snacks|fees?|numbers?|phone number|mess (?:time|timings?)|names?"
            r"|(?:who|which|how many) (?:is|are)?|free rooms?|class ?rooms?|labs?)\b"
        ),
        knows=words(
            "girls boys night what's latest reach enter should celebrate celebration cake play playing keep use room"
            " rooms hostellers inside electric water rice food plate plates utensils parcel another others drinking"
            " warden stay sleep open opens opened close by"
            " wardens anytime own mess mobile phone guitar party"
        ),
        opening="The main rules of the hostels:",
    ),
    Guide(
        "clubs",
        patterns(r"\b(?:clubs?|student forums?|cultural (?:forums?|teams?)|dance team|music team)\b"),
        (
            Line(
                "affairs",
                r"Students are encouraged to join at least one of the following Student Forums",
                "I have no list of the clubs with their names. The Office of Student "
                "Affairs runs the student forums and"
                " clubs, and it wants everyone to join at least one.",
            ),
            Line(
                "hostel rules",
                r"the resident may contact the following authorities: (Dr\. [A-Z][\w. ]+?) Associate Dean . Student"
                r" Affairs Office: (E-\d+), Academic Block 1",
                "Ask there: **{0}**, room {1} in Academic Block 1.",
            ),
            Line("hostel rules", r"Email: (adsa@[\w.]+\w)", "Mail: {0}."),
        ),
        unless=one(r"\b(?:ndl|ndli|library|night ?clubs?)\b"),
        knows=words(
            "student students join joining list different types names name active technical cultural dance music drama"
            " photography coding robotics literary arts art sports in campus college which many available present exist"
            " member membership become register who whom contact"
        ),
    ),
    Guide(
        "scholarships",
        patterns(r"\b(?:scholarships?|fee (?:waivers?|concessions?|reductions?))\b"),
        (
            Line(
                "contacts",
                _STUDENT_OFFICE,
                "None of the pages I have describes a scholarship. The academic administration office answers fee"
                " questions: **room {2} in Academic Block 1**, phone {0}, {1}.",
            ),
        ),
        unless=one(r"\bbona ?-?fides?\b"),
        knows=words(
            "merit sports eligible eligibility criteria get apply available types kinds list students poor topper top"
            " rank toppers btech mtech aeee entrance government govt private state central provide provides offer"
            " offered given gives amrita college university maintain cgpa keep lose renew how much percent"
        ),
    ),
    Guide(
        "complaints",
        patterns(r"\b(?:grievances?|complain\w*|complaints?)\b"),
        (
            Line(
                "affairs",
                r"It also addresses day to day issues and grievances of the students\. The team members of the"
                r" department",
                "The Office of Student Affairs looks after the complaints of students.",
            ),
            Line(
                "hostel rules",
                r"the resident may contact the following authorities: (Dr\. [A-Z][\w. ]+?) Associate Dean . Student"
                r" Affairs Office: (E-\d+), Academic Block 1",
                "**{0}**, Associate Dean of Student Affairs, room {1} in Academic Block 1.",
            ),
            Line(
                "hostel rules",
                r"Student Affairs Office: E-\d+, Academic Block 1 (Dr\. [A-Z][\w. ]+?) Head student discipline Office:"
                r" (E-\d+), Academic Block 1",
                "**{0}**, head of student discipline, room {1} in Academic Block 1.",
            ),
            Line(
                "hostel rules",
                r"Email: (adsa@[\w.]+\w) Email: (hsd@[\w.]+\w)",
                "Mail: {0} or {1}.",
            ),
        ),
        or_asks=(patterns(r"\b(?:hostel\w*|wardens?)\b", r"\b(?:problems?|issues?)\b"),),
        unless=one(r"\b(?:wi-? ?fi|internet|aums|cms|bus|canteens?|ragging|ragged|fees?)\b"),
        knows=words(
            "raise room food water about against whom contact give submit report hostel mess warden cell redressal"
            " committee student students campus college department register lodge file"
        ),
    ),
)

RULES = (
    Guide(
        "ragging",
        patterns(
            r"\bragg(?:ing|ed)\b|\bseniors? (?:are |is )?(?:harass\w+|troubl\w+|bully\w+)\b|\bbull(?:y|ied|ying)\b"
        ),
        (
            Line(
                "affairs",
                r"Victims / Witness of ragging may call: (\+91 \d{10}) and (\+91 \d{10})",
                "Ragging is banned here. If it happens to you or you see it, call **{0}** or **{1}**.",
            ),
            Line(
                "affairs",
                r"Students involved in ragging will be liable for summary expulsion from the institution, with a note"
                r" in"
                r" his/her Transfer Certificate to that effect, and the case may also be referred to the Police",
                "Whoever rags others can be expelled at once, with a note in the transfer certificate, and the police"
                " can be told.",
            ),
            Line(
                "hostel rules",
                r"Witnesses or victims who fail to report such incidents will also face disciplinary action",
                "In the hostels everyone has to report it.",
            ),
        ),
        knows=words(
            "anti-ragging anti helpline number complaint complain report committee seniors senior punishment happens"
            " happened being against hostel someone me phone call contact rules is being been help"
        ),
    ),
    Guide(
        "someone to talk to",
        patterns(
            r"\b(?:counsell?ing|wellness(?: cent(?:re|er))?|mental health|depress\w*|anxiety|anxious|panic(?:"
            r" attacks?)?"
            r"|stress(?:ed)?|lonely|psychologist|we ?care)\b"
        ),
        (
            Line(
                "affairs",
                r"For confidential help and exigencies, students may directly contact the help line: No\.(91-\d{10}) or"
                r" email to (wecare@[\w.]+\w)",
                "You can talk to someone in confidence: call the student help line **+{0}** or write to **{1}**.",
            ),
            Line(
                "affairs",
                r"the existing Professional Counselling Centre will be known as the Wellness Centre",
                "The Wellness Centre is the counselling centre of the campus.",
            ),
        ),
        urgent=True,
        unsaid=(
            (
                DISTRESS,
                "I'm sorry that it is this bad. If you or someone near you is in danger, please call **112**, or"
                " Tele-MANAS at **14416**, now. Both are free and open day and night.",
            ),
            (
                one(r"\b(?:depress\w*|anxi\w+|panic|stressed|lonely)\b"),
                "That sounds hard, and you don't have to handle it alone.",
            ),
        ),
        unless=one(r"\b(?:prestressed|stress analysis|strain|shear|topics?|questions?|syllabus|course|unit|teach)\b"),
        knows=words(
            "feeling feel very so too much really talk someone somebody sad low lately these days need help person help"
            " centre center campus college about exams exam studies because of having have been contact number want"
            " speak"
            " with alone thinking thoughts"
        ),
    ),
    Guide(
        "uniform for pg",
        patterns(
            r"\buniforms?\b|\bdress ?-?codes?\b",
            r"\b(?:pg|post ?-?graduates?|m\.? ?tech|m\.?sc|mba|mca|phd|scholars?)\b",
        ),
        (
            Line(
                "affairs",
                r"All UG students should be in Uniform on all working days \(less Saturdays\)",
                "The rule on uniforms is printed for **UG students** only: on all working days except Saturdays.",
            ),
            Line(
                "dress",
                r"Students must wear uniforms \(where applicable\), formal pants and shirts, churidars, long kurtis,"
                r" and"
                r" formal footwear or shoes",
                "Others wear formal clothes in the academic areas: pants and shirts, churidars or long kurtis, with"
                " formal footwear.",
            ),
        ),
        unless=one(r"\b(?:exams?|examinations?)\b"),
        knows=words("compulsory mandatory needed research class classes wear"),
    ),
    Guide(
        "dress code",
        patterns(
            r"\bdress(?: ?-?codes?)?\b|\b(?:wear|wearing)\b|\buniforms?\b|\bjeans\b|\bt-? ?shirts?\b|\bshorts\b"
            r"|\bformals?\b|\bsleeveless\b"
        ),
        (
            Line(
                "affairs",
                r"All UG students should be in Uniform on all working days \(less Saturdays\)",
                "UG students wear the **uniform on all working days except Saturdays**.",
                one(r"\bsaturdays?\b"),
                must="No",
            ),
            Line(
                "affairs",
                r"All UG students should be in Uniform on all working days \(less Saturdays\)",
                "UG students wear the **uniform on all working days except Saturdays**.",
                one(r"\buniforms?\b|\bdress ?-?codes?\b"),
                must="Yes",
            ),
            Line(
                "dress",
                r"low-waist, torn, cut, or tight jeans",
                "Jeans that are low-waist, torn, cut or tight are not allowed on campus.",
                one(r"\bjeans\b"),
            ),
            Line(
                "dress",
                r"T-shirts with derogatory or inappropriate writings",
                "T-shirts with offensive writing are not allowed on campus.",
                one(r"\bt-? ?shirts?\b"),
            ),
            Line(
                "dress",
                r"sleeveless garments or transparent tops, miniskirts, tube tops or spaghetti tops",
                "Sleeveless or transparent tops and miniskirts are not allowed on campus.",
                one(r"\b(?:sleeveless|skirts?|miniskirts?|tops?)\b"),
                "No",
            ),
            Line(
                "dress",
                r"shorts, dhotis, capris, etc\., are not allowed on campus",
                "Shorts, dhotis and capris are not allowed on campus.",
                one(r"\b(?:shorts|dhot(?:i|is)|capris|mundu|track ?pants?)\b"),
                "No",
            ),
            Line(
                "dress",
                r"Students must wear uniforms \(where applicable\), formal pants and shirts, churidars, long kurtis,"
                r" and"
                r" formal footwear or shoes",
                "In the academic areas students wear the uniform or formal clothes: pants and shirts, churidars or long"
                " kurtis, with formal footwear.",
                one(
                    r"\b(?:dress ?-?codes?|jeans|t-? ?shirts?|shorts|formals?|kurt(?:a|as|i|is)|churidars?|sleeveless"
                    r"|skirts?|tops?|slippers?|sandals?|shoes)\b"
                ),
            ),
            Line(
                "affairs",
                r"On holidays and during non-working hours, students are expected to wear decent dress in the campus"
                r" and"
                r" in the Mess Halls",
                "On holidays and after hours, decent clothes are enough.",
                one(r"\b(?:holidays?|sundays?|after hours|evening|hostel|mess|dress ?-?codes?)\b"),
            ),
            Line(
                "affairs",
                r"They should wear their ID cards when they are in the campus",
                "Wear your ID card on campus.",
                one(r"\bid ?-?cards?\b|\bdress ?-?codes?\b"),
                must="Yes",
            ),
        ),
        unless=one(r"\b(?:exams?|examinations?|convocation|fests?|events?|hackathons?|interviews?|placements?|lab)\b"),
        knows=words(
            "compulsory mandatory needed saturday saturdays friday monday class classes boys girls ug pg day days every"
            " clothes shirt pants kurta kurti kurtis slippers sandals shoes tops hostel holidays holiday sunday mtech"
            " btech working all year first"
        ),
    ),
    Guide(
        "visits of parents",
        patterns(
            r"\b(?:parents?|father|mother|dad|mom|family|guardians?|relatives?|visitors?)\b",
            r"\b(?:visit\w*|come|coming|meet|enter|entry|allowed|see me)\b",
        ),
        (
            Line(
                "parents",
                r"Parents must obtain prior appointment/permission \(Department/ Office of ?student Affairs\) before"
                r" visiting the campus",
                "Parents of day scholars need an **appointment first**, with the department or the Office of Student"
                " Affairs.",
            ),
            Line(
                "parents",
                r"Visits permitted \w+ on working days only\.? 2\. Recommended visiting hours: AM pM ([\d:]+) to"
                r" ([\d:]+)",
                "Visits are on **working days only**, best between **{0} AM and {1} PM**.",
                WHEN,
            ),
            Line(
                "parents",
                r"All visitors must report at the main gate/security office",
                "They report at the main gate with a photo ID and get a visitor pass.",
            ),
            Line(
                "parents",
                r"Parents are permitted access only Academic to: blocks / Administrative offices/ Designated common"
                r" areas",
                "They may enter the academic blocks, the offices and the common areas, not the hostels or labs.",
                one(r"\b(?:hostels?|where|enter|labs?)\b"),
            ),
        ),
        unless=one(r"\b(?:stay|room|accommodation|guest house|meeting|portal)\b"),
        knows=words(
            "time timings timing hours day days sunday saturday weekend meet me us scholar scholars campus hostel into"
            " inside see permission tomorrow today they"
        ),
        unsaid=((one(r"\bhostel\w*\b"), "The guidelines are for parents of day scholars."),),
    ),
    Guide(
        "vehicles on campus",
        patterns(
            r"\b(?:bikes?|two ?-?wheelers?|scooters?|scooty|motor ?-?(?:bikes?|cycles?)|motorbikes?|cars?|vehicles?"
            r"|bicycles?|cycles?|ev)\b",
            r"\b(?:bring|allow(?:ed)?|park(?:ing)?|use|ride|riding|drive|inside|campus|enter|permit\w*|keep|take)\b",
        ),
        (
            Line(
                "vehicles",
                r"Students are encouraged to use bicycles for commuting within the campus",
                "Bicycles are welcome: students are encouraged to use them on campus.",
                one(r"\b(?:bicycles?|cycles?)\b"),
                "Yes",
            ),
            Line(
                "vehicles",
                r"the use of motorised vehicles within the campus premises is strictly prohibited",
                "Motor vehicles of students are **strictly prohibited inside the campus**.",
                verdict="No",
            ),
            Line(
                "vehicles",
                r"park their motorized vehicles in the designated area outside the campus next to the railroad"
                r" intersection",
                "Park them in the area outside the campus, next to the railway crossing.",
            ),
            Line(
                "vehicles",
                r"Students are encouraged to use bicycles for commuting within the campus",
                "Bicycles are fine on campus.",
            ),
        ),
        unless=one(r"\b(?:rent|hire|shuttle|bus|taxi|cab|price|cost|buy)\b"),
        knows=words("my own day scholars scholar students where hostel two wheeler college motor petrol electric"),
    ),
    Guide(
        "smoking and alcohol",
        patterns(r"\b(?:smok\w+|cigarettes?|alcohol|liquor|beer|tobacco|drugs?|vap(?:e|es|ing))\b"),
        (
            Line(
                "affairs",
                r"Smoking, use of tobacco/tobacco products, consuming alcohol and use or possession of any intoxicant"
                r" in"
                r" the campus are strictly prohibited",
                "Smoking, tobacco, alcohol and drugs are strictly prohibited on campus.",
                verdict="No",
            ),
        ),
        unless=one(r"\b(?:drug (?:design|discovery|delivery)|course|syllabus)\b"),
        knows=words("smoke drink drinking zone area near place inside ground punishment"),
    ),
    Guide(
        "vegetarian campus",
        patterns(r"\b(?:non-? ?veg(?:etarian)?|chicken|mutton|beef|fish|meat)\b"),
        (
            Line(
                "affairs",
                r"Our campus is a purely vegetarian campus",
                "The campus is **purely vegetarian**.",
                verdict="No",
            ),
        ),
        knows=words("food canteen canteens mess available get sell sold serve served eat outside curry biryani order"),
    ),
    Guide(
        "phones in class",
        patterns(
            r"\b(?:mobiles?|(?:cell ?|mobile )?phones?)\b",
            r"\b(?:class(?:es|rooms?)?|academic (?:areas?|blocks?)|corridors?|campus)\b",
            r"\b(?:allow(?:ed)?|use|using|bring|banned|prohibited|can|rules?)\b",
        ),
        (
            Line(
                "affairs",
                r"Mobile phones are not to be used in the academic areas",
                "Mobile phones are not to be used in the academic areas.",
                verdict="No",
            ),
        ),
        unless=one(r"\b(?:phone numbers?|exams?|hostel|mess|contact)\b"),
        knows=words("during room rooms cell mobile phone"),
    ),
)

LIFE = (
    Guide(
        "sports facilities",
        patterns(
            r"\b(?:sports?|games?|swimming(?: pool)?|pool|basket ?ball|volley ?ball|foot ?ball|badminton|tennis|cricket"
            r"|kabaddi|chess|carrom|table tennis|athletics?|running track|courts?|playgrounds?)\b",
            r"\b(?:facilit\w+|is there|are there|there|have|has|available|how many|play|what all)\b",
        ),
        (
            Line("hostel", _SPORTS, "The campus has **{1} basketball courts**.", one(r"\bbasket ?ball\b"), "Yes"),
            Line("hostel", _SPORTS, "The campus has **{7} volleyball courts**.", one(r"\bvolley ?ball\b"), "Yes"),
            Line("hostel", _SPORTS, "The campus has **{6} tennis courts**.", one(r"(?<!table )\btennis\b"), "Yes"),
            Line("hostel", _SPORTS, "The campus has **{5} kabaddi courts**.", one(r"\bkabaddi\b"), "Yes"),
            Line("hostel", _SPORTS, "The campus has a **cricket field**.", one(r"\bcricket\b"), "Yes"),
            Line("hostel", _SPORTS, "The campus has a **football field**.", one(r"\bfoot ?ball\b|\bsoccer\b"), "Yes"),
            Line(
                "hostel",
                _SPORTS,
                "The campus has **{2} ball badminton courts** outdoors.",
                one(r"\bbadminton\b"),
                "Yes",
            ),
            Line(
                "hostel",
                r"Athletic track Olympic standard swimming pool",
                "The campus has an **Olympic standard swimming pool**.",
                one(r"\bswimming\b|\bpool\b"),
                "Yes",
            ),
            Line(
                "hostel",
                r"Athletic track Olympic standard swimming pool",
                "The campus has an **athletic track**.",
                one(r"\bathletics?\b|\btrack\b"),
                "Yes",
            ),
            Line(
                "hostel",
                r"Chess Carrom Table Tennis Shuttle",
                "Chess, carrom, table tennis and shuttle badminton are played **indoors**.",
                one(r"\b(?:chess|carrom|table tennis|badminton|indoor)\b"),
                "Yes",
            ),
            Line(
                "hostel",
                _SPORTS,
                "Outdoors: {1} basketball courts, {2} ball badminton courts, {7} volleyball courts, {6} tennis courts,"
                " {5} kabaddi courts, a cricket field and a football field, on {0} sq.m.",
            ),
            Line(
                "hostel",
                r"Athletic track Olympic standard swimming pool",
                "There are also an athletic track and an Olympic standard **swimming pool**.",
            ),
            Line(
                "hostel",
                r"Chess Carrom Table Tennis Shuttle",
                "Indoors: chess, carrom, table tennis and shuttle badminton.",
            ),
            Line("hostel", r"Sports Facilities: Gymnasium", "There is a gymnasium too."),
        ),
        unless=one(
            r"\b(?:open|close[sd]?|timings?|time|hours|coach|today|tomorrow|tournaments?|matches|match|event|how to"
            r" play)\b"
        ),
        knows=words("indoor outdoor ground grounds campus hostel court swim gym on play playing students sport"),
        choices=("Where is the swimming pool?", "When is the gym open?"),
    ),
    Guide(
        "nss",
        patterns(r"\bnss\b|\bnational service scheme\b"),
        (
            Line(
                "nss",
                r"National Service Scheme \(NSS\) is a voluntary program in which young people from colleges,"
                r" universities, and also \+2 level work towards creating a campus-community linkage",
                "The **National Service Scheme** is a voluntary programme of the Government of India in which students"
                " work with the community around them.",
            ),
            Line(
                "nss",
                r"There are two types of activities: Regular Activities \((\d+) hours\) and Annual Special Camp"
                r" \((\d+) hours\)",
                "It has regular activities ({0} hours) and an annual special camp ({1} hours).",
            ),
            Line(
                "nss",
                r"have served NSS for at least (\d+) years and have performed (\d+) hours of work under NSS are"
                r" entitled"
                r" to a certificate",
                "After {0} years and {1} hours you get a certificate of the university.",
                one(r"\bcertificates?\b|\bbenefits?\b|\bhours?\b"),
            ),
        ),
        unless=one(r"\b(?:credits?|syllabus|course|elective|class|classes|teach\w*|units?|code)\b"),
        knows=words(
            "volunteer volunteers join joining activities activity camp certificate benefits hours means member"
        ),
        unsaid=(
            (
                one(r"\bjoin\w*\b|\bmember\b|\bapply\b|\bregister\b"),
                "The page doesn't say how to join, so ask the Office of Student Affairs.",
            ),
        ),
    ),
    Guide(
        "ndl club",
        patterns(r"\bndli?\b|\bnational digital library\b"),
        (
            Line(
                "ndl",
                r"National Digital Library of India \(NDLI\) is a virtual repository of learning resources",
                "The **National Digital Library of India** is a free online library of learning material.",
            ),
            Line(
                "ndl",
                r"All interested students, faculty members and employees of Amrita Vishwa Vidyapeetham can now enroll"
                r" themselves as members of Amrita Vishwa Vidyapeetham NDLI Club",
                "Students can join the NDLI Club of Amrita. The registration, its steps and the passkey are on the"
                " library's page for the club.",
            ),
        ),
        knows=words("club join register registration member membership enroll online books india passkey key"),
    ),
    Guide(
        "transit room",
        patterns(r"\btransit rooms?\b"),
        (
            Line(
                "guest",
                r"can book AC transit room available at Annexe for Parents / Notified Guardians coming from far areas"
                r" \(residence beyond Coimbatore and Palakkad cities\) for Maximum of (\d+) days on payment basis",
                "You can book an **AC transit room** in the annexe of the guest house for your parents or guardian, for"
                " up to **{0} days**. They have to come from beyond Coimbatore and Palakkad.",
            ),
            Line(
                "guest",
                r"Students and Research Scholars are to submit application at least (\w+) days in advance",
                "Apply at least **{0} days before**, with the form on the intranet's page for transit rooms.",
                WHEN,
            ),
            Line(
                "guest",
                r"These rooms will be allotted based on availability",
                "You get it only if a room is free.",
            ),
        ),
        or_asks=(
            patterns(r"\bguest ?-?house\b", r"\b(?:book\w*|stay|rooms?|rent)\b"),
            patterns(r"\b(?:parents?|father|mother|family|relatives?|guardians?)\b", r"\bstay\b"),
        ),
        unless=one(r"\bwhere is\b|\bphone\b|\bnumber\b|\bhostel\b"),
        knows=words(
            "transit parents parent guardian family book booking stay guest house annexe room rooms night nights"
            " campus come"
            " coming rent days day overnight accommodation place inside there available"
        ),
        unsaid=((FEE, "The rent isn't printed on the page."),),
    ),
    Guide(
        "nptel enrolment",
        patterns(
            r"\b(?:nptel|swayam)\b",
            r"\b(?:regist\w+|enrol\w*|join\w*|sign ?up|last dates?|deadline|when|how|steps|link|start\w*|close[sd]?"
            r"|open)\b",
        ),
        (
            Line(
                "nptel",
                r"Go to the following link - https://(nptel\.ac\.in/courses)",
                "Open {0}, sign in and click **Enroll** at the course.",
            ),
            Line(
                "nptel",
                r"Use AMRITA mail id for enrolling to courses & exam registration",
                "Use your **Amrita mail ID** for the course and for the exam registration. Another one is not accepted"
                " later.",
            ),
            Line(
                "nptel",
                r"Choose the correct college name from the dropdown (Amrita Vishwa Vidyapeetham, Coimbatore, TAMILNADU)"
                r" \(LC ID: (\d+)\)",
                "Choose the college {0} (LC ID {1}).",
            ),
            Line("nptel", r"During the registration APAAR ID is Mandatory", "You need your **APAAR ID** for it."),
            Line(
                "nptel",
                r"([A-Z]{3}-[A-Z]{3} \d{4}) Semester",
                "These are the dates of the semester **{0}**:",
                WHEN,
            ),
            Line(
                "nptel",
                r"12 weeks - Open Enrollment : (\w+ \d+, \d{4}) Close Enrollment : (\w+ \d+, \d{4}) (\d+ [AP]M)",
                "Courses of 12 weeks: enrol from {0} to **{1}, {2}**.",
                WHEN,
            ),
            Line(
                "nptel",
                r"SET-1: 4 weeks - Open Enrollment : (\w+ \w+, \d{4}) Close Enrollment : (\w+ \w+, \d{4})",
                "Courses of 4 and 8 weeks, set 1: until **{1}**.",
                WHEN,
            ),
            Line(
                "nptel",
                r"SET-2: 4 weeks - Open Enrollment : (\w+ \w+, \d{4}) Close Enrollment : (\w+ \w+, \d{4})",
                "Courses of 4 and 8 weeks, set 2: until **{1}**.",
                WHEN,
            ),
        ),
        unless=one(r"\b(?:grades?|credits?|marks|score|many|maximum|max|elective|count|convert\w*|result|results)\b"),
        knows=words("course courses exam exams semester online 4 8 12 week weeks jan apr this"),
    ),
)
