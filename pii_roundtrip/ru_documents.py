"""Field boundaries, OCR normalization and NER filters for Russian documents."""

import re
import unicodedata
from collections.abc import Iterator

SEP = r"[ \t./-]{0,4}"
SERIES = rf"\d{{2}}{SEP}\d{{2}}"
NUMBER = rf"\d{{3}}{SEP}\d{{3}}"
PASSPORT = re.compile(
    rf"(?i)(?:\bпаспорт\w*\b[^\d\n;|]{{0,52}}?|\bсери[яию]\s+(?:и\s+)?номер[ :№|\t]*|"
    rf"\bсери[яию]\b[ :№|]*)"
    rf"(?P<value>{SERIES}{SEP}(?:[,;|]?[ \t]*(?:№|номер|ном\.?|N)[ :№\t./-]*)?{NUMBER})(?!\d)"
)
# Require explicit groups for passport numbers without a field label.
PASSPORT_GROUPS = re.compile(r"(?<!\d)(?:\d{2}[ .-]\d{2}[ .-]+(?:№[ .-]*)?|\d{4}[ .-]*№[ .-]*)\d{6}(?!\d)")
ACCOUNT = re.compile(r"(?<!\d)(?:(?:\d[ -]?){19}\d|(?:\d{5}[ .-]{1,3}){3}\d{5}|(?:\d{4}[ .-]{1,3}){4}\d{4})(?!\d)")
SETTLEMENT = r"(?:г(?:ор)?\.|город|клх\.?|свх\.?|пгт\.?|пос\.|п\.|ст\.|к\.|с\.|д\.|дер\.|село|пос[её]лок|деревня|х\.)"
STREET = r"(?:ул\.|улица|пр\.|пр-т\.?|пр-кт\.?|просп(?:\.|ект)|алл(?:\.|ея)|бул(?:\.|ьвар)|б-р\.?|наб(?:\.|ережная)|ш(?:\.|оссе)|пер(?:\.|еулок)|пл(?:\.|ощадь)|проезд|пр-д\.?)"
# Apply narrower matches to the original text after the detector spans have been merged.
PUBLIC_REGISTRY = re.compile(
    r"(?i)\b(?:БИК[ \t:№]*(?=\d{9}(?!\w))|ОГРН(?:ИП)?[ \t:№]*(?=(?:\d{15}|\d{13})(?!\w)))(\d+)"
)
ISSUE_DATE = re.compile(r"(?i)\bвыдан(?:а|о)?[ \t:]*$")
FULL_ADDRESS = re.compile(
    rf"(?i)(?<!\w)((?:\d{{6}},[ \t]*)?(?:{SETTLEMENT}[ \t]+[^,;\n|]{{1,75}},[ \t]*)?"
    rf"{STREET}[ \t]*[^,;\n|]{{1,75}}?,?[ \t]+(?:д\.|дом)[ \t]*\d+[\w/-]*"
    r"(?:[ ,\t]+(?:к\.|корп(?:\.|ус)|стр(?:\.|оение)|кв(?:\.|артира)|оф(?:\.|ис)|"
    r"пом(?:\.|ещение))[\t ]*[\w/-]+){0,5}(?:,[ \t]*\d{6}\b)?)"
)
ORG_BEFORE_INN = re.compile(
    r"(?i)\b(?:агент(?:а|ом)?|(?:по[ \t]+)?реквизитам)[ \t:]+" r"((?-i:[А-ЯЁA-Z«\"][^\r\n,;|]{1,89}?))(?=,[ \t]*ИНН\b)"
)
ORG_LETTERHEAD = re.compile(
    rf"\A[ \t]*([А-ЯЁA-Z][^\r\n,;|]{{1,79}}?)[ \t]*\r?\n[ \t]*"
    rf"(?={SETTLEMENT}[ \t]+[^\r\n]{{3,150}}\r?\n[ \t]*ИНН\b)"
)
ORG_ABOVE_SIGNATURE = re.compile(
    r"(?im)^[ \t]*(?:генеральному[ \t]+)?(?:директору|руководителю|председателю|начальнику)"
    r"(?:[ \t]*\r?\n[ \t]*|[ \t]+)((?-i:[А-ЯЁA-Z«\"][^\r\n;|]{1,79}?))[ \t]*\r?\n"
    r"(?=[ \t]*(?-i:[А-ЯЁ]\.[ \t]*[А-ЯЁ]\.[ \t]*[А-ЯЁ]))"
)
SHARED_FIELDS = (
    ("ADDRESS", FULL_ADDRESS),
    ("ORG", ORG_BEFORE_INN),
    ("ORG", ORG_LETTERHEAD),
    ("ORG", ORG_ABOVE_SIGNATURE),
)


