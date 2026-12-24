"""Rules for numbers: they run on the whole view of a text, and a number counts by its form, its check digits,
the word before it, the heading of its column or the name of its field. No model, no list of people."""

import json
import re
import unicodedata
from bisect import bisect_left, bisect_right
from functools import partial
from itertools import accumulate, pairwise
from pathlib import Path
from weakref import WeakKeyDictionary

FIELDS = json.loads((Path(__file__).parent / "fields.json").read_text("utf-8"))
LONGEST = 64  # characters; a longer name is not in the list, however it is spelled

# Belarusian letters of documents are typed in either script.
LATIN = str.maketrans("АВЕКМНОРСТХІ", "ABEKMHOPCTXI") | {0x212A: "K", 0x0130: "I"}  # and what `re.I` takes for K and I
START, END = r"(?<![^\W_])", r"(?![^\W_])"  # `_` is a border: phone_375291234567


def _signs(category):
    return [c for c in map(chr, range(0x1_0000)) if unicodedata.category(c) == category]


# A rule reads one space, one hyphen and one end of a line (`clean`): what it takes, guards against and is cut at is then
# the same for all of them. The long dashes are signs of a sentence and stay what they are.
SPACES = re.compile(rf"[{''.join(_signs('Zs'))}]|\r(?=\r?\n)")
HYPHENS = re.compile(
    rf"[\u2212{''.join(c for c in _signs('Pd') if c not in '-\u2015' and 'EM DASH' not in unicodedata.name(c))}]"
)
GAP = r"[\t ]"  # around a word, and between the series and the number of a passport, which `_by_row` parts at a tab
GAPS = rf"{GAP}*"  # between the name of a field, its sign and its value
JOIN, DOT = "[ -]", "[ .-]"  # what stands between two groups of a number
EDGE = " \t\r\n\x1c\x1d\x1e\x1f\ufeff\"'*"  # around a name or a value and no part of it; U+FEFF is what a file may begin with
CLEAN = WeakKeyDictionary()  # every rule asks for it; it goes with its view
ROWS = re.compile(r"[^\n\r\t\f\v\x85\u2028\u2029]+")


def clean(view):
    """The rows of a view with one sign for every space, hyphen and end of a line; each place stays what it was."""
    if view not in CLEAN:
        CLEAN[view] = HYPHENS.sub("-", SPACES.sub(" ", view.rows)).replace("\r", "\n")
    return CLEAN[view]


def rule(pattern):
    return re.compile(pattern, re.I | re.X)


def digits(s):
    return [int(c) for c in s if c.isdigit()]


def latin(s):
    return s.upper().translate(LATIN)


# --- check digits


def luhn(s):
    d = digits(s)[::-1]
    return (sum(d[::2]) + sum(sum(divmod(2 * x, 10)) for x in d[1::2])) % 10 == 0


