"""Rules: identifiers with checksums and patterns that models miss.

Rules are the safety net when a model misses something. An identifier whose checksum
fails (a typo) is still masked when a hint word is nearby ("карта", "СНИЛС", "NHS").
Every pattern is length-bounded, without nested unbounded repetition.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from pii_roundtrip import checksums as ids
from pii_roundtrip.langs import EN_GB, RU
from pii_roundtrip.lexicon import LEGAL_FORM_RU_RE


@dataclass(frozen=True)
class Hit:
    type: str
    start: int
    end: int
    source: str = "rules"


D, E = r"(?<![\w])", r"(?![\w])"
# US formats are recognised in English text; a switch for development comparisons.
US_ENABLED = True
# Network identifiers, secrets, logins and staff numbers; a switch for development comparisons.
TECH_ENABLED = True
SEP = r"[ \-]?"

# (type, pattern, validator, hint context that allows masking even without a valid checksum)
COMMON = [
    ("EMAIL", re.compile(r"(?<![\w.+-])[\w.+-]{1,64}@[\w-]{1,63}(?:\.[\w-]{1,63}){1,8}"), None, None),
    (
        "CARD",
        re.compile(D + r"\d{4}" + SEP + r"\d{4}" + SEP + r"\d{4}" + SEP + r"\d{4}(?:" + SEP + r"\d{3})?" + E),
        ids.is_valid_card,
        re.compile(r"карт|card|visa|mastercard|мир\b", re.I),
    ),
    ("CARD", re.compile(D + r"3[47]\d{2}[ -]?\d{6}[ -]?\d{5}" + E), ids.is_valid_card, None),  # Amex 15
    (
        "IBAN",
        re.compile(r"\b[A-Za-z]{2}\d{2}(?: ?[A-Za-z0-9]{4}){3,7}(?: ?[A-Za-z0-9]{1,3})?\b"),
        ids.is_valid_iban,
        re.compile(r"iban", re.I),
    ),
    ("SOCIAL", re.compile(r"(?<![\w.@])@[A-Za-z][\w]{4,31}\b"), None, None),
    (
        "PHONE",
        re.compile(
            r"(?<![\w+])(?:\+|00)(?!7\b|44\b)\d{1,3}[ (-]{0,2}\d{2,4}[ )-]{0,2}\d{2,4}[ -]?\d{2,4}(?:[ -]?\d{1,4})?" + E
        ),
        None,
        None,
    ),
]

RU_RULES = [
    (
        "SNILS",
        re.compile(D + r"\d{3}[- ]?\d{3}[- ]?\d{3}[- ]?\d{2}" + E),
        ids.is_valid_snils,
        re.compile(r"снилс|страхов", re.I),
    ),
    ("BANK_ACCOUNT_RU", re.compile(D + r"(?:[34]\d{19}|[34]\d{4}(?: \d{5}){3})" + E), None, None),
    ("INN", re.compile(D + r"(?:\d{12}|\d{10})" + E), ids.is_valid_inn, re.compile(r"\bинн\b", re.I)),
    ("ID", re.compile(D + r"\d{15}" + E), None, re.compile(r"огрнип|огрн", re.I)),
    ("ID", re.compile(D + r"\d{13}" + E), None, re.compile(r"огрн", re.I)),
    ("ID", re.compile(D + r"\d{16}" + E), None, re.compile(r"полис|омс", re.I)),
    ("PASSPORT_RU", re.compile(D + r"\d{2} ?\d{2}(?: ?№)? ?\d{6}" + E), None, None),
    (
        "PHONE",
        re.compile(r"(?<![\w+])(?:\+7|8|7)[\s(-]{0,2}\d{3}[\s)-]{0,2}\d{3}[\s-]?\d{2}[\s-]?\d{2}" + E),
        None,
        None,
    ),
]

UK = [
    ("NHS", re.compile(D + r"\d{3}[ -]?\d{3}[ -]?\d{4}" + E), ids.is_valid_nhs, re.compile(r"\bnhs\b", re.I)),
    (
        "NINO",
        re.compile(
            r"\b[A-CEGHJ-PR-TW-Za-ceghj-pr-tw-z][A-CEGHJ-NPR-TW-Za-ceghj-npr-tw-z] ?\d{2} ?\d{2} ?\d{2} ?[A-Da-d]\b"
        ),
        ids.is_valid_nino,
        None,
    ),
    (
        "PHONE",
        re.compile(r"(?<![\w+])(?:(?:\+|00)44 ?\(?0?\)? ?|\(?0)\d{2,4}\)?[ -]?\d{3,4}[ -]?\d{3,4}" + E),
        None,
        None,
    ),
    ("ADDRESS", re.compile(r"\b[A-Za-z]{1,2}\d[A-Za-z\d]? ?\d[A-Za-z]{2}\b"), None, None),  # postcode
    ("ACCOUNT", re.compile(r"(?<=sort code)[:\s]{1,3}(\d{2}-\d{2}-\d{2})\b", re.I), None, None),
    ("ACCOUNT", re.compile(r"(?:account number|account no\.?)[:\s]{1,3}(\d{8})\b", re.I), None, None),
    ("ID", re.compile(r"passport(?: number| no\.?)?[:\s]{1,3}(\d{9})\b", re.I), None, None),
    ("ID", re.compile(r"\b[A-Z9]{5}\d{6}[A-Z9]{2}\d[A-Z]{2}\b"), None, None),  # driving licence
]

# United States, from the public specifications (SSA, IRS, NANP, ABA, USPS Publication 28).
_SSN_SEP = r"[ \-]"
US = [
    (
        "ITIN",
        re.compile(D + r"9\d{2}" + _SSN_SEP + r"?\d{2}" + _SSN_SEP + r"?\d{4}" + E),
        ids.is_valid_itin,
        re.compile(r"\bitin\b|taxpayer", re.I),
    ),
    (
        "SSN",
        re.compile(D + r"\d{3}" + _SSN_SEP + r"\d{2}" + _SSN_SEP + r"\d{4}" + E),
        ids.is_valid_ssn,
        re.compile(r"\bssn\b|social security|\bss\s?#|\bsocial\b", re.I),
    ),
    ("SSN", re.compile(D + r"\d{9}" + E), None, re.compile(r"\bssn\b|social security|\bss\s?#", re.I)),
    (
        "PHONE",
        re.compile(
            r"(?<![\w+])(?:\+?1[ .\-]?)?(?:\(\d{3}\)[ .\-]?|\d{3}[ .\-])\d{3}[ .\-]\d{4}"
            r"(?:[ \t]*(?:x|ext\.?)[ \t]*\d{1,5})?" + E
        ),
        ids.is_valid_nanp,
        None,
    ),
    (
        "ACCOUNT",
        re.compile(D + r"\d{9}" + E),
        ids.is_valid_aba,
        re.compile(r"routing|\baba\b|\brtn\b|transit", re.I),
    ),
    (
        "ACCOUNT",
        re.compile(r"(?:account|acct)\.?(?:[ \t]+(?:number|no\.?|#))?[:\s#]{1,3}(\d{4,17})\b", re.I),
        None,
        None,
    ),
    (
        "ID",
        re.compile(
            r"(?:driver'?s?[ \t]+licen[cs]e|driving[ \t]+licen[cs]e|\bDL|\bCDL)(?:[ \t]+(?:number|no\.?|#))?"
            r"(?:[ \t]*\([A-Z]{2}\))?[:\s#.]{1,4}"
            r"(WDL[A-Z0-9]{9}|[A-Z]{0,3}[ \-]?\d[\d\- ]{3,16}\d|[A-Z]\d{3}[- ]?\d{3,4}[- ]?\d{2,4}[- ]?\d{0,3})\b",
            re.I,
        ),
        None,
        None,
    ),
    (
        "ID",
        re.compile(r"passport(?:[ \t]+(?:number|no\.?|#))?[:\s#]{1,3}([A-Z]?\d{8,9})\b", re.I),
        None,
        None,
    ),
]
# USPS state and territory abbreviations.
US_STATES = (
    "AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY "
    "NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY AS GU MP PR VI"
).split()
# Street suffixes: every primary name and standard abbreviation of USPS Publication 28,
# appendix C1, in title case or capitals.
_US_SUFFIX_WORDS = """
ALLEY ALY ANEX ANX ARCADE ARC AVENUE AVE BAYOU BYU BEACH BCH BEND BND BLUFF BLF BLUFFS BLFS BOTTOM BTM
BOULEVARD BLVD BRANCH BR BRIDGE BRG BROOK BRK BROOKS BRKS BURG BG BURGS BGS BYPASS BYP CAMP CP CANYON CYN CAPE CPE
CAUSEWAY CSWY CENTER CTR CENTERS CTRS CIRCLE CIR CIRCLES CIRS CLIFF CLF CLIFFS CLFS CLUB CLB COMMON CMN COMMONS CMNS
CORNER COR CORNERS CORS COURSE CRSE COURT CT COURTS CTS COVE CV COVES CVS CREEK CRK CRESCENT CRES CREST CRST
CROSSING XING CROSSROAD XRD CROSSROADS XRDS CURVE CURV DALE DL DAM DM DIVIDE DV DRIVE DR DRIVES DRS ESTATE EST
ESTATES ESTS EXPRESSWAY EXPY EXTENSION EXT EXTENSIONS EXTS FALL FALLS FLS FERRY FRY FIELD FLD FIELDS FLDS FLAT FLT
FLATS FLTS FORD FRD FORDS FRDS FOREST FRST FORGE FRG FORGES FRGS FORK FRK FORKS FRKS FORT FT FREEWAY FWY GARDEN GDN
GARDENS GDNS GATEWAY GTWY GLEN GLN GLENS GLNS GREEN GRN GREENS GRNS GROVE GRV GROVES GRVS HARBOR HBR HARBORS HBRS
HAVEN HVN HEIGHTS HTS HIGHWAY HWY HILL HL HILLS HLS HOLLOW HOLW INLET INLT ISLAND IS ISLANDS ISS ISLE JUNCTION JCT
JUNCTIONS JCTS KEY KY KEYS KYS KNOLL KNL KNOLLS KNLS LAKE LK LAKES LKS LAND LANDING LNDG LANE LN LIGHT LGT LIGHTS
LGTS LOAF LF LOCK LCK LOCKS LCKS LODGE LDG LOOP MALL MANOR MNR MANORS MNRS MEADOW MDW MEADOWS MDWS MEWS MILL ML MILLS
MLS MISSION MSN MOTORWAY MTWY MOUNT MT MOUNTAIN MTN MOUNTAINS MTNS NECK NCK ORCHARD ORCH OVAL OVERPASS OPAS PARK PARKS
PARKWAY PKWY PARKWAYS PASS PASSAGE PSGE PATH PIKE PINE PNE PINES PNES PLACE PL PLAIN PLN PLAINS PLNS PLAZA PLZ POINT
PT POINTS PTS PORT PRT PORTS PRTS PRAIRIE PR RADIAL RADL RAMP RANCH RNCH RAPID RPD RAPIDS RPDS REST RST RIDGE RDG
RIDGES RDGS RIVER RIV ROAD RD ROADS RDS ROUTE RTE ROW RUE RUN SHOAL SHL SHOALS SHLS SHORE SHR SHORES SHRS SKYWAY SKWY
SPRING SPG SPRINGS SPGS SPUR SPURS SQUARE SQ SQUARES SQS STATION STA STRAVENUE STRA STREAM STRM STREET ST STREETS
STS SUMMIT SMT TERRACE TER THROUGHWAY TRWY TRACE TRCE TRACK TRAK TRAFFICWAY TRFY TRAIL TRL TRAILER TRLR TUNNEL TUNL
TURNPIKE TPKE UNDERPASS UPAS UNION UN UNIONS UNS VALLEY VLY VALLEYS VLYS VIADUCT VIA VIEW VW VIEWS VWS VILLAGE VLG
VILLAGES VLGS VILLE VL VISTA VIS WALK WALKS WALL WAY WY WAYS WELL WL WELLS WLS AV
""".split()
_US_SUFFIX = (
    "(?:"
    + "|".join(alt for w in sorted(set(_US_SUFFIX_WORDS), key=lambda w: (-len(w), w)) for alt in (w.capitalize(), w))
    + ")"
)
_US_DIR = r"(?:N|S|E|W|NE|NW|SE|SW|North|South|East|West)"
_US_UNIT = r"(?:,?[ \t]+(?:Apt|Apartment|Suite|Ste|Unit|Bldg|Building|Fl|Floor|Rm|Room|#)\.?[ \t]*#?[A-Za-z0-9\-]{1,6})"
US_STREET = re.compile(
    r"(?<![\w])\d{1,6}[A-Z]?(?:[ \t]+" + _US_DIR + r"\.?)?(?:[ \t]+(?:[A-Z][\w'’\-]*|\d{1,3}(?:st|nd|rd|th))){1,4}"
    r"[ \t]+" + _US_SUFFIX + r"\.?(?:[ \t]+" + _US_DIR + r"\.?)?" + _US_UNIT + r"?(?![\w])"
)
US_PO_BOX = re.compile(r"\b(?:P\.?[ \t]?O\.?[ \t]?Box|PO Box|Post Office Box)[ \t]+\d{1,7}\b", re.I)
US_CITY_STATE_ZIP = re.compile(
    r"(?<![\w])(?:[A-Z][a-z'’\-.]+(?:[ \t]+[A-Z][a-z'’\-.]+){0,3},?[ \t]+)?(?:" + "|".join(US_STATES) + r")"
    r"[ \t]+\d{5}(?:-\d{4})?(?![\w-])"
)
US_ZIP_CTX = re.compile(r"(?:zip(?:[ \t]?code)?|postal code)[:\s#]{1,3}(\d{5}(?:-\d{4})?)\b", re.I)

# Network identifiers and secrets, from their public formats (RFC 791/4291/3986, IEEE 802,
# documented token prefixes of AWS, GitHub, GitLab, Slack, Stripe, Google, OpenAI-style keys,
# JSON Web Tokens and PEM private keys). Shared by both languages.
_IPV4_OCTET = r"(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)"
TECH = [
    ("IP", re.compile(r"(?<![\w.])" + _IPV4_OCTET + r"(?:\." + _IPV4_OCTET + r"){3}(?:/\d{1,2})?(?![\w.]|\.\d)")),
    (
        "IP",
        re.compile(
            r"(?<![\w:])(?:[0-9A-Fa-f]{1,4}:){7}[0-9A-Fa-f]{1,4}(?![\w:])"
            r"|(?<![\w:])(?:[0-9A-Fa-f]{1,4}:){1,6}:(?:[0-9A-Fa-f]{1,4}:){0,5}[0-9A-Fa-f]{1,4}(?![\w:])"
        ),
    ),
    ("MAC", re.compile(r"(?<![\w:-])[0-9A-Fa-f]{2}(?:([:-])[0-9A-Fa-f]{2})(?:\1[0-9A-Fa-f]{2}){4}(?![\w:-])")),
    ("URL", re.compile(r"(?<![\w@])(?:https?|ftp)://[^\s<>\"'«»()\[\]]{3,300}[^\s<>\"'«»()\[\].,;:!?]")),
    (
        "SECRET",
        re.compile(
            r"(?<![\w])(?:AKIA|ASIA)[0-9A-Z]{16}(?![\w])"  # AWS access key id
            r"|(?<![\w])gh[pousr]_[A-Za-z0-9]{36,255}(?![\w])"  # GitHub tokens
            r"|(?<![\w])github_pat_[A-Za-z0-9_]{22,255}(?![\w])"
            r"|(?<![\w])glpat-[A-Za-z0-9_\-]{20,}(?![\w])"  # GitLab
            r"|(?<![\w])xox[abposr]-[A-Za-z0-9\-]{10,250}(?![\w])"  # Slack
            r"|(?<![\w])(?:sk|rk|pk)_(?:live|test)_[A-Za-z0-9]{16,247}(?![\w])"  # Stripe
            r"|(?<![\w])AIza[0-9A-Za-z_\-]{35}(?![\w])"  # Google API key
            r"|(?<![\w])sk-(?:proj-|ant-)?[A-Za-z0-9_\-]{20,}(?![\w])"  # sk- style API keys
            r"|(?<![\w])eyJ[A-Za-z0-9_\-]{8,}\.eyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}(?![\w])"  # JWT
            r"|-----BEGIN (?:RSA |EC |OPENSSH |DSA |ENCRYPTED )?PRIVATE KEY-----[\s\S]{20,5000}?-----END (?:RSA |EC |OPENSSH |DSA |ENCRYPTED )?PRIVATE KEY-----"
        ),
    ),
]
# A value after a credential word: "password: Qwerty!23", "пароль — 7hG$2kLp", "api_key=...", "token: ...".
SECRET_CTX = re.compile(
    r"(?:\bpass(?:word|wd|code|phrase)?|\bpwd|\bпарол[ьяем]|\bpin(?:[ -]?code)?|\bпин(?:-?код)?|"
    r"\bapi[_ -]?key|\bsecret(?:[_ -]?key)?|\b(?:access|auth|bearer|refresh)?[_ -]?token|\bтокен|\bключ(?: API| доступа)?|"
    r"\bclient[_ -]?secret)"
    r"[\"']?[ \t]*(?:[:=—–-]|is|:=|равен|:)[ \t]*[\"'`«]?([^\s\"'`»,;]{4,200})",
    re.I,
)
# A login after a hint word: "login: ivan.petrov", "логин ivanov_88", "username=jsmith".
LOGIN_CTX = re.compile(
    r"(?:\blogin|\bлогин|\buser(?:[_ -]?name)?|\bник(?:нейм)?|\bучётн(?:ая|ой) запис[ьи]|\bучетн(?:ая|ой) запис[ьи]|\buid|\baccount)"
    r"[ \t]*(?:[:=—–-]|is)[ \t]*[\"'`«@]?([A-Za-z0-9][A-Za-z0-9._\-]{2,63})",
    re.I,
)
# An employee or customer number after a hint word.
STAFF_ID_CTX = re.compile(
    r"(?:\bemployee[ \t]+(?:id|no\.?|number)|\bstaff[ \t]+(?:id|no\.?|number)|\bcustomer[ \t]+(?:id|no\.?|number)|"
    r"\bтабельн\w*[ \t]+(?:номер|№)|\bтаб\.[ \t]*№|\bномер[ \t]+клиента|\bID[ \t]+клиента|\bличн\w+[ \t]+номер)"
    r"[ \t:#№]{0,4}([A-ZА-Я]{0,4}[-‐]?\d[\d\-]{2,15})",
    re.I,
)

# Organisations.
_OPF = LEGAL_FORM_RU_RE
RU_ORG = [
    re.compile(_OPF + r"\s*«[^»\n]{1,80}»"),
    re.compile(r"(?<![\w-])ИП\s*«[^»\n]{1,80}»"),  # a trade name of a sole proprietor
    re.compile(_OPF + r"\s*\"[^\"\n]{1,80}\""),
    re.compile(_OPF + r"[ \t]+[А-ЯЁ][\w-]{1,40}(?:[ \t]+[А-ЯЁ][\w-]{1,40}){0,2}"),
]
# a UK surname, also "O'Brien", "McDonald", "MacLeod" and double-barrelled ones
_UK_SURNAME = r"(?:[A-Z]['’])?(?:Ma?c)?[A-Z][a-z'’-]{1,30}(?:-[A-Z][a-z'’-]{1,30})?"
UK_ORG = [
    re.compile(
        r"\b(?!(?:Employer|Dear|Signed|Re|The|Our|Your|To|From|By|At|For)\b)"
        r"(?:[A-Z][\w&'’-]{0,40}(?:,? (?:and |& )?)){1,4}(?:Ltd|Limited|LLP|LLC|PLC|plc|Inc|Group|Partners|Associates)\b\.?"
    ),
    re.compile(r"\b[A-Z][A-Z&'’-]{1,40}(?: [A-Z&'’-]{1,40}){0,4} (?:LIMITED|LTD|LLP|PLC)\b"),
    # family firms: "Lewis and Sons", "Hale & Co"
    re.compile(r"\b[A-Z][a-z'’-]{1,30}(?:-[A-Z][a-z'’-]{1,30})? (?:and|&) (?:Sons|Daughters|Co)\b\.?"),
    # UK firm names such as "Wright, Middleton and Francis", "Chadwick, O'Brien and McDonald"
    re.compile(rf"\b{_UK_SURNAME}, {_UK_SURNAME} (?:and|&) {_UK_SURNAME}(?![\w'’])"),
    # hospitals with the town in the name: "General Hospital, Shirleyborough",
    # "University Hospital Stephanietown", "Royal Infirmary of Bath"
    re.compile(
        r"\b(?!(?:The|At|In|To|From|Dear|Our|Your|Re)\b)(?:[A-Z][\w'’-]+[ \t]+){1,3}(?:Hospital|Infirmary)\b"
        r"(?:(?:[ \t]+of|,)?[ \t]+(?!(?:Number|No|Ref|Reference|Tel|Telephone|Phone|Email|Fax|Address|Record|Records)\b)"
        r"(?:[A-Z][\w'’-]+[ \t]+)?[A-Z][\w'’-]+)?"
    ),
]

# A sole proprietor (ИП) is a person, not an organisation.
_RU_WORD = r"[А-ЯЁ][а-яё]{1,30}(?:-[А-ЯЁ][а-яё]{1,30})?"
RU_IP = re.compile(r"\bИП[ \t]+(" + _RU_WORD + r"(?:[ \t]+(?:[А-ЯЁ]\.[ \t]?[А-ЯЁ]\.|" + _RU_WORD + r")){0,2})")
# A name after a title, including initials: "Mr John Smith", "Dr A Patel", "Mr J. Smith".
_EN_WORD = r"(?:[A-Z][\w'’-]{1,40}|[a-z][A-Z][a-z'’-]{1,40})"  # also a typo that swaps the first two letters
TITLED = re.compile(
    r"\b(?:Mr|Mrs|Ms|Miss|Dr|Sir|Lady|Prof)\.?[ \t]+((?:[A-Z]\.?[ \t]{0,2}){0,3}"
    + _EN_WORD
    + r"(?:[ \t]+"
    + _EN_WORD
    + r"){0,2})"
)
# Initials next to a capitalised word are a person even when the surname has a typo
# ("А.О. Нкионовой", "Петров И.И.", "V. Rcie", "L. Talyor").
RU_INITIALS_NAME = re.compile(
    r"(?<![\w.])(?:[А-ЯЁ]\.[ \t]?[А-ЯЁ]\.[ \t]?" + _RU_WORD + r"|" + _RU_WORD + r"[ \t]+[А-ЯЁ]\.[ \t]?[А-ЯЁ]\.)(?![\w])"
)
EN_INITIALS_NAME = re.compile(
    r"(?<![\w.])(?:[A-Z]\.[ \t]?){1,2}((?:[A-Z][a-z'’]{1,30}|[a-z][A-Z][a-z'’]{1,30})(?:-[A-Z][a-z'’]{1,30})?)(?![\w])"
)
# A person named by context: "chaired by Leon Ford", "point of contact is Glen Bailey",
# "site passes for Glen Wright and Owen Cook", and list entries "Colin Llody, born 26/07/1965".
_EN_FULL_NAME = r"[A-Z][a-z'’-]{1,30}(?:[ \t]+[A-Z][a-z'’-]{1,30}){1,2}"
EN_CONTEXT_NAME = re.compile(
    r"(?:\b(?:chaired|signed|prepared|approved|witnessed|countersigned|reviewed) by|\bcontact is|\bpasses for|\bpass for)[ \t]+"
    r"(" + _EN_FULL_NAME + r")(?:[ \t]+and[ \t]+(" + _EN_FULL_NAME + r"))?"
)
EN_BORN_NAME = re.compile(r"(?m)^(?:[ \t]*\d{1,3}\.)?[ \t]*(" + _EN_FULL_NAME + r"),[ \t]+born\b")
# The organisation on the line under the addressee in a UK letter: "Mr Ross Harvey\nThomas and Sons\n72 Brown Manor".
EN_ADDRESSEE_ORG = re.compile(
    r"(?m)^(?:Mr|Mrs|Ms|Miss|Dr|Sir|Lady|Prof)\.?[ \t]+[^\n]{2,60}\n([A-Z][\w'’&-]*(?:[ \t]+(?:[A-Z][\w'’&-]*|and|&|of))*)[ \t]*\n[ \t]*\d"
)
# A word after an initial that is not a surname: "Appendix A. The", "Plan B. Please".
_NOT_SURNAME_EN = frozenset(
    """the this that these those their there they then we our you your he she his her it its in on at
    for from to by with and or but if as of please dear yours signed sign date dated ref re see note notes
    section clause part schedule appendix annex total street road lane avenue page item no all any
    a an is are was were be been has have had will shall may must can new old same such""".split()
)
# A medical or HR record name: "LAWRENCE, Maureen" at the start of a line or after a colon.
SURNAME_FIRST_EN = re.compile(r"(?:^|(?<=:)[ \t]{0,3}|(?<=\n))([A-Z][A-Z'’-]{2,30}, [A-Z][a-z'’-]{1,30})(?![\w])", re.M)
# A firm named after partners on the first lines of a letterhead: "Adams-O'Brien".
LETTERHEAD_FIRM_EN = re.compile(r"\A\s*(?:[^\n]*\n\s*)?([A-Z][a-z'’]+(?:-[A-Z][A-Za-z'’]+)+)[ \t]*$", re.M)
# The addressee organisation in a Russian business letter: the line after "Генеральному директору"
# (unless it is a person with initials), and "работает в ... в должности".
RU_ADDRESSEE_ORG = re.compile(
    r"(?m)^(?:Генеральному директору|Исполнительному директору|Директору|Руководителю|Председателю правления|"
    r"Председателю|Начальнику|Управляющему)(?:[ \t]*\n[ \t]*|[ \t]+)([^\n]{3,80}?)[ \t]*$"
)
# The organisation heading an order: "СК Согласие\n\nПРИКАЗ № 359-к".
RU_ORDER_HEAD_ORG = re.compile(r"\A[ \t]*([^\n]{2,80}?)[ \t]*\n\s*(?:ПРИКАЗ|РАСПОРЯЖЕНИЕ|ПОСТАНОВЛЕНИЕ)\b")
RU_WORKPLACE_ORG = re.compile(r"\bработа(?:ет|л|ла)[ \t]+в[ \t]+([А-ЯЁ«\"][^\n,.;]{2,60}?)[ \t]+в[ \t]+должности\b")

# A Russian passport written in two parts: "серия 45 10 номер 123456", "серии 4510 № 123456".
RU_PASSPORT_SPLIT = re.compile(r"сери[яи][:\s]{1,3}(\d{2} ?\d{2})[,\s]{1,3}(?:номер|№)[:\s]{1,3}(\d{6})\b", re.I)

# Date of birth, recognised by context.
_MONTHS = r"(?:January|February|March|April|May|June|July|August|September|October|November|December|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)"
_DATE = (
    r"(?:\d{1,2}[./-]\d{1,2}[./-]\d{2,4}|\d{4}-\d{2}-\d{2}"
    r"|\d{1,2}(?:st|nd|rd|th)? " + _MONTHS + r",? \d{4}|" + _MONTHS + r" \d{1,2}(?:st|nd|rd|th)?,? \d{4}"
    r"|«?\d{1,2}»? [а-я]{3,8} \d{4}(?: г\.)?)"
)
DOB = [
    re.compile(
        r"(?:рождения|родил(?:ся|ась)|\bд\.\s?р\.|\bДР\b|\bр\.|born|\bDOB\b|D\.O\.B\.?|date of birth|birth ?date)[:\s,]{0,4}(?:on\s+)?("
        + _DATE
        + ")",
        re.I,
    ),
    re.compile("(" + _DATE + r")\s{0,2}(?:г\.\s?р\.|года рождения)"),
]

# Any date or time, for the broad taxonomy (Engine(mask_dates=True)); without it these hits
# are dropped by the pipeline, as document dates are not personal data on their own.
_RU_MONTHS = (
    r"(?:январ[ьяе]|феврал[ьяе]|марта?|марте|апрел[ьяе]|ма[йяе]|июн[ьяе]|июл[ьяе]|августа?|августе"
    r"|сентябр[ьяе]|октябр[ьяе]|ноябр[ьяе]|декабр[ьяе])"
)
_EN_MONTHS_FULL = r"(?:January|February|March|April|May|June|July|August|September|October|November|December)"
DATE_ANY = [
    re.compile(r"(?<![\w.])\d{1,2}[./]\d{1,2}[./](?:\d{4}|\d{2})(?![\w.]\d)(?:\s?г(?:\.|ода)?)?"),
    re.compile(r"(?<![\w-])\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2})?)?(?![\w-])"),
    re.compile(r"(?<!\w)«?\d{1,2}»?\s" + _RU_MONTHS + r"(?:\s\d{4}(?:\s?(?:г\.|года|году))?)?(?!\w)", re.I),
    re.compile(r"(?<!\w)" + _RU_MONTHS + r"\s\d{4}(?:\s?(?:г\.|года|году))?(?!\w)", re.I),
    re.compile(r"(?<!\w)(?:в\s)?\d{4}\s?(?:г\.|году|года)(?!\w)"),
    re.compile(r"(?<!\w)\d{1,2}(?:st|nd|rd|th)?\s(?:of\s)?" + _EN_MONTHS_FULL + r"(?:,?\s\d{4})?(?!\w)"),
    re.compile(r"(?<!\w)" + _EN_MONTHS_FULL + r"\s\d{1,2}(?:st|nd|rd|th)?(?:,?\s\d{4})?(?!\w)"),
    re.compile(r"(?<!\w)" + _EN_MONTHS_FULL + r"\s\d{4}(?!\w)"),
    re.compile(r"(?<![\w:.])(?:[01]?\d|2[0-3]):[0-5]\d(?::[0-5]\d)?(?:\s?(?:am|pm|a\.m\.|p\.m\.))?(?![\w:.]\d)", re.I),
    re.compile(r"(?<![\w:])(?:1[0-2]|0?[1-9])\s?(?:am|pm|a\.m\.|p\.m\.)(?!\w)", re.I),
]

# A long digit sequence with any separators is almost always an identifier in documents,
# even when its checksum fails (a typo) or it is written with dots.
LONG_NUMBER = re.compile(r"(?<![\w.])\d(?:[ .\-]?\d){8,24}(?![\w])")
# An identifier written in words: at least six digits in a row.
_RU_DIGITS = r"(?:ноль|нуль|один|одна|два|две|три|четыре|пять|шесть|семь|восемь|девять)"
_EN_DIGITS = r"(?:zero|oh|one|two|three|four|five|six|seven|eight|nine)"
WORD_NUMBER = {
    RU: re.compile(r"\b" + _RU_DIGITS + r"(?:[\s,.\-]{1,4}" + _RU_DIGITS + r"){5,24}\b", re.I),
    EN_GB: re.compile(r"\b" + _EN_DIGITS + r"(?:[\s,.\-]{1,4}" + _EN_DIGITS + r"){5,24}\b", re.I),
}
UK_IBAN_LOOSE = re.compile(r"\bGB\d{2}[ .]?[A-Z]{4}(?:[ .]?\d{4}){3}[ .]?\d{2}\b", re.I)
NINO_LOOSE = re.compile(r"\b[A-CEGHJ-PR-TW-Z][A-CEGHJ-NPR-TW-Z][ .]?\d{2}[ .]?\d{2}[ .]?\d{2}[ .]?[A-D]\b", re.I)

_PASSPORT_CTX = re.compile(r"паспорт|серия|сер\.|№", re.I)
_INN_CTX = re.compile(r"ИНН|налогоплательщик", re.I)


# Numbers of banks and companies in public registers are not personal data:
# a bank code (БИК) and a Companies House number.
_REGISTRY_CTX = re.compile(
    r"(?:\bБИК|company (?:number|no\.?|registration number)|registered in [A-Za-z ]{3,30}? no\.?)[:\s]*$", re.I
)


def registry_number(text: str, start: int, end: int) -> bool:
    """True if text[start:end] is a bare number right after a bank-code or company-number label."""
    return bool(re.fullmatch(r"[\d ]{6,12}", text[start:end])) and bool(
        _REGISTRY_CTX.search(text[max(0, start - 40) : start])
    )


def find(text: str, lang: str) -> list[Hit]:
    """All rule hits in ``text``; ``lang`` is "ru" or "en-GB"."""
    hits: list[Hit] = []
    taken: list[tuple[int, int]] = []
    for etype, rx, valid, ctx in COMMON + (RU_RULES if lang == RU else UK + (US if US_ENABLED else [])):
        for m in rx.finditer(text):
            s, e = m.span(1) if m.groups() and m.group(1) else m.span()
            if any(s < te and ts < e for ts, te in taken):
                continue
            v = text[s:e]
            left = text[max(0, s - 40) : s]
            if ctx is not None and valid is None and not ctx.search(left):
                continue  # a pattern without a checksum is used only with a hint word nearby
            if valid and not valid(v) and not (ctx and ctx.search(left)):
                continue
            if (
                etype == "INN"
                and len(re.sub(r"\D", "", v)) == 10
                and _PASSPORT_CTX.search(left)
                and not _INN_CTX.search(left)
            ):
                continue
            if etype == "PASSPORT_RU" and " " not in v and not _PASSPORT_CTX.search(left):
                continue
            hits.append(Hit(etype, s, e))
            taken.append((s, e))
    for rx in RU_ORG if lang == RU else UK_ORG:
        for m in rx.finditer(text):
            hits.append(Hit("ORG", m.start(), m.end()))
    if lang == RU:
        for m in RU_IP.finditer(text):
            hits.append(Hit("PERSON", m.start(1), m.end(1)))
        for m in RU_INITIALS_NAME.finditer(text):
            hits.append(Hit("PERSON", m.start(), m.end()))
        for m in RU_ADDRESSEE_ORG.finditer(text):
            if not re.search(r"[А-ЯЁ]\.", m.group(1)):
                hits.append(Hit("ORG", m.start(1), m.end(1)))
        for m in RU_WORKPLACE_ORG.finditer(text):
            hits.append(Hit("ORG", m.start(1), m.end(1)))
        head_ru = RU_ORDER_HEAD_ORG.search(text)
        if head_ru and not re.search(r"\d|[А-ЯЁ]\.", head_ru.group(1)):
            hits.append(Hit("ORG", head_ru.start(1), head_ru.end(1)))
        for m in RU_PASSPORT_SPLIT.finditer(text):
            hits.append(Hit("PASSPORT_RU", m.start(1), m.end(1)))
            hits.append(Hit("PASSPORT_RU", m.start(2), m.end(2)))
    else:
        for m in TITLED.finditer(text):
            hits.append(Hit("PERSON", m.start(1), m.end(1)))
        for m in EN_INITIALS_NAME.finditer(text):
            if m.group(1).lower() not in _NOT_SURNAME_EN:
                hits.append(Hit("PERSON", m.start(), m.end()))
        for m in SURNAME_FIRST_EN.finditer(text):
            if m.group(1).split(", ")[1].lower() not in _NOT_SURNAME_EN:
                hits.append(Hit("PERSON", m.start(1), m.end(1)))
        head = LETTERHEAD_FIRM_EN.search(text)
        if head:
            hits.append(Hit("ORG", head.start(1), head.end(1)))
        for m in EN_CONTEXT_NAME.finditer(text):
            for g in (1, 2):
                if m.group(g):
                    hits.append(Hit("PERSON", m.start(g), m.end(g)))
        for m in EN_BORN_NAME.finditer(text):
            hits.append(Hit("PERSON", m.start(1), m.end(1)))
        for m in EN_ADDRESSEE_ORG.finditer(text):
            if m.group(1).lower() not in _NOT_SURNAME_EN:
                hits.append(Hit("ORG", m.start(1), m.end(1)))
    if TECH_ENABLED:
        for etype, rx in TECH:
            for m in rx.finditer(text):
                hits.append(Hit(etype, m.start(), m.end()))
        for rx, etype in ((SECRET_CTX, "SECRET"), (LOGIN_CTX, "USERNAME"), (STAFF_ID_CTX, "ID")):
            for m in rx.finditer(text):
                if etype == "USERNAME" and "@" in text[m.start(1) : m.end(1) + 1]:
                    continue  # an email after "login:" is found as an email
                hits.append(Hit(etype, m.start(1), m.end(1)))
    if lang != RU and US_ENABLED:
        for rx in (US_STREET, US_PO_BOX, US_CITY_STATE_ZIP):
            for m in rx.finditer(text):
                hits.append(Hit("ADDRESS", m.start(), m.end()))
        for m in US_ZIP_CTX.finditer(text):
            hits.append(Hit("ADDRESS", m.start(1), m.end(1)))
    for rx in DOB:
        for m in rx.finditer(text):
            hits.append(Hit("DATE_OF_BIRTH", m.start(1), m.end(1)))
    for rx in DATE_ANY:
        for m in rx.finditer(text):
            hits.append(Hit("DATE", m.start(), m.end()))
    for m in WORD_NUMBER[lang].finditer(text):
        hits.append(Hit("ID", m.start(), m.end()))
    if lang == EN_GB:
        for rx, t in ((UK_IBAN_LOOSE, "IBAN"), (NINO_LOOSE, "NINO")):
            for m in rx.finditer(text):
                hits.append(Hit(t, m.start(), m.end()))
    for m in LONG_NUMBER.finditer(text):
        if registry_number(text, m.start(), m.end()):
            continue
        # Keep the party number separate from the following bank account.
        if (
            lang == RU
            and re.match(r"\d[ \t]", m[0])
            and re.search(r"(?i)\bсторон[ыае][ \t]+$", text[max(0, m.start() - 20) : m.start()])
            and len(re.sub(r"\D", "", m[0])) == 21
        ):
            hits.append(Hit("BANK_ACCOUNT_RU", m.start() + 2, m.end()))
            continue
        if not any(h.start <= m.start() and m.end() <= h.end for h in hits):
            hits.append(Hit("ID", m.start(), m.end()))
    return hits