# The Natasha adapter also accepts OCR variants in normalized text.
HOUSE = r"(?:д\.|дом)\s*\d+[\w/-]*"
UNIT = r"(?:к\.|корп(?:\.|ус)|стр(?:\.|оение)|кв(?:\.|артира)|оф(?:\.|ис)|пом(?:\.|ещение)|лит(?:\.|ера))"
ADDRESS = re.compile(
    rf"(?i)(?<!\w)(?:\d{{6}},[ \t]*)?(?:{SETTLEMENT}[ \t]+[^\n;|]{{1,75}}?,[ \t]*)?"
    rf"{STREET}[ \t]*[^,;\n|]{{1,75}}?,?[ \t]+{HOUSE}"
    rf"(?:[ ,\t]+{UNIT}[ \t]*[\w/-]+){{0,5}}(?:,[ \t]*\d{{6}}\b)?"
)
ADDRESS_PART = re.compile(
    rf"(?i)(?<![\w.])(?:\d{{6}},[ \t]*(?!(?:ОГРН|ИНН|КПП|БИК|СНИЛС|выдан)\b)(?=(?-i:[А-ЯЁ])|{SETTLEMENT}\s|{STREET}\s)|"
    rf"(?:г\.|город|пос\.|обл\.|район|{STREET})[ \t]*(?![а-яё]\.)(?=[а-яё]|\d))"
    r"[^\n|;]{1,150}?(?=,?\s+(?:тел(?:\.|ефон)|факс|e-mail|ИНН|КПП|СНИЛС|паспорт|или\b|в лице\b|по договору\b)|"
    r"(?<!\b[а-я])(?<!\bул)(?<!\bпр)(?<!\bпер)(?<!\bнаб)(?<!\bбул)(?<!\bалл)(?<!\bобл)(?<!\bпос)(?<!\bстр)(?<!\bкв)(?<!\bкорп)\.(?:\s+[А-ЯЁ]|$)|[;\n|]|\s+«?\d{1,2}»?\s+[а-яё]{3,10}\s+\d{4}\b|$)"
)
NAME = r"(?:[А-ЯЁ][а-яё]+|[а-яё][А-ЯЁ][а-яё]*)(?:-[А-ЯЁ][а-яё]+)?"
INITIALS = r"[А-ЯЁ]\.[ \t]*[А-ЯЁ]\."
PREFIX = r"(?i:сообщить|уведомить|письмо|передать|направить|адресат|директор|руководитель|подписал[аи]?|ответственный|исполнитель|представитель|гражданин|гражданка)"
SURNAME = rf"(?:{NAME}|[А-ЯЁ][а-яёА-ЯЁ-]{{2,}})"
INITIAL_NAME = re.compile(rf"(?<!\w)(?:{INITIALS}[ \t]*{SURNAME}\b|(?!{PREFIX}\b){SURNAME}[ \t]*{INITIALS})")
ONE_INITIAL = re.compile(rf"(?<![\w/-])(?:[А-ЯЁ]\.[ \t]*{NAME}\b|(?!{PREFIX}\b){NAME}[ \t]+[А-ЯЁ]\.)(?!\w)")
FULL_NAME = re.compile(
    rf"(?<!\w){SURNAME}[ \t]+{SURNAME}[ \t]+{SURNAME}" r"(?i:вич|вна|вичу|вны|вича|вне|вной|вичем|ична|ичу|инична)\b"
)
PERSON_FIELD = re.compile(
    rf"(?<!\w)(?P<value>{NAME}[ \t]+{NAME}[ \t]+{NAME})"
    r"(?=,[ \t]*(?i:дата\s+рождения|паспорт|тел\.|родил|СНИЛС|\d{2}[./]\d{2}[./]\d{4}\s*г\.р\.))"
)
ORG_LINE = r"[А-ЯЁA-Z][^;\n|]{0,119}?"
LETTERHEAD = re.compile(
    rf"(?m)^[ \t]*(?P<value>{ORG_LINE})[ \t]*\r?\n"
    rf"(?=[ \t]*(?:\s*(?:ПРИКАЗ|РАСПОРЯЖЕНИЕ)\s+№|{SETTLEMENT}[ \t]+[^\n|]{{2,160}}\n[ \t]*ИНН\b))"
)
RECIPIENT = re.compile(
    rf"(?im)^[ \t]*(?:генеральному[ \t]+)?(?:директору|руководителю|председателю|начальнику)(?:[ \t]*\r?\n|[ \t]+)"
    rf"[ \t]*(?P<value>(?-i:{ORG_LINE}))[ \t]*\r?\n(?=[ \t]*(?-i:{INITIALS}|{NAME}\s+{INITIALS}))"
)
ORG_FIELD = re.compile(
    rf"(?i)\b(?:агент(?:а|ом)?|(?:по\s+)?реквизитам|поставщик|заказчик|исполнитель|получатель|компания)"
    rf"[ \t:]+(?P<value>(?-i:{ORG_LINE}))(?=,[ \t]*ИНН\b)"
)
WORKPLACE = re.compile(
    rf"(?i)\b(?:работа(?:ет|ют|л[аи]?)|трудится|трудоустроен[аы]?)[ \t]+в[ \t]+"
    rf"(?P<value>(?-i:{ORG_LINE}))(?=[ \t]+(?:в|на)[ \t]+должности\b)"
)
ORG_QUOTED = re.compile(r'\b(?:ИП|НПО|РАО|ГАУЗ|НПФ|АНО|ГК|ФГУП|НКО)[ \t]+(?:«[^»\n|]+»|"[^"\n|]+")')
PARTNERS = re.compile(rf"\b{NAME}[ \t]+(?:и[ \t]+[Пп]артн[её]ры|Групп|Инк)\b")