LETTERS = {ord(c): str(int(c, 36)) for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ"}


def iban(s):
    s = latin(s).replace(" ", "").replace("-", "")
    return int((s[4:] + s[:4]).translate(LETTERS)) % 97 == 1


IBAN_LENGTH = {  # characters; the registry of SWIFT, ISO 13616
    **dict.fromkeys(("NO",), 15), **dict.fromkeys(("BE",), 16), **dict.fromkeys(("DK", "FI", "FO", "GL", "NL"), 18),
    **dict.fromkeys(("MK", "SI"), 19), **dict.fromkeys(("AT", "BA", "EE", "KZ", "LT", "LU", "XK"), 20),
    **dict.fromkeys(("CH", "HR", "LI", "LV"), 21), **dict.fromkeys(("BG", "BH", "CR", "DE", "GB", "GE", "IE", "ME", "RS", "VA"), 22),
    **dict.fromkeys(("AE", "GI", "IL", "IQ", "TL"), 23), **dict.fromkeys(("AD", "CZ", "ES", "MD", "PK", "RO", "SA", "SE", "SK", "TN", "VG"), 24),
    **dict.fromkeys(("PT", "ST", "LY"), 25), **dict.fromkeys(("IS", "TR"), 26), **dict.fromkeys(("FR", "GR", "IT", "MC", "MR", "SM"), 27),
    **dict.fromkeys(("AL", "AZ", "BY", "CY", "DO", "GT", "HU", "LB", "PL", "SV"), 28), **dict.fromkeys(("BR", "EG", "PS", "QA", "UA"), 29),
    **dict.fromkeys(("JO", "KW", "MU"), 30), **dict.fromkeys(("MT", "SC"), 31), "LC": 32,
}  # fmt: skip


def _is_full(s):
    """Whether an IBAN is as long as those of its country are."""
    s = latin(s).replace(" ", "").replace("-", "")
    return IBAN_LENGTH.get(s[:2]) == len(s)


def russian_tax(s):
    d, w = digits(s), (3, 7, 2, 4, 10, 3, 5, 9, 4, 6, 8)
    return [sum(a * b for a, b in zip(ws, d)) % 11 % 10 for ws in (w[1:], w)] == d[10:]


def russian_insurance(s):
    """Two check digits; the first numbers, to 001-001-998, were given without them."""
    d = digits(s)
    return d[:9] > digits("001001998") and sum(w * x for w, x in zip(range(9, 0, -1), d)) % 101 % 100 == 10 * d[9] + d[10]


def belarusian_person(s):
    """The check digit of travel documents (ICAO 9303, part 3): weights 7, 3, 1, letters from A = 10."""
    d = [int(c, 36) for c in latin(s)]
    return sum(w * x for w, x in zip((7, 3, 1) * 5, d[:13])) % 10 == d[13]


# Resolution of the tax ministry of Belarus of 31.12.2003 No. 127, points 16-20 and appendices 2-3.
TAX_WEIGHTS = 29, 23, 19, 17, 13, 7, 5, 3


def belarusian_tax(s):
    s = latin(s)
    d = [dict(zip("ABCEHKM", (10, 11, 12, 14, 17, 20, 22)))[s[0]], "ABCEHKMOPT".index(s[1]), *digits(s[2:])]
    return sum(w * x for w, x in zip(TAX_WEIGHTS, d)) % 11 == d[8]


# --- the form of each number

DAY, YEAR = r"(?:0?[1-9]|[12]\d|3[01])", r"(?:19|20)\d\d"
MONTH = r"""(?:январ|феврал|март|апрел|ма[йя]|июн|июл|август|сентябр|октябр|ноябр|декабр
  |jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[^\W\d_]{0,6}\.?"""
DATE = rf"""(?:{DAY}[./-]{DAY}[./-](?:{YEAR}|\d\d) | {YEAR}[./-]{DAY}[./-]{DAY}
  | ["«“]?{DAY}(?:st|nd|rd|th)?["»”]?(?:[ ]{{1,2}}(?:of[ ])?|[.-]){MONTH}(?:[ ]{{0,2}},?[ ]{{0,2}}|-){YEAR}(?:[ ]?г(?:ода|\.)?)?
  | {MONTH}(?:[ ]{{1,2}}|(?<=\.)|-){DAY}(?:(?:st|nd|rd|th)?,?[ ]{{1,2}}|[.-]){YEAR})(?!\d)"""

PERSONAL = r"\d{7}[ABCHKEMАВСНКЕМ]\d{3}(?:[PР][BВ]|[BВ][AАIІ])\d"
INSURANCE = rf"\d{{3}}{JOIN}{{0,2}}\d{{3}}{JOIN}{{0,2}}\d{{3}}{JOIN}{{0,2}}\d\d"

# Inside Belarus, by its numbering plan (the public data of libphonenumber, region BY): 8, 0, a code and a number, nine
# digits together. The code has two digits for Minsk and the mobile operators, three for a region, four for a district.
MOBILE, REGION = "(?:17|2[459]|33|44)", r"(?:1[5-7]|2[1-3])\d"
BELARUS = rf"""(?:8{JOIN}{{0,2}}\(0|8{JOIN}{{1,2}}0|80{JOIN}{{0,2}}\(?)
  (?:{MOBILE}\)?{JOIN}{{0,2}}\d{{3}}{JOIN}?\d\d{JOIN}?\d\d | {REGION}\)?{JOIN}{{0,2}}\d\d{JOIN}?\d\d{JOIN}?\d\d
    | {REGION}\d\)?{JOIN}{{0,2}}(?:\d\d{JOIN}?\d{{3}}|\d{JOIN}?\d\d{JOIN}?\d\d))"""

FORMS = {
    "PHONE": rf"""8[ ]?[(. -]{{1,2}}\d{{3}}[). -]{{0,2}}\d{{3}}{DOT}?\d\d{DOT}?\d\d | {BELARUS}
      | [78]9\d{{9}} | 8[348]\d{{9}} | 375{JOIN}?{MOBILE}{JOIN}?\d{{3}}{JOIN}?\d\d{JOIN}?\d\d
      | 8{JOIN}?\(\d{{3,5}}\){JOIN}?\d{{1,3}}{JOIN}\d\d{JOIN}\d\d
      | (?:[78]{JOIN}?)?(?:9\d\d{JOIN}|\(9\d\d\){JOIN}?)\d{{3}}{JOIN}\d\d{JOIN}?\d\d | (?:\(?\d{{2,5}}\)?{JOIN}{{1,2}})?\d{{3}}-\d\d-\d\d
      | \(?0\d\d\)?{JOIN}{{1,2}}\d{{3}}{JOIN}?\d\d{JOIN}?\d\d
      | \(\d{{2,5}}\){JOIN}{{0,2}}\d{{2,3}}{JOIN}?\d{{2,3}}{JOIN}?\d\d
      | (?:1{DOT})?(?:\([2-9]\d\d\){DOT}?[2-9]\d\d{DOT}\d{{4}} | [2-9]\d\d(?:\.\d{{3}}\.|-\d{{3}}-)\d{{4}})
      | (?<!\d[ ])[2-9]\d\d{JOIN}[2-9]\d\d{JOIN}\d{{4}}(?![ ]\d)
      | 07\d{{9}} | 07\d{{3}}{JOIN}\d{{3}}{JOIN}?\d{{3}} | \(?0[12]\d{{1,3}}\)?{JOIN}\d{{3,4}}{JOIN}\d{{3,4}} | \(?01\d{{3}}\)?{JOIN}\d{{5,6}}""",
    "EMAIL": r"[\w.%+\-]{1,64}@(?:[\w\-]{1,63}\.){1,6}[^\W\d_]{2,24}",
    "PASSPORT": rf"""\d\d[ ]?\d\d[ ]?(?:№|N|No\.?)[ ]?\d{{6}}
      | серия{GAP}{{0,2}}:?{GAP}{{0,2}}(?:\d\d[ ]?\d\d|\d\d|[^\W\d_]{{2}}),?{GAP}{{0,2}}(?:номер|№){GAP}{{0,2}}:?{GAP}{{0,2}}\d{{6,7}}
      | (?-i:[АA][ВB]|[ВB][МM]|[НH][ВB]|[КK][НH]|[МM][РP]|[МM][СC]|[КK][ВB]|[РP]{{2}}|SP|DP)[ ]?(?:№[ ]?)?\d{{7}}""",
    "ACCOUNT": r"(?:40817|40820|423\d\d|426\d\d)(?:810|643|840|978|933|156)\d{12}",
}

KNOWN = rule(rf"{FORMS['PHONE']} | {MOBILE}(?:{JOIN}\d{{3}}{JOIN}\d\d{JOIN}\d\d|\d{{7}})")  # with its word its groups alone say what it is
PLUS = re.compile(r"(?<!\+)\+[(]?(?=\d)")
NO_PART = r"(?<!\+)(?<!\d[.,/])"  # a phone is not the end of a longer number
FORMS = {
    kind: rule(rf"{START}{NO_PART if kind == 'PHONE' else ''}(?:{form}){END}") for kind, form in FORMS.items()
}


def ahead(form):
    """Tried at every place: a candidate does not take its characters from the one that begins inside it."""
    return rule(rf"(?={START}(?P<value>{form}){END})")


CARD = rf"[2-6]\d{{15}}|\d{{4}}(?:{JOIN}{{1,3}}\d{{4}}){{3}}"
IBAN = rf"[A-Z]{{2}}\d\d(?:{JOIN}?[A-Z0-9]{{4}}){{2,7}}(?:{JOIN}?[A-Z0-9]{{1,3}})?"
CHECKED = [
    ("PERSONAL_NUMBER", ahead(PERSONAL), belarusian_person),
    ("INSURANCE_NUMBER", ahead(INSURANCE), russian_insurance),
    ("TAX_NUMBER", ahead(r"\d{12}"), russian_tax),
    ("TAX_NUMBER", ahead(r"[ABCEHKMАВСЕНКМ][ABCEHKMOPTАВСЕНКМОРТ]\d{7}"), belarusian_tax),
    ("CARD", ahead(CARD), luhn),
    ("IBAN", ahead(IBAN), iban),
]

# --- the word before a number, and the form that is enough beside it

NUMBERS = {  # the form of a number beside its word, or in a field with its name; a phone has any (`phones`)
    "BIRTH_DATE": DATE,
    "PASSPORT": rf"\d\d[ ]?\d\d{GAP}?(?:№{GAP}?|номер{GAP})?\d{{6}} | (?:\d\d|[^\W\d_]{{2}}){GAP}?(?:№{GAP}?)?\d{{7}}",
    "PERSONAL_NUMBER": PERSONAL,
    "TAX_NUMBER": r"\d{12}|[ABCEHKMАВСЕНКМ][ABCEHKMOPTАВСЕНКМОРТ]\d{7}",
    "INSURANCE_NUMBER": f"{INSURANCE}|{PERSONAL}",  # in Belarus it is the personal number
    "ACCOUNT": rf"\d{{20}}|\d{{5}}{DOT}\d{{3}}{DOT}\d{DOT}\d{{4}}{DOT}\d{{7}}",
}
IN_FIELD = {  # what is a number in a row of a field, whatever its other rows are
    kind: rule(rf"{START}(?P<value>{form}){END}") for kind, form in {**NUMBERS, "CARD": CARD, "IBAN": IBAN}.items()
}
# A field with nothing in it: what stands behind it is the next field's.
NAME = r"""(?:"[^"\n]{1,40}"|'[^'\n]{1,40}'|[^\W\d][\w\-.]{0,39})""" + rf"{GAPS}[:=]"
FILLED = rf"""(?![^\d\n:=,;]{{0,40}}[:=]{GAPS}(?:(?:null|none|true|false)(?![^\W_])|""|''|\[\]|{{}}){GAPS}(?:[,;}}\]\n]|\Z|{NAME}))"""
WORDS = {  # the words, and what may stand between them and the number
    "BIRTH_DATE": (
        r"рожд\w{0,6}|родил\w{0,3}|д\.{G}?р\.?|др|born|birth\w{0,5}|dob|d\.o\.b\.?",
        r"(?:(?!выда|issue)[^\d\n]){0,30}?",
    ),
    "PASSPORT": (r"(?:загран)?паспорт\w{0,3}|passports?", r"[^\d\n]{0,60}?"),
    "PERSONAL_NUMBER": (
        # `личный номер`, `идентификационного номера`; of `личным (идентификационным) номером` the second word is enough
        r"(?:личн|идентификац)[^\W\d_]{2,7}\)?{G}?(?:номер\w{0,3}|№)|(?:personal|identification|national){G}(?:number|no\.?|id)",
        r"[^\d\n]{0,30}?",
    ),
    "TAX_NUMBER": (r"инн|унп|плательщик\w{0,2}|inn|unp|tin|tax(?:payer)?", r"[^\d\n]{0,30}?"),
    "INSURANCE_NUMBER": (r"снилс|страхов\w{2,8}|snils|insurance|social{G}security", r"[^\d\n]{0,40}?"),
    "ACCOUNT": (r"сч[её]т\w{0,3}|р/сч?|л/сч?|accounts?|acct|a/c", r"[^\d\n]{0,40}?"),
}
# A line that names what stands in the lines below it, and one of these: its number in the list, the value, other words.
HEADINGS = {kind: rule(rf"(?<![^\W_])(?:{word.replace('{G}', GAP)})(?![^\W_])") for kind, (word, _) in WORDS.items()}
LISTED = {
    kind: rule(rf"""{GAP}*(?:\d\d?(?:[.)][ ]*|\t))?["'*+-]?[ ]?(?P<value>{form}){END}{r"['\"),;. ]*$" if kind == "BIRTH_DATE" else ""}""")
    for kind, form in NUMBERS.items()
}
WORDS = {
    kind: rule(rf"(?<![^\W_])(?:{word.replace('{G}', GAP)})(?![^\W_]){FILLED}{gap}{START}(?P<value>{NUMBERS[kind]}){END}")
    for kind, (word, gap) in WORDS.items()
}
PHONE_WORD = rule(
    rf"""(?<![^\W_])(?:(?P<noun>тел(?:ефон\w{{0,3}})?|моб(?:ильн\w{{2,3}})?|факс|вайбер|в[ао]тсап|phones?|tel(?:ephone)?|mobile|cell|fax
      |whatsapp|viber)|(?:call|text|ring|reach|звони\w{{0,2}}|позвони\w{{0,2}}|набери\w{{0,2}})
      (?:{GAP}(?:me|us|him|her|at|on|мне|нам|ему|ей|на|по)){{1,2}})(?![^\W_]){FILLED}(?=(?P<gap>[^\d\n$€£₽]{{0,25}})(?<![^\W_])\d)"""
)
BESIDE = re.compile(r"[^\w\n]{0,8}|.*:[ ]{0,2}[+(]{0,3}")  # right behind the word: signs only, or a colon
BORN_AFTER = rule(rf"{START}(?P<value>{DATE}){GAP}{{0,2}},?{GAP}?\(?(?:г\.?{GAP}?р\b|г(?:ода?|\.)?{GAP}?рожд|рожд)")
AND = r"(?:[,;/]|(?:и|или|or|and)(?![^\W_]))"  # the word counts for the phone behind it too
NEXT_ROW = rule(
    rf"""(?:[ ]\d{{1,3}}(?:[ ]\d{{3}})*(?=[ ][^\W\d]))?[ ]{{0,2}}(?P<sign>{AND}|[.)])?(?P<words>[^\d\n]{{1,60}}?)??[ ]*\n{GAP}*(?P<and>{AND}[ ]{{0,2}})?[^\w\n$€£₽+(]{{0,4}}[+(]{{0,2}}(?=\d)"""
)
DIGIT = re.compile(r"\d")

# --- a value that its field or its column names

ENOUGH = {  # what a value must hold to be what the name says; the rest of a cell may be anything
    "PERSON": rule(r"[^\W\d_]{2}"),
    "PHONE": rule(r"\d(?:[\t ().-]{0,3}\d){4}"),
    "EMAIL": rule(r"@"),
    "ADDRESS": rule(r"[^\W\d_]{2}.*\d|\d.*[^\W\d_]{2}"),
    "BIRTH_DATE": rule(DATE),
    "PASSPORT": rule(r"\d(?:\D{0,3}\d){5}"),
    "CARD": rule(r"\d(?:\D{0,3}\d){11}"),
    "IBAN": rule(r"[A-Z]{2}\d\d.{8}"),
    None: rule(r"\d(?:\D?\d){6}"),
}
PAIR = rule(rf"""(?<![\w"])(?:"(?P<quoted>[^"]{{2,40}})"|(?P<bare>[^\W\d][\w\-.]{{1,39}})){GAPS}(?:\n{GAPS})?[:=]{GAPS}(?:\n(?!{GAPS}{NAME}){GAPS})?
  (?:"(?P<text>[^"]{{1,200}})"|(?P<number>[^\s"',;{{}}\[\]][^\s"',;{{}}\[\]|]{{0,60}}))""")
NEXT_FIELD = rule(rf"{GAPS}(?P<name>{NAME})")
NAMES = "PERSON", "ADDRESS"  # any words may be one
SHORT_NAME = re.compile(r'[ "]*[A-Z][a-z]{2}[ "]*')  # `Pan`, a surname; `PAN` is the number of a card
WORD_IN = re.compile(r"[^\W\d_]{3}")  # beside a number: the cell or the row is more than that
CELLS = {
    "|": re.compile(r"[^|\n]+"),
    "\t": re.compile(r"[^\t\n]+"),
    **{sign: re.compile(rf'"(?:[^"\n]|(?<=\\)"|"")*?"(?={sign}|\Z)|[^{sign}\n]+') for sign in ";,"},
    "  ": re.compile(r"\S+(?: \S+)*"),
}


def field(name):
    """The kind a field's name, a column's heading or a label stands for. Its spelling is decided here and nowhere else."""
    if len(name) > LONGEST:
        return None
    name = HYPHENS.sub("-", SPACES.sub(" ", unicodedata.normalize("NFC", name))).strip(EDGE + ":_")
    return FIELDS.get(re.sub(r"[ \-_]+", "_", name.lower()))


class Row(tuple):
    """A place (start, end, kind) that says nothing by itself: a row of a field that has several, or a part of a number
    that goes on below. `whole` is where all of it begins and ends."""

    def __new__(cls, start, end, kind, whole):
        row = super().__new__(cls, (start, end, kind))
        row.whole = whole
        return row


def is_number(row, kind):
    """Whether a row of a field is a number itself, which repeats without the other rows. Beside names and addresses it is
    one only if it is long: `150000` may be a sum."""
    if any(form.fullmatch(row) for form in IN_FIELD.values()):
        return True
    return not WORD_IN.search(row) and sum(map(str.isdigit, row)) >= (8 if kind in NAMES else 6)


def named(kind, value, at=0):
    """The value of a field that says what it is, without its quotes and spaces; `at` is where it begins."""
    ways = (sign.join(value.split()) for sign in (" ", "")) if "\n" in value else [value]  # a line end is a blank or nothing
    if not any(map(ENOUGH.get(kind, ENOUGH[None]).search, ways)):
        return
    rows = []
    for m in ROWS.finditer(value):
        left = m.end() - len(m.group().lstrip(EDGE))
        right = m.start() + len(m.group().rstrip(EDGE))
        if any(c.isalnum() for c in value[left:right]):
            rows.append((at + left, at + right))
    if len(rows) == 1:
        yield *rows[0], kind
        return
    whole = rows and (rows[0][0], rows[-1][1])
    for a, b in rows:
        yield Row(a, b, kind, whole)
        if is_number(row := value[a - at : b - at].rstrip(",;:. "), kind):
            yield a, a + len(row), kind
        if kind in IN_FIELD:
            for m in IN_FIELD[kind].finditer(value[a - at : b - at]):
                yield a + m.start("value"), a + m.end("value"), kind
        elif kind == "PHONE":
            for start, end in phones(value[a - at : b - at]):
                yield a + start, a + end, kind


def pairs(text):
    """`"phone": "29 123 45 67"` and `phone=291234567` inside a text."""
    m = PAIR.search(text)
    while m:
        kind = field(m["quoted"] or m["bare"])
        value = "text" if m["text"] else "number"
        if kind and (m["text"] or kind not in NAMES):
            yield from named(kind, m[value], m.start(value))
        # What is quoted over a line end may be no value but what stands between two of them.
        m = PAIR.search(text, m.start(value) if "\n" in m[value] else m.end())


# --- the phones of a row of numbers

# `$5` and `EUR 150` name the number behind them; `Рубцов` and `штаб` name no money.
MONEY = rule(
    r"""[ ]?(?:(?:руб(?:л[^\W\d_]{1,3})?|р(?=\.(?![ ]?беларус))|byn|rub|шт(?:ук[^\W\d_]?)?|тыс(?:яч[^\W\d_]?)?|млн|коп(?:е[^\W\d_]{1,3})?)(?![^\W_])
    |zł|[₽%]|(?:[$€£]|(?:usd|eur|euros?)(?![^\W_]))(?![ ]?\d))"""
)
AMOUNT = rule(r"[ ]?(?:[$€£]|(?:usd|eur|euros?)(?![^\W_]))")
# What a number counts, or the month it is a day of. Only the border behind a phone (`_part`): `24 часа`, `15 мая`.
COUNTED = rule(
    rf"""[ ]?(?:(?:час(?:а|ов)?|мин(?:ут\w?)?|дн(?:я|ей)|день|этаж\w?|мест[ао]?|человека?|лет|года?|hours?|days?|min(?:utes?)?|floors?)(?![^\W_])
    |{MONTH})"""
)
GROUP = re.compile(r"(?P<hours>\d?\d:\d\d(?: ?- ?\d?\d:\d\d)?(?!\d))|\d+")
JOINT = re.compile(r"(?:[ ()\[\].-]{1,6}|[ ]?[\u2014\u2015][ ]?)?[+]?[(]?(?=\d)")
LOOSE, NO_JOINT = re.compile(r"[ .-]{2}"), re.compile(r"[+\u2014\u2015]")
FIRST_DIGIT = re.compile(r"(?<![^\W_])\d")
WINDOW, GO_ON = 60, re.compile(r"[+(]{0,2}(?=\d)")  # groups read at once; a longer row is read on from its last phone
IN_LIST = re.compile(r"[+(]{0,2}|\d\d?(?:[.)] *|[.)]?\t| ?- )[+(]{0,2}")  # what stands before the first phone of a row
LIST = rule(rf"[)\]]?[ ]?{AND}[ ]{{0,2}}[+(\[]{{0,2}}(?=\d)")
SHORT_DATE = re.compile(
    rf"{DAY}(?:[.-]{DAY}[.-]{YEAR}|\.{DAY}\.\d\d|(?P<hyphens>-{DAY}-\d\d))(?![.-]?\d)|{YEAR}[.-]{DAY}[.-]{DAY}(?![.-]?\d)"
)
# How the digits of a number without its codes are written; how many digits a number has behind `+` and a country's code.
ENDS = {
    5: {(5,), (1, 2, 2), (2, 3), (3, 2)},
    6: {(6,), (2, 2, 2), (3, 3), (2, 4), (4, 2)},
    10: {(6, 4)},
    7: {(7,), (3, 2, 2), (1, 2, 2, 2), (3, 4), (2, 2, 3), (2, 3, 2), (3, 1, 3)},
    8: {(8,), (4, 4), (2, 2, 2, 2), (4, 2, 2)},
    9: {(9,), (3, 3, 3)},
}
WHOLE = {(4, 2, 2), (3, 2, 2), (3, 3), (2, 2, 2), (1, 2, 2, 2), (2, 3, 2, 2), (1, 2, 3, 2, 2), (3, 3, 2, 2), (1, 3, 3, 2, 2), (3, 2, 2, 2), (3, 3, 3)}
# How many digits a phone has with the code of its country, by that code.
ABROAD = {
    **dict.fromkeys("1 7 27 31 33 34 40 41 48 51 56 61 66 370 371 373 374 386 389 974 976 993".split(), (11,)),
    **dict.fromkeys("20 30 38 44 52 57 90 91 92 98 254 351 375 380 420 421 966 992 994 995 996 998".split(), (12,)),
    **dict.fromkeys("32 36 46 65 372".split(), (10, 11)),
    **dict.fromkeys("39 60 81 82 84 353 358 359 381 385 971 972".split(), (11, 12)),
    **dict.fromkeys("43 49 62 63".split(), (11, 12, 13)),
    **{"45": (10,), "47": (10,), "55": (12, 13), "86": (13,), "234": (13,)},
}
CODE = re.compile(rf"(?:80?|0|(?:00)?375)?{MOBILE}\d{{7}}")
# What stands right behind the last group: a word, a sign with more digits. Before the first one: its number in a list.
WORD_BEHIND = re.compile(r" {0,2}[^\W\d_]")
CUT = re.compile(r"[.-]\d")
ALONE = re.compile(r"[^\w\n$€£₽+(%]{0,9}(?:\n|\Z)")  # behind the only number of a line
A_COUNT = re.compile(r" \d\d? ?[^\W\d]")  # behind three groups of three it says that they are no sum
DIALLED = re.compile(r"(?:810|00|011)(?=[1-9])")  # as one dials abroad: from here, from most countries and from America
LIST_NUMBER = re.compile(rf"(?:\d\d?[.)]?\t|(?<!\()(?!8[.)] ?0|{MOBILE}[.)] ?\d(?:\D?\d){{6}}(?!\D?\d))\d\d?(?:\) ?|\. (?!\d+\. ))|(?<=- ))[+(]{{0,2}}(?=\d(?:[^\w\n]{{0,3}}\d){{4}})")


class Phone(tuple):
    """Where a phone of a row begins and ends. `known`: its groups alone say what it is. `form`: how many digits they have."""

    def __new__(cls, start, end, known, form):
        phone = super().__new__(cls, (start, end))
        phone.known, phone.form = known, form
        return phone


def _groups(text, at, only):
    """The groups of digits from `at` on with nothing but signs between them: (start, end, what stands before it)."""
    groups, joint = [], text[max(0, at - 2) : at]
    while len(groups) < WINDOW and (m := GROUP.match(text, at)):
        a, b = m.span()
        joined = b < len(text) and text[b].isalpha() and not MONEY.match(text, b)
        if joined and not groups:
            break
        groups.append((a, b, joint))
        if joined:
            break
        m = JOINT.match(text, b)
        if not m or only and "+" in m.group():
            break
        joint, at = m.group(), m.end()
    return groups


def _is_year(digits, i, joint):
    """`2026`, but not in `2059-9470`; `2026-9470 12 34` is one again."""
    one, *behind = digits[i : i + 3]
    halves = joint == "-" and [*map(len, behind)] in ([4], [4, 3], [4, 4], [4, 5], [4, 6]) and behind[0][:2] not in ("19", "20")
    return len(one) == 4 and one[:2] in ("19", "20") and not halves


def _price(form, digits, spaced):
    """Whether these groups may be written as a sum: `12500`, `12 500`. Hours are none."""
    if digits[0] == "0" or not digits.isdigit():
        return False
    return len(form) == 1 and len(digits) < 10 or spaced and form[0] < 4 and set(form[1:]) == {3}


def _range(low, high, money, beside):
    """Whether two sums with a hyphen between them are a range. Each is (its form, its digits)."""
    (a, x), (b, y) = low, high
    if len(a) == 1 and a[0] < 4 and len(b) == 2:
        return y.endswith("000") and int(x) < int(y[: b[0]]) and (money or a[0] < 3)
    if len(a) > 1 and len(b) > 1 and len(x) < 9:
        return x.endswith("000" if len(x) == 6 else "00") and y.endswith("00")
    if not money or len(a) != len(b) or int(x) >= int(y) or len(y) - len(x) > 1:
        return False
    return not beside or len(y) < (7 if len(x) == len(y) else 6) and x.endswith("00") and y.endswith("00")


def _length(digits):
    """How many digits a number of this country has with its code, where all have the same."""
    return next((ABROAD[digits[:k]][0] for k in (3, 2, 1) if len(ABROAD.get(digits[:k], ())) == 1), None)


def _is_abroad(digits, form, joints, home):
    """Whether one foreign number stands here with its country's code and no plus before it. `home`: with a zero in brackets."""
    if form[1:2] not in ((1,), (4,)) and 9 in accumulate(form) and CODE.fullmatch(digits[:9]):
        return False  # a phone of this country and something behind it
    signs = [joint.strip(" ()[]") for joint in joints[2:]]  # behind the code any may stand
    if any(sign and not after for sign, after in pairwise(signs)) or form[1:3] == (2, 2) and sum(form[3:]) > 4:
        return False  # two phones, `20-20-45 39-56-93`
    return any({len(digits), len(digits) - home}.intersection(ABROAD.get(digits[:k], ())) for k in (form[:1] if len(form) > 1 else (1, 2, 3)))


def _phone(digits, form, joints, plus, near):
    """How unlike a phone these groups are: 0.2 for one written as phones are, None if they are none. `near`: beside the word."""
    if near and len(digits) > 11 and (m := DIALLED.match(digits)) and m.end() in (ends := [*accumulate(form)]):
        k = ends.index(m.end()) + 1
        digits, form, joints, plus = digits[m.end() :], form[k:], joints[k:], True
    n, last = len(digits), form[-1]
    if not 5 <= n <= 15:
        return None
    cost = 0.2 + (0.8 if last < 3 and len(form) > 1 and form[-2] > 3 else 0)
    first, opened, loose = digits[0], "(" in joints[0], 0
    code = opened or first == "0"
    for i, joint in enumerate(joints[1:]):
        loose += bool(LOOSE.search(joint.strip("()[]")) or "(" in joint and i > 0 or ")" in joint and not opened)
        opened = opened or "(" in joint
    codes = {k: sum(form[:k]) for k in range(min(4, len(form)))}
    exact = not plus and n > 8 and form[-2:] != (1, 2) and n - 7 in (*codes.values(), n) and CODE.fullmatch(digits)
    cost += 0.3 if loose == 1 and len(form) > 3 and not exact else (0.5 if set(form) == {3} or n < 6 else 0.05 if exact else 0.15) * loose
    home = any("(" in joint and digits[sum(form[: i + 1])] == "0" for i, joint in enumerate(joints[1:]))  # `+44 (0) 20`
    if plus:
        n -= home
        length = _length(digits)
        size = {9: 0.4, 10: 0.15, 11: 0.1, 12: 0.1, 13: 0.8, 14: 0.8, 15: 1}.get(n, 1.2)
        return cost + (0 if n == length else size + 0.6 * bool(length)) + (0.8 if last == 1 else 0)
    if last < 3 and len(form) > 2 and not exact and joints[-1] == " " and {*joints[1:-1]} == {"-"}:
        cost += 1.2
    likely = {k for k, c in codes.items() if n > 9 or code or k < 2 and c in {7: (0, 1), 8: (0, 1), 9: (0, 2)}.get(n, (0,))}
    missing = 12 if digits[:2] == "00" else 11 if CODE.match(digits + "0" * 7) and first == "8" and len(form) > 1 else 0
    cost += -0.1 if exact else 0.3 if n < missing else 0
    usual = exact or any(form[k:] in ENDS.get(sum(form[k:]), ()) for k in likely)
    cost += 0 if usual else 1.2 if last == 1 else 0.6
    if n < 9:
        cost += 0.5 if first == "0" and len(form) > 1 else 0
        size = {5: 0.3 if len(form) == 1 or "-" in joints else 0.6, 6: 0.3 if len(form) == 2 else 0.1, 7: 0.3 if form == (2, 3, 2) else 0}
        return cost + size.get(n, 0 if first == "8" and form[0] == 1 else 0.2)
    if n == 9:
        return cost
    if near and not (loose and not home) and _is_abroad(digits, form, joints, home):
        return min(cost, 0.45)
    if near and len(form) == 1:
        return min(cost + 0.8, 1)
    good = {
        10: first == "0" or form[0] in (3, 4, 6, 10),
        11: first in "078" or form[0] == 1 or form == (3, 4, 4),
        12: digits[:3] == "375" or form == (4, 8),
    }
    return cost + (0 if good.get(n, digits[:2] == "00") else 0.8 if n < 12 else 1.5 + 0.5 * (n - 12))


def _part(text, at, beside, only=False):
    """The phones of the groups that begin at `at`, and where these end. A price, a date and hours are read as
    what they are, and of all ways to part the groups the one counts whose parts look most like that. Right `beside` the
    word three groups of three are a phone, elsewhere a sum. `only`: the row ends before the next `+`.

    Each part has a cost: about 0.1 for a price, a date, hours or a card, 0.2 for a phone as phones are written (`_phone`),
    0.4 to 1.2 for a group that says nothing, 1.5 or more for what is hardly ever written so. Two parts cost 0.15 more than
    one, or 0.5 if a hyphen or a dot joins them. The numbers are set by test_rules.py and test_cases.py, and by nothing else."""
    groups = _groups(text, at, only)
    size, stop = len(groups), groups[-1][1] if groups else at
    if not groups:
        return [], stop
    digits = [text[a:b] for a, b, _ in groups]
    money = bool(MONEY.match(text, stop))
    word = WORD_BEHIND.match(text, stop)
    cut = CUT.match(text, stop)
    years = [_is_year(digits, i, groups[i + 1][2] if i + 1 < size else "") for i in range(size)]
    best = [(0, 0, None)] + [None] * size  # up to each group: the cost, where its last part begins, the phone it is

    def take(i, j, cost, phone=None):
        joint = groups[i][2] if i else ""
        cost += best[i][0] + (0.15 if joint == " " else 0)
        if joint in ("-", ".") and (i > 1 or len(digits[0]) > 3 and not years[0]):
            cost += 0.5
        if best[j] is None or cost < best[j][0]:
            best[j] = cost, i, phone

    def sums(i):
        """Where the sums that begin with this group end."""
        for j in range(i + 1, min(size, i + 5) + 1):
            form = tuple(map(len, digits[i:j]))
            if _price(form, "".join(digits[i:j]), all(joint == " " for *_, joint in groups[i + 1 : j])):
                yield j, (form, "".join(digits[i:j]))

    for i, (a, b, joint) in enumerate(groups):
        plus, tight, near = "+" in joint, i and joint in "-.", beside or i
        long = len(digits[i])
        if ":" in digits[i]:
            take(i, i + 1, 0.05)
            continue
        listed = sum(map(len, digits[i + 1 :])) > 4 and long < 3 and groups[i + 1][2] in (". ", ") ")
        alone = 0.65 if i and word and long < 3 and i == size - 1 else 0.4 if years[i] or listed else 0.8 if long == 4 or i == size - 1 else 1
        if not i:
            behind = groups[1][2] if size > 1 else ""  # `1 - 29 611 22 33`; the same sign once more is one inside a number
            if behind.strip() in ("-", ".") and long < 3 and not (digits[0] == "8" and digits[1][0] == "0"):
                once = size == 2 or behind != groups[2][2]
                listed = listed or once and (long == 1 or " " in behind)
            alone = 0.5 if years[0] or listed or not beside else 0.75 if long == 4 and digits[0][0] != "0" else 1.2
        take(i, i + 1, 3 if plus else 0.3 if long > 15 else 1.5 if long > 4 else alone)
        if i + 1 < size and sum(map(len, digits[i:])) < 5:
            take(i, size, 0.85)
        if tuple(map(len, digits[i : i + 4])) == (4, 4, 4, 4) and len({one for *_, one in groups[i + 1 : i + 4]}) == 1:
            take(i, i + 4, 0.1)
        if not plus and not tight:
            for k, low in sums(i):
                # right behind the word `2912345 руб.` and `291 234 567 890 руб.` begin with a phone
                phone = beside and not i and (long in (7, 9) and k == 1 and not digits[0].endswith("00000") or k == 4 and long == 3)
                if k == size and (money or k == 1 and long < 7 and AMOUNT.match(text, b)) and not phone:
                    take(i, k, 0.05 if k == i + 1 else 0.15)
                elif k - i > 1 and not i and (k == size or not beside):
                    take(i, k, 0.1 if k == size and not beside else 0.45 if long < 3 else 1)
                if k < size and groups[k][2].strip() == "-":
                    for j, high in sums(k):
                        if _range(low, high, money and j == size, near):
                            take(i, j, 0.1)
            date = SHORT_DATE.match(text, a)
            date_end = next((j + 1 for j in range(i, size) if date and groups[j][1] == date.end()), None)
            if date_end and not (near and date["hyphens"]):
                take(i, date_end, 0.1)
            if i + 1 < size and long < 3 and groups[i + 1][2].strip() == "-" and digits[i + 1].isdigit() and len(digits[i + 1]) < 3 and int(digits[i]) < int(digits[i + 1]) < 32:
                if i + 2 == size or groups[i + 2][2] not in (groups[i + 1][2], "-", "."):
                    take(i, i + 2, 0.7 if near else 0.5)
        for j in range(i + 1, min(size, i + 15) + 1):
            if j > i + 1 and NO_JOINT.search(groups[j - 1][2]) or ":" in digits[j - 1]:
                break
            value, form = "".join(digits[i:j]), tuple(map(len, digits[i:j]))
            if len(value) > 15:
                break
            joints = [joint for *_, joint in groups[i:j]]
            cost = None if j == size and cut else _phone(value, form, joints, plus, near)
            if cost is not None:
                begin = a - len(joint) + joint.index("+") if plus else a
                begin -= "(" in joint and text[begin - 1] == "(" and ")" in "".join(joints[1:])
                if j == size and word and form[-1] < 3 and joints[-1] not in (" ", "-", ".") and form[:-1] in WHOLE and len(value) not in ABROAD.get(digits[i], ()):
                    cost += 0.8  # `- 24 часа`
                if j < size and "-" in groups[j][2].strip("-") and "-" in "".join(one.strip("-") for one in joints[1:]):
                    cost += 0 if CODE.fullmatch(value) else 0.3  # the same sign goes on
                cost += 0.5 if len(value) == 5 and form != (1, 2, 2) and j == size - 1 and len(digits[j]) == 2 else 0  # `21616 80`, `435-49 32`
                cost += 0.7 if i and not beside and not plus and len(value) < 9 else 0
                take(i, j, cost, (begin, groups[j - 1][1], form, plus))
    phones, j = [], size
    _, i, phone = best[size]
    if money and len(digits[-1]) > 2 or years[-1] or len(digits[-1]) < 3 and COUNTED.match(text, stop):
        # Where a sum or a count behind the row may begin: a phone that is whole before it does not go on in it.
        amounts = [k for k in range(1, size) if groups[k][2] not in ("-", ".") and (any(end == size for end, _ in sums(k)) if money else k == size - 1)]
        amounts = [k for k in amounts if best[k][1] == i or best[k][0] <= best[size][0]]
        if phone and not CODE.fullmatch("".join(digits[i:])) or not phone and i not in amounts:  # `212 34 56 78 дней нет`
            j = next((k for k in amounts[::-1] if best[k][2] and _is_complete(text[slice(*best[k][2][:2])], text[slice(*phone[:2])] if phone else "")), size)
    while j:
        _, i, phone = best[j]
        if phone:
            a, b, form, plus = phone
            known = sum(form) > 8 if plus else bool(KNOWN.fullmatch(_plain(text[a:b])))
            phones.append(Phone(a, b, known, form))
        j = i
    if size == WINDOW and phones and phones[0][0] > groups[0][1]:
        stop = phones.pop(0)[0]
    return phones[::-1], stop


def row(text, at, beside=True):
    """The phones of a row of numbers with signs of a list between them."""
    out = []
    while True:
        begins = [m.end() for m in [LIST_NUMBER.match(text, at)] if m] + [at]  # its number in a list is none of it, if there is a phone behind it
        phones, stop = next((read for begin in begins if (read := _part(text, begin, beside))[0]), ([], at))
        out += phones
        m = LIST.match(text, stop) or GO_ON.match(text, stop) if phones else None
        if not m:
            return out
        at, beside = m.end(), True


def follow(text, at):
    """The phones that go on behind the one that ends at `at`."""
    m = LIST.match(text, at) or JOINT.match(text, at)
    return row(text, m.end()) if m else []


def below(text, phones):
    """The phones on the lines below a row of phones, each as if it stood behind the word itself."""
    a = phones[0][0]
    start = text.rfind("\n", max(0, a - 20), a) + 1
    column = start > a - 20 and not text[start:a].strip(" \t-*(\"'.)0123456789") and len(phones) == 1  # it begins its line
    form = phones[0].form
    while phones and (m := NEXT_ROW.match(text, phones[-1][1])):
        if m["words"] and not column:
            return
        phones, listed = row(text, m.end()), m["and"] or (m["sign"] or ".") not in ".)" or LIST_NUMBER.match(text, m.end())
        if not phones or not IN_LIST.fullmatch(text, min(m.end(), phones[0][0]), phones[0][0]):
            return
        first = phones[0]
        usual = first.form in ENDS.get(sum(first.form), ()) and (len(first.form) > 2 or first.form == (7,))
        plain = first.known or first.form == (4, 6) or usual and set(first.form) != {3}
        listed = listed or sum(first.form) in ABROAD.get(text[first[0] : first[0] + first.form[0]], ()) or len(phones) == 1 and ALONE.match(text, first[1]) and (sum(first.form) > 6 or not text.endswith("000", 0, first[1]))
        if first.form != form and not listed and not A_COUNT.match(text, first[1]) and (m["words"] or not plain and (not column or set(first.form) == {3})):
            return
        yield from phones
        column = True


def _plain(number):
    """A phone with one sign between two groups and the brackets close to its code."""
    number = re.sub(r"\(+ *", "(", re.sub(r" *\)+", ")", number))
    return re.sub(r" *-[ -]*", "-", re.sub(r" *\. *", ".", re.sub(r" +", " ", number)))


def phones(value):
    """Every phone in the value of a field that is one."""
    at = 0
    while m := FIRST_DIGIT.search(value, at):
        found = row(value, m.start())
        yield from found
        at = max(found[-1][1] if found else 0, GROUP.match(value, m.start()).end())


def beside_words(text):
    """The phones of the row of numbers behind each word: where the word begins, and they."""
    for m in PHONE_WORD.finditer(text):
        if found := row(text, m.end("gap"), bool(BESIDE.fullmatch(m["gap"]))):
            yield m.start(), found


def by_word(text):
    for start, found in beside_words(text):
        for a, b in found:
            yield start, b, a, b, "PHONE"
            start = b  # the word is that of the first one; a phone behind it stands for itself


def by_plus(text):
    for m in PLUS.finditer(text):
        for phone in _part(text, m.end(), False, True)[0][:1]:
            if phone[0] <= m.start() and phone.known:
                yield *phone, *phone, "PHONE"


# --- a number by its form, its check digits or the word before it: (where the match begins and ends, the number, its kind)


def forms(kind, text):
    over = 0
    whole = by_plus(text) if kind == "PHONE" else iter(())  # a part of such a phone is none by itself
    start, end = next(whole, (len(text), 0))[:2]
    for m in FORMS[kind].finditer(text):
        while start <= m.start():
            over = end
            start, end = next(whole, (len(text) + 1, 0))[:2]
        if m.start() >= over:
            yield *m.span(), *m.span(), kind


def checked(kind, form, good, text):
    for m in form.finditer(text):
        a, b = m.span("value")
        while not good(text[a:b]):
            # A word in capitals may stand behind an IBAN.
            b = max(text.rfind(" ", a, b), text.rfind("-", a, b)) if kind == "IBAN" else 0
            if b < a + 15:
                break
        else:
            yield a, b, a, b, kind
            if text[b : b + 1] == " " and (m := FORMS["PHONE"].match(text[b + 1 : b + 60])):
                a, b = b + 1, b + 1 + m.end()  # the digits before it are those of a number that ends here
                yield a, b, a, b, "PHONE"


def words(kind, text):
    for m in WORDS[kind].finditer(text):
        yield *m.span(), *m.span("value"), kind


def born_after(text):
    for m in BORN_AFTER.finditer(text):
        yield *m.span(), *m.span("value"), "BIRTH_DATE"


RULES = [
    by_word,
    by_plus,
    *(partial(words, kind) for kind in WORDS),
    born_after,
    *(partial(forms, kind) for kind in FORMS),
    *(partial(checked, *one) for one in CHECKED),
]


BY_SIGN = partial(forms, "EMAIL")  # the only one that needs no digit


def _by_row(text, step):
    """The places of a step. None holds a tab or a line end, or begins or ends with a blank: what stands on both sides of
    one are two."""
    for place in step():
        a, b, kind = place
        rows = [(m.end() - len(m.group().lstrip()), m.start() + len(m.group().rstrip())) for m in ROWS.finditer(text, a, b)]
        rows = [row for row in rows if any(map(str.isalnum, text[slice(*row)]))]
        whole = getattr(place, "whole", (a, b) if len(rows) > 1 else None)
        yield from (Row(*row, kind, whole) if whole else (*row, kind) for row in rows)


def on_lines(rule, text):
    if rule is by_word:
        for _, found in beside_words(text):
            yield from ((*phone, "PHONE") for phone in [*found, *below(text, found)])
        return
    for _, _, a, b, kind in rule(text):
        yield a, b, kind


def over_breaks(rule, text, *lines):
    """A rule over one line end, which reads as a space there: a word and its number on the next line, a number that
    goes on there. It only adds to what the lines give by themselves. An empty line is never looked over.
    `lines`: where the lines to look at begin and end, one of `stretches`."""
    for flat, rows in _two_lines(text, *lines):
        for start, stop, a, b, kind in rule(flat):
            begin, end, first, second = rows[bisect_right(rows, start, key=lambda row: row[0]) - 1]
            start = min(start, a)
            if not start < end < stop:
                continue
            if a > end:
                if _is_cell(flat, begin, end, b) or _is_empty(flat, start, end):
                    continue
                a, b = a + second - end - 1, b + second - end - 1
                yield a, b, kind
                found = [Phone(a, b, True, tuple(map(len, re.findall(r"\d+", text[a:b]))))] + follow(text, b) if rule is by_word else []
            elif b <= end:
                yield a + first - begin, b + first - begin, kind
                continue
            else:
                whole = a + first - begin, second + b - end - 1
                if kind == "PHONE" and flat[end + 1].isdigit() and _is_complete(flat[a:end], flat[a:b]):
                    continue
                if not _whole(rule, flat[start:end], kind, end - a):
                    yield Row(whole[0], end + first - begin, kind, whole)
                elif kind != "PHONE" and not (kind == "IBAN" and _is_full(flat[a:b])):
                    continue  # what stands below a number that is whole is another one
                yield Row(second, whole[1], kind, whole)
                found = follow(text, whole[1]) if rule is by_word else []
            yield from ((*phone, kind) for phone in found[a > end :])
            if found:
                yield from ((*phone, kind) for phone in below(text, found))


def stretches(text, size=10_000):
    """The text in stretches of whole lines. Each ends with the line the next one begins with, so every two lines that
    follow each other are together in just one."""
    at = 0
    while (cut := text.find("\n", at + size) + 1) and (end := text.find("\n", cut)) >= 0:
        yield at, end
        at = cut
    yield at, len(text)


def _two_lines(text, at, end):
    """Each line with the one below it, a space between them, all in one string; and for each where it begins in the
    string, where its line end is, and where the two lines begin in the text."""
    parts, rows, length, before = [], [], 0, ""
    for line in text[at:end].split("\n"):
        here = line.strip(" ") if line.strip() else ""
        there = at + len(line) - len(line.lstrip(" "))
        if before and here and (DIGIT.search(before) or DIGIT.search(here)):
            rows.append((length, length + len(before), above, there))
            parts.append(f"{before} {here}\n")
            length += len(parts[-1])
        before, above, at = here, there, at + len(line) + 1
    if rows:
        yield "".join(parts), rows


def _whole(rule, line, kind, length):
    """Whether the part of a number before the line end is a number itself."""
    return any(b - a == length and b == len(line) for _, _, a, b, _ in rule(line))


def _is_complete(phone, longer=""):
    """Whether nothing is missing behind these groups, as phones are written.
    `longer`: what it is part of, which may be a phone of the country whose code its first group is."""
    groups = re.findall(r"\d+", phone)
    form, number = tuple(map(len, groups)), "".join(groups)
    dialled = len(number) > 11 and DIALLED.match(number)
    if dialled or "+" in phone:
        number = number[dialled.end() if dialled else 0 :]
        length = _length(number)
        return len(number) == length if length else len(number) >= 12
    known = ABROAD.get(number[: form[0]], (0,)) if longer and (form[0] > 2 or not CODE.fullmatch(number)) else (0,)
    if len(number) < min(known) and (len(number) > 8 or sum(map(str.isdigit, longer)) in known):
        return False
    return sum(form) > (9 if number[0] == "0" else 6) and form in WHOLE


def _is_empty(flat, word, end):
    """Whether the word names a field with nothing in it, above the line of another field."""
    below = NEXT_FIELD.match(flat, end) if flat[word:end].rstrip().endswith((":", "=")) else None
    name = below and below["name"]
    return bool(name) and (name[0] in "\"'" or name[-1] == "=" or "a" <= name[0] <= "z" or bool(field(name)))


def _is_cell(flat, begin, end, stop):
    """Whether the word is in a heading and the number in the row below it: which column it is of, the table says."""
    row = flat.find("\n", end)
    for sign, form in CELLS.items():
        if sign == ",":
            continue  # it stands in sentences too
        head, cells = _cells(flat[begin:end], sign, form), _cells(flat[end + 1 : row], sign, form)
        if len(head) == len(cells) > 1 and any(field(flat[begin + a : begin + b]) for a, b in head):
            return True
    return False


LINES = re.compile(r"[^\n]+|\n(?=\n)")


def lists(text):
    """The numbers one a line below the word that names them, down to the first line that holds none."""
    kinds = ()
    for m in LINES.finditer(text):
        line = m.group()
        found = [(kind, value) for kind in kinds if (value := LISTED[kind].match(line))]
        for kind, value in found:
            yield m.start() + value.start("value"), m.start() + value.end("value"), kind
        if not found:
            names = len(line) <= LONGEST and not DIGIT.search(line)
            kinds = [kind for kind, word in HEADINGS.items() if word.search(line)] if names else ()


# --- tables


def tables(view):
    """A column whose heading names it, down to the end of the table. A string that holds lines is a text of its own, with
    its own ends; what stands around one that holds a table is read without it."""
    text, start = clean(view), view.start
    hidden, at = [], 0
    for a, b, alone in _strings(text, start) if "\n" in text else ():
        columns = Columns()
        yield from _table(text, a, b, start, columns)
        if alone or columns.found:
            hidden += text[at:a], re.sub(r"[^\n]", ".", text[a:b]).replace("\n", "\0")
            at = b
    yield from _table("".join([*hidden, text[at:]]), 0, len(text), start, Columns())


STRING = re.compile(r"""(?P<before>[:=(\[{,]|\A)[\s\ufeff]*(?P<sign>["'])|(?P<any>")""")
STRING_END = {sign: re.compile(rf"{sign}(?=[\s\ufeff]*(?:[,:}}\])]|\Z)|[ ]*\n)") for sign in "\"'"}


def _strings(text, start):
    """The strings, of JSON or of a program, that hold a line end, and whether it is one by what stands before it: one behind
    a comma may be a cell. The view knows which signs are escapes."""

    def written(i):
        return start is not None and start[i + 1] - start[i] > 1

    def places(form):
        return [m.start() for m in form.finditer(text) if not written(m.start())]

    def first(found, a):
        i = bisect_left(found, a)
        return found[i] if i < len(found) else -1

    ends, quotes = places(re.compile(r"\n")), places(re.compile('"'))
    closing = {sign: places(form) for sign, form in STRING_END.items()}
    at = 0
    while m := STRING.search(text, at):
        a = m.end()
        at = a
        if written(a - 1):
            continue
        sign, end = m["sign"] or m["any"], first(ends, a)
        end = len(text) if end < 0 else end  # of the line
        b = first(quotes, a) if sign == '"' else -1
        b = b if b < end else -1
        if m["sign"] and b < 0:
            b = first(closing[sign], a)
        if b < 0:
            at = a if sign == "'" else end
            continue
        at = b + 1
        if text.find("\n", a, b) >= 0:
            yield a, b, (m["before"] or ",") in ":=([{"


class Columns:
    """What the headings of a table name: `now` by the last one, `above` by those before it. The sign between the cells and,
    if that is spaces, how many cells there are -> place of a cell -> kinds, the newest heading first."""

    def __init__(self):
        self.now, self.above, self.width, self.found = {}, {}, {}, False

    def clear(self):
        self.now, self.above, self.width = {}, {}, {}

    def in_step(self, cells):
        return next((sign for sign, width in self.width.items() if len(cells.get(sign, ())) == width), None)


def _table(text, at, stop, start, columns):
    """The rows from `at` to `stop`. A real end of a line ends a row, and an escaped one where no real ones are; where both
    are, an escaped one stands in a cell if the row has all its cells with it, and so does one between quotes."""

    def ends(a, b, real):
        out, i = [], text.find("\n", a, b)
        while i >= 0:
            if not real or start is None or start[i + 1] - start[i] < 2:
                out.append(i)
            i = text.find("\n", i + 1, b)
        return out

    real = start is not None and bool(ends(at, stop, True))
    own = [*ends(at, stop, real), stop]
    i = 0
    while i < len(own):
        a, b = at, own[i]
        i += 1
        at = b + 1
        line = text[a:b].replace("\n", "\0")
        cells = _all_cells(line)
        step = columns.in_step(cells)
        if columns.width and line.count('"') % 2 and (not step or _is_open(line[cells[step][-1][0] :])):  # it goes on below
            for j in range(i, min(i + 20, len(own))):
                longer = text[a : own[j]].replace("\n", "\0")
                if longer.count('"') % 2 == 0:
                    if columns.in_step(more := _all_cells(longer)):
                        line, cells, b, i, at = longer, more, own[j], j + 1, own[j] + 1
                    break
        if "\0" in line and not (columns.width and columns.in_step(cells)):
            for c in [*(m.start() for m in re.finditer("\0", line)), len(line)]:
                piece = text[a : b - len(line) + c]
                yield from _row(piece, a, _all_cells(piece), columns)
                a = b - len(line) + c + 1
            continue
        yield from _row(text[a:b], a, cells, columns)
        if columns.width and not step and i < len(own) and not columns.in_step(_all_cells(text[at : own[i]])):
            line = text[a : own[i]].replace("\n", "\0")  # one row in two lines, if they have its cells together
            cells = _all_cells(line)
            if (step := columns.in_step(cells)) and not any(field(line[c:e]) for c, e in cells[step]):
                yield from (found for found in _row(line, a, cells, columns) if found[0] > b and found[2] != "PERSON")


def _is_open(cell):
    return cell[:1] == '"' and not (len(cell) > 1 and cell.rstrip()[-1] == '"')


def _all_cells(line):
    return {sign: _cells(line, sign, form) for sign, form in CELLS.items() if sign in line}


def _row(line, at, cells, columns):
    """The values of a line under the headings above it.

    A line with a listed word may be a heading or a row: `карта` names a column and a way to pay. It is a row only if a
    column holds a number as its heading says, and nothing beside it. Else it is read as both: what is found in it counts,
    and it names columns, which go on together with those above. If a listed word stands where a name should, those above
    are older: their names still count, and their numbers in a row that has none by the new ones."""
    if not line.strip() and not ("\t" in line and "\t" in columns.width):
        columns.clear()
        return
    step = columns.in_step(cells)
    if step:
        cells = {step: cells[step]}
    listed = {sign: {i: kind for i, (a, b) in enumerate(found) if (kind := field(line[a:b]))} for sign, found in cells.items()}
    for (sign, _), kinds in columns.now.items():  # an abbreviation written as a name, where a name should stand, is one
        names = [i for i in listed.get(sign, ()) if "PERSON" in kinds.get(i, ()) and SHORT_NAME.fullmatch(line[slice(*cells[sign][i])])]
        listed[sign] = {i: kind for i, kind in listed.get(sign, {}).items() if i not in names}

    def values(kinds_of):
        for (sign, count), kinds in kinds_of.items():
            found = cells.get(sign, ())
            for i, (a, b) in enumerate(found if count in (0, len(found)) else ()):
                if i in kinds and i not in listed[sign]:
                    if value := next(filter(None, (list(named(kind, line[a:b], at + a)) for kind in kinds[i])), None):
                        yield sign, i, kinds[i][0], value, line[a:b]

    found = [*values(columns.now)]
    is_row = any(kind not in NAMES and not WORD_IN.search(cell) for *_, kind, _, cell in found)
    for sign, heads in listed.items():
        if heads and len(cells[sign]) > 1 and not is_row:
            key = sign, len(cells[sign]) if sign == "  " else 0
            if any("PERSON" in columns.now.get(key, {}).get(i, ()) for i in heads):
                columns.above, columns.now = _joined(columns.now, columns.above), {}
            columns.now = _joined({key: {i: [kind] for i, kind in heads.items()}}, columns.now)
            columns.width[sign], columns.found = len(cells[sign]), True
            break
    rest = [*values(columns.above)]
    numbers = [one for one in rest if one[2] not in NAMES]
    named_now = {(sign, i) for (sign, _), kinds in columns.now.items() for i in kinds}
    if found and (any(one[2] not in NAMES for one in found) or not any(one[:2] not in named_now for one in numbers)):
        rest = [one for one in rest if one[2] in NAMES]
    for *_, value, _ in found + rest:
        yield from value


def _joined(first, second):
    """The columns of two headings, the kinds of the first one before those of the second."""
    out = {key: {i: [*kinds] for i, kinds in columns.items()} for key, columns in first.items()}
    for key, columns in second.items():
        for i, kinds in columns.items():
            mine = out.setdefault(key, {}).setdefault(i, [])
            mine += [kind for kind in kinds if kind not in mine]
    return out


def _cells(line, sign, form):
    """The places of a line's cells; an empty cell counts, so that the columns stay in step."""
    at = int(line.startswith("\ufeff"))  # a quote behind it still opens a cell
    if sign == "  ":
        return [m.span() for m in form.finditer(line, at)]
    out = []
    while at <= len(line):
        m = form.match(line, at)
        end = m.end() if m else at
        out.append((at, end))
        if end < len(line) and line[end] != sign:  # a quote in the middle of a cell
            end = line.find(sign, end)
            end = len(line) if end < 0 else end
            out[-1] = (at, end)
        at = end + 1
    return out


def steps(view):
    """What there is to do for a text, piece by piece. Most texts of a request are one line, many without a digit."""
    text = clean(view)
    found = RULES if DIGIT.search(text) else [BY_SIGN]
    breaks = [*stretches(text)] if "\n" in text else []
    over = (partial(over_breaks, rule, text, *lines) for rule in found for lines in breaks)
    todo = [*(partial(on_lines, rule, text) for rule in found), *over, partial(pairs, text), partial(lists, text), partial(tables, view)]
    return [partial(_by_row, text, step) for step in todo]