def _ocr_forms(word: str) -> Iterator[str]:
    """Allow one adjacent letter transposition in OCR output."""
    yield word
    if len(word) >= 5:
        for i in range(len(word) - 1):
            yield word[:i] + word[i + 1] + word[i] + word[i + 2 :]


DIAGNOSIS = "(?:" + "|".join(_ocr_forms("диагноз")) + ")"
INDIRECT = re.compile(
    rf"(?i)\b(?:(?:(?:основной|клинический|заключительный)[ \t]+)?{DIAGNOSIS}"
    r"(?:[ \t]+[а-яё-]+){0,2}[ \t]*[:|]|"
    r"(?:заявител(?:ь|ьница)|пациент(?:ка)?|сотрудни(?:к|ца)|работни(?:к|ца))"
    r"[ \t]*[—:-][ \t]*(?=(?:единственн\w*|бывш\w*|победител\w*|лауреат\w*|чемпион\w*)\b)"
    r"(?!\w+[ \t]+(?:поставщик|участник|исполнитель|подрядчик)\b))"
    r"[ \t]*(?P<value>[^\r\n;|]+?)(?=(?<!\bг)(?<!\bпос)(?<!\bд)(?<!\bс)[.!?](?:\s|$)|[\r\n;|]|$)"
)

MONTH = (
    r"(?:январ[ьяею]|феврал[ьяею]|март[аеу]?|апрел[ьяею]|ма[яйею]|ию[нл][ьяею]|"
    r"август[аеу]?|(?:сентябр|октябр|ноябр|декабр)[ьяею])\b"
)
DATE_VALUE = (
    r"(?:\d{1,2}[./-]\d{1,2}[./-](?:\d{4}|\d{2})|\d{4}-\d\d-\d\d|"
    rf'[«"]?\d{{1,2}}[»"]?\s+{MONTH}(?:\s+\d{{4}})?|{MONTH}\s+\d{{4}})(?!\d)'
)
BIRTH_WORD = "(?:" + "|".join(_ocr_forms("рождения")) + ")"
BIRTH_PREFIX = re.compile(
    rf"(?i)\b(?:дат[ауы]\s+{BIRTH_WORD}|год\s+{BIRTH_WORD}|родил(?:ся|ась)|"
    rf"рожд[её]на?|д\.\s*р\.|ДР\b)[\s:—-]*(?P<value>{DATE_VALUE}|(?:19|20)\d{{2}}\b)"
)
BIRTH_SUFFIX = re.compile(rf"(?i)(?<!\d)(?:{DATE_VALUE}|(?:19|20)\d{{2}})(?=\s*(?:г\.\s*р\.|год[а]?\s+{BIRTH_WORD}\b))")


# A city and date under a contract heading identify the place of signing.
SIGNING_PLACE = re.compile(
    r"(?im)^[ \t]*(?:договор|контракт|(?:дополнительное[ \t]+)?соглашение|акт|протокол)\b"
    r"[^:\r\n]{0,180}\r?\n(?:[ \t]*\r?\n)*[ \t]*"
    r"(?P<place_date>(?:г\.|город)[ \t]+(?-i:[А-ЯЁ][а-яё][а-яёА-ЯЁ-]*(?:[ \t]+[А-ЯЁ][а-яё][а-яёА-ЯЁ-]*)?)"
    r"(?:[ \t]+\([а-яё.-]+\))?"
    rf'[ \t]+(?:[«"]?\d{{1,2}}[»"]?[ \t]+{MONTH}[ \t]+\d{{4}}|'
    r"\d{1,2}[./-]\d{1,2}[./-]\d{4})[ \t]*(?:г\.|года)?)[ \t]*\r?$"
)
FIELDS = (
    ("QUASI", INDIRECT),
    ("DATE_OF_BIRTH", BIRTH_PREFIX),
    ("DATE_OF_BIRTH", BIRTH_SUFFIX),
    ("PASSPORT_RU", PASSPORT),
    ("PASSPORT_RU", PASSPORT_GROUPS),
    ("BANK_ACCOUNT_RU", ACCOUNT),
    ("PERSON", INITIAL_NAME),
    ("PERSON", ONE_INITIAL),
    ("PERSON", FULL_NAME),
    ("PERSON", PERSON_FIELD),
    ("ORG", WORKPLACE),
    ("ORG", LETTERHEAD),
    ("ORG", RECIPIENT),
    ("ORG", ORG_FIELD),
    ("ORG", ORG_QUOTED),
    ("ORG", PARTNERS),
)


def address_end(text: str, start: int, end: int) -> int:
    """Stop a labelled address before the next sentence."""
    match = ADDRESS.search(text, start, end)
    if match and re.match(r"[ \t]*\.(?:\s|$)", text[match.end() : end]):
        return match.end()
    return end


def document_fields(text: str) -> Iterator[tuple[int, int, str]]:
    """Find sensitive values in normalized document text."""
    for kind, rule in FIELDS:
        for hit in rule.finditer(text):
            start, end = hit.span("value" if "value" in rule.groupindex else 0)
            if kind == "PERSON" and (
                title := re.match(
                    r"(?i)(?:уважаем(?:ый|ая)|господин|госпожа|директор|руководитель|исполнитель|предоставить|выдана?)[ \t]+",
                    text[start:end],
                )
            ):
                start += title.end()
            yield start, end, kind
    addresses = list(ADDRESS.finditer(text))
    for hit in addresses:
        yield *hit.span(), "ADDRESS"
    for hit in ADDRESS_PART.finditer(text):
        if any(a.start() <= hit.start() < a.end() for a in addresses):
            continue
        yield *hit.span(), "ADDRESS"
    yield from labelled_fields(text)


# Suppress a predicted service word only when its context matches as well.
_CONTEXTS = {
    "приложение": r"(?:№|к\b)",
    "приказ": r"№",
    "контактное": r"лицо\b",
    "ответственным": r"назначен[аы]?\b",
    "заработная": r"плата\b",
    "сторона": r"\d+[ \t]*:",
    "прошу": r"(?:предоставить|направить|рассмотреть|согласовать)\b",
    "оплату": r"(?:сч[её]та|услуг|товара)\b",
    "с": r"приказом\b",
    "находился": r"на лечении\b",
    "находилась": r"на лечении\b",
    "проведено": r"лечение\b",
    "диагноз": r"основной\b",
    "состояние": r"при выписке\b",
    "условия": r"(?:оплаты|поставки|при[её]мки)\b",
    "срок": r"(?:доставки|поставки|исполнения|оплаты)\b",
    "стоимость": r"(?:услуг|товара|работ)\b",
}


_SERVICE_WORDS = {
    form: re.compile(r"[ \t]+" + pattern, re.I) for word, pattern in _CONTEXTS.items() for form in _ocr_forms(word)
}


def is_service_word(text: str, start: int, end: int) -> bool:
    tail = _SERVICE_WORDS.get(text[start:end].casefold())
    return bool(tail and tail.match(text, end))


def normalized(text: str) -> tuple[str, list[int]]:
    """Return normalized text and the original offset of each retained character."""
    chars = []
    indices = []
    # Keep the hyphen when joining a word across a line break.
    gaps = {i for m in re.finditer(r"(?<=\w)[‐‑-]([ \t]*\r?\n[ \t]*)(?=\w)", text) for i in range(*m.span(1))}
    for i, c in enumerate(text):
        if i in gaps or unicodedata.category(c) == "Cf":
            continue
        if c in "‐‑‒–−":
            c = "-"
        elif c.isspace() and c not in "\r\n":
            c = " "
        elif "！" <= c <= "～":
            c = unicodedata.normalize("NFKC", c)
        chars.append(c)
        indices.append(i)
    return "".join(chars), indices


NEXT_FIELD = (
    r"(?:[.,][ \t]+(?:(?:условия|сроки?)\s+(?:поставки|оплаты|доставки|при[её]мки|исполнения)\b|"
    r"(?:цена|сумма|стоимость)\b[ :]*\d)|,?[ \t]+(?:"
    r"(?:ИНН|КПП|ОГРН(?:ИП)?|ОКПО|ОКТМО|БИК|СНИЛС)\b[ :№-]*\d|"
    r"(?:тел\.|телефон|e-?mail|эл\.\s*почта|паспорт|факс|сертификат|банковские реквизиты|"
    r"расч[её]тный сч[её]т|казначейский сч[её]т|дата и время подписания|наименование банка)\s*:|"
    r"(?:тел\.|телефон|факс)\s*[+(\d]|действителен\s+с\s+\d))"
)
FIELD_END = re.compile(NEXT_FIELD, re.I)
TEXT_FIELDS = {
    "PERSON": r"владелец сертификата|ответственное (?:должностное )?лицо(?: заказчика)?|Ф\.?И\.?О\.?|руководитель(?:\s*\([^|]*\))?",
    "ORG": r"полное наименование|наименование (?:банка|поставщика|заказчика|организации)|заказчик|поставщик",
    "CONTACT": r"адрес электронной почты|номер контактного телефона|телефон|тел\.?|факс",
    "ADDRESS": r"(?:почтовый |юридический )?адрес(?: поставки| регистрации)?|место нахождения|место поставки",
}
DESCRIPTIONS = {
    kind: re.compile(rf"(?i)\b(?:{labels})\s*[:|]\s*(?P<value>[^|;\n]+?)(?=[|;\n]|$|{NEXT_FIELD})")
    for kind, labels in TEXT_FIELDS.items()
}

NER_EXCLUSIONS = frozenset(
    "рф г.р. стороны исх заявление выдана выдано директор заказчик представитель исполнитель поставщик "
    "руководитель председатель участник подрядчик комиссия товар услуга работа договор контракт россия "
    "срок приказ исп зав уважаемый уважаемая".split()
)
_TITLE = re.compile(
    r"(?i)(?:уважаем(?:ый|ая)|граждан(?:ин|ка)|директор|руководитель|сообщить|уведомить|"
    r"письмо|передать|направить|исп\.|зав\.?|от)[ \t]+(?=\S)"
)
_REGISTRY = re.compile(r"(?i)(БИК|ИНН|КПП|ОГРН(?:ИП)?|СНИЛС)[ :№|]+(\d[\d .-]*\d)\.?")
_TAX_TAIL = re.compile(r"(?i)\s+(?:ИНН|БИК|КПП|ОГРН(?:ИП)?|СНИЛС)[ :|]+\d")
_FIELD_NUMBER = re.compile(r"(?i)\b(ИНН|КПП|СНИЛС)\s*[:№|]?\s*((?:\d[ .-]?){8,11}\d)(?!\d)")
_KINDS = {"инн": "INN", "снилс": "SNILS", "кпп": "ID"}


def labelled_fields(text: str) -> Iterator[tuple[int, int, str]]:
    """Exclude labels and adjacent fields from the masked value."""
    for hit in _FIELD_NUMBER.finditer(text):
        yield *hit.span(2), _KINDS[hit[1].casefold()]
    for kind, pattern in DESCRIPTIONS.items():
        for hit in pattern.finditer(text):
            start, end = hit.span("value")
            if kind == "ORG" and re.match(
                r"(?i)\s*[-–—•]\s+(?:принимает|обязан|вправе|производит|осуществляет|проверяет|оплачивает)\b",
                text[start:end],
            ):
                continue
            if kind == "ADDRESS":
                end = address_end(text, start, end)
            if kind == "CONTACT":
                value = text[start:end]
                if "@" in value:
                    yield start, end, "EMAIL"
                elif sum(c.isdecimal() for c in value) >= 5:
                    yield start, end, "PHONE"
            else:
                yield start, end, kind


def ner_fields(text: str, start: int, end: int, kind: str) -> Iterator[tuple[int, int, str]]:
    """Trim titles and adjacent fields from Slovnet predictions."""
    raw = text[start:end]
    if " ".join(raw.casefold().split()) in NER_EXCLUSIONS:
        return
    if kind == "ORG":
        if raw == "ИП" or (
            re.fullmatch(r"«?\d{1,2}", raw) and text.startswith("»", end) and re.match(DATE_VALUE, text[start:], re.I)
        ):
            return
        if field := _REGISTRY.fullmatch(raw):
            label = field[1].casefold()
            if label in _KINDS:
                yield start + field.start(2), start + field.end(2), _KINDS[label]
            return
        if suffix := _TAX_TAIL.search(raw):
            end = start + suffix.start()
    if kind == "ADDRESS":
        yield start, end, kind
        return
    if (boundary := FIELD_END.search(text, start + 1, end + 48)) and boundary.start() < end <= boundary.end():
        end = boundary.start()
    for line in re.finditer(r"[^\r\n]+", text[start:end]):
        a, b = start + line.start(), start + line.end()
        if kind == "PERSON" and (title := _TITLE.match(text, a, b)):
            a = title.end()
        if is_service_word(text, a, b) or re.fullmatch(r"(?i)сторона[ \t]+\d+:", text[a:b]):
            continue
        if text[a:b].endswith(".."):
            b -= 1
        if a < b and text[a:b].strip().casefold() not in NER_EXCLUSIONS:
            yield a, b, kind
