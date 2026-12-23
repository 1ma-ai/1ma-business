"""Rules for numbers: they run on the whole view of a text, and a number counts by its form, its check digits,
the word before it, the heading of its column or the name of its field. No model, no list of people."""

import json
import re
import unicodedata
from pathlib import Path

FIELDS = json.loads((Path(__file__).parent / "fields.json").read_text("utf-8"))
LONGEST = 64  # characters; a longer name is not in the list, however it is spelled

# Belarusian letters of documents are typed in either script.
LATIN = str.maketrans("АВЕКМНОРСТХІ", "ABEKMHOPCTXI") | {0x212A: "K", 0x0130: "I"}  # and what `re.I` takes for K and I
START, END = r"(?<![^\W_])", r"(?![^\W_])"  # `_` is a border: phone_375291234567
# What stands between two groups of a number, the same in every form: a form names the class and never the sign.
SPACE, HYPHEN = r" \u00a0", r"\-\u2010-\u2013"
GAP = rf"[\t{SPACE}]"
SEP = rf"[\t{SPACE}().{HYPHEN}]{{0,3}}"  # between two digits of a phone
JOIN = rf"[{SPACE}{HYPHEN}]"
DOT = rf"[{SPACE}.{HYPHEN}]"
EDGE = " \t\r\n\ufeff\"'*"  # around a name or a value and no part of it; U+FEFF is what a file may begin with
ROWS = re.compile(r"[^\n\r\t\f\v\x85\u2028\u2029]+")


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


def iban(s):
    s = latin(re.sub(r"\s", "", s))
    return int("".join(str(int(c, 36)) for c in s[4:] + s[:4])) % 97 == 1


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
DATE = rf"""(?:{DAY}[./{HYPHEN}]{DAY}[./{HYPHEN}](?:{YEAR}|\d\d) | {YEAR}[./{HYPHEN}]{DAY}[./{HYPHEN}]{DAY}
  | ["«“]?{DAY}(?:st|nd|rd|th)?["»”]?{GAP}{{1,2}}(?:of{GAP})?{MONTH}{GAP}{{0,2}},?{GAP}{{0,2}}{YEAR}(?:{GAP}?г(?:ода|\.)?)?
  | {MONTH}{GAP}{{1,2}}{DAY}(?:st|nd|rd|th)?,?{GAP}{{1,2}}{YEAR})(?!\d)"""

# A local number only counts beside its word. A price and a date do not: "телефон стоит 12 500 руб."
MONEY = rf"{GAP}?(?:руб|р\.|₽|byn|usd|eur|rub|\$|€|£|%|шт|тыс|млн|коп)"
LOCAL = rf"""(?!{DATE})(?!\d{{1,3}}(?:{GAP}\d{{3}})+(?!{GAP}?(?:[\d-]|[{HYPHEN}]\d)))
  [+(]{{0,2}}\d(?:{SEP}\d){{4,14}}(?!\d|{MONEY})"""

PERSONAL = r"\d{7}[ABCHKEMАВСНКЕМ]\d{3}(?:[PР][BВ]|[BВ][AАIІ])\d"
INSURANCE = rf"\d{{3}}{JOIN}{{0,2}}\d{{3}}{JOIN}{{0,2}}\d{{3}}{JOIN}{{0,2}}\d\d"

FORMS = {
    "PHONE": rf"""\+7(?:{SEP}\d){{10}} | \+375(?:{SEP}\d){{9}} | \+1(?:{SEP}\d){{10}}
      | \+44(?:{GAP}?\(0\))?(?:{SEP}\d){{9,10}} | \+\d{{1,3}}(?:{SEP}\d){{8,11}}
      | 8{GAP}?[(.{SPACE}{HYPHEN}]{{1,2}}\d{{3}}[).{SPACE}{HYPHEN}]{{0,2}}\d{{3}}{DOT}?\d\d{DOT}?\d\d
      | [78]9\d{{9}} | 8[348]\d{{9}} | 80(?:17|25|29|33|44)\d{{7}}
      | 375{GAP}?(?:17|25|29|33|44){GAP}?\d{{3}}{JOIN}?\d\d{JOIN}?\d\d
      | 8{GAP}?\(\d{{3,5}}\){GAP}?\d{{1,3}}{JOIN}\d\d{JOIN}\d\d
      | [78]?9\d\d{JOIN}\d{{3}}{JOIN}\d\d{JOIN}?\d\d | (?:\(?\d{{2,5}}\)?{JOIN}{{1,2}})?\d{{3}}[{HYPHEN}]\d\d[{HYPHEN}]\d\d
      | \(?0\d\d\)?{JOIN}{{1,2}}\d{{3}}{JOIN}?\d\d{JOIN}?\d\d
      | \(\d{{2,5}}\){JOIN}{{0,2}}\d{{2,3}}{JOIN}?\d{{2,3}}{JOIN}?\d\d
      | (?:1{DOT})?(?:\([2-9]\d\d\){DOT}?[2-9]\d\d{DOT}\d{{4}} | [2-9]\d\d(?:\.\d{{3}}\.|[{HYPHEN}]\d{{3}}[{HYPHEN}])\d{{4}}
        | (?<!\d{GAP})[2-9]\d\d{GAP}[2-9]\d\d{GAP}\d{{4}}(?!{GAP}\d))
      | 07\d{{9}} | 07\d{{3}}{JOIN}\d{{3}}{JOIN}?\d{{3}} | \(?0[12]\d{{1,3}}\)?{JOIN}\d{{3,4}}{JOIN}\d{{3,4}} | \(?01\d{{3}}\)?{JOIN}\d{{5,6}}""",
    "EMAIL": r"[\w.%+\-]{1,64}@(?:[\w\-]{1,63}\.){1,6}[^\W\d_]{2,24}",
    "PASSPORT": rf"""\d\d{GAP}?\d\d{GAP}?(?:№|N|No\.?){GAP}?\d{{6}}
      | серия{GAP}{{0,2}}:?{GAP}{{0,2}}(?:\d\d{GAP}?\d\d|\d\d|[^\W\d_]{{2}}),?{GAP}{{0,2}}(?:номер|№){GAP}{{0,2}}:?{GAP}{{0,2}}\d{{6,7}}
      | (?-i:[АA][ВB]|[ВB][МM]|[НH][ВB]|[КK][НH]|[МM][РP]|[МM][СC]|[КK][ВB]|[РP]{{2}}|SP|DP){GAP}?(?:№{GAP}?)?\d{{7}}""",
    "ACCOUNT": r"(?:40817|40820|423\d\d|426\d\d)(?:810|643|840|978|933|156)\d{12}",
}
NO_PART = r"(?<!\+)(?<!\d[.,\-/])"  # a phone is not the end of a longer number
FORMS = {
    kind: rule(rf"{START}{NO_PART if kind == 'PHONE' else ''}(?:{form}){END}") for kind, form in FORMS.items()
}
CHECKED = [
    ("PERSONAL_NUMBER", rule(rf"{START}{PERSONAL}{END}"), belarusian_person),
    ("INSURANCE_NUMBER", rule(rf"{START}{INSURANCE}{END}"), russian_insurance),
    ("TAX_NUMBER", rule(rf"{START}\d{{12}}{END}"), russian_tax),
    ("TAX_NUMBER", rule(rf"{START}[ABCEHKMАВСЕНКМ][ABCEHKMOPTАВСЕНКМОРТ]\d{{7}}{END}"), belarusian_tax),
    ("CARD", rule(rf"{START}(?:[2-6]\d{{15}}|\d{{4}}(?:{JOIN}{{1,3}}\d{{4}}){{3}}){END}"), luhn),
]
IBAN = rule(rf"{START}[A-Z]{{2}}\d\d(?:{GAP}?[A-Z0-9]{{4}}){{2,7}}(?:{GAP}?[A-Z0-9]{{1,3}})?{END}")

# --- the word before a number, and the form that is enough beside it

WORDS = {
    "PHONE": (
        r"тел(?:ефон\w{0,3})?|моб(?:ильн\w{2,3})?|факс|вайбер|в[ао]тсап|phones?|tel(?:ephone)?|mobile|cell|fax|whatsapp|viber"
        r"|(?:call|text|ring|reach|звони\w{0,2}|позвони\w{0,2}|набери\w{0,2})(?:{G}(?:me|us|him|her|at|on|мне|нам|ему|ей|на|по)){1,2}",
        r"[^\d\n$€£₽]{0,25}?",
        LOCAL,
    ),
    "BIRTH_DATE": (
        r"рожд\w{0,6}|родил\w{0,3}|д\.{G}?р\.?|др|born|birth\w{0,5}|dob|d\.o\.b\.?",
        r"(?:(?!выда|issue)[^\d\n]){0,30}?",
        DATE,
    ),
    "PASSPORT": (
        r"(?:загран)?паспорт\w{0,3}|passports?",
        r"[^\d\n]{0,60}?",
        rf"\d\d{GAP}?\d\d{GAP}?(?:№{GAP}?|номер{GAP})?\d{{6}} | \d\d{GAP}?(?:№{GAP}?)?\d{{7}} | [^\W\d_]{{2}}{GAP}?(?:№{GAP}?)?\d{{7}}",
    ),
    "PERSONAL_NUMBER": (
        # `личный номер`, `идентификационного номера`; of `личным (идентификационным) номером` the second word is enough
        r"(?:личн|идентификац)[^\W\d_]{2,7}\)?{G}?(?:номер\w{0,3}|№)|(?:personal|identification|national){G}(?:number|no\.?|id)",
        r"[^\d\n]{0,30}?",
        PERSONAL,
    ),
    "TAX_NUMBER": (
        r"инн|унп|плательщик\w{0,2}|inn|unp|tin|tax(?:payer)?",
        r"[^\d\n]{0,30}?",
        r"\d{12}|[ABCEHKMАВСЕНКМ][ABCEHKMOPTАВСЕНКМОРТ]\d{7}",
    ),
    "INSURANCE_NUMBER": (
        r"снилс|страхов\w{2,8}|snils|insurance|social{G}security",
        r"[^\d\n]{0,40}?",
        f"{INSURANCE}|{PERSONAL}",  # in Belarus it is the personal number
    ),
    "ACCOUNT": (
        r"сч[её]т\w{0,3}|р/сч?|л/сч?|accounts?|acct|a/c",
        r"[^\d\n]{0,40}?",
        rf"\d{{20}}|\d{{5}}[.{SPACE}]\d{{3}}[.{SPACE}]\d[.{SPACE}]\d{{4}}[.{SPACE}]\d{{7}}",
    ),
}
WORDS = {
    kind: rule(rf"(?<![^\W_])(?:{word.replace('{G}', GAP)})(?![^\W_]){gap}{START}(?P<value>{form}){END}")
    for kind, (word, gap, form) in WORDS.items()
}
NEXT_PHONE = rule(rf"{GAP}?(?:,|;|/|и|or|and){GAP}{{0,2}}(?P<value>{LOCAL})")
BORN_AFTER = rule(rf"{START}(?P<value>{DATE}){GAP}{{0,2}},?{GAP}?\(?(?:г\.?{GAP}?р\b|г(?:ода?|\.)?{GAP}?рожд|рожд)")

# --- a value that its field or its column names

ENOUGH = {  # what a value must hold to be what the name says; the rest of a cell may be anything
    "PERSON": rule(r"[^\W\d_]{2}"),
    "PHONE": rule(rf"\d(?:{SEP}\d){{4,14}}"),
    "EMAIL": rule(r"@"),
    "ADDRESS": rule(r"(?s:[^\W\d_]{2}.*\d|\d.*[^\W\d_]{2})"),
    "BIRTH_DATE": rule(DATE),
    "PASSPORT": rule(r"\d(?:\D{0,3}\d){5}"),
    "CARD": rule(r"\d(?:\D?\d){11}"),
    "IBAN": rule(r"[A-Z]{2}\d\d.{8}"),
    None: rule(r"\d(?:\D?\d){6}"),
}
PAIR = rule(r"""(?<![\w"])(?:"(?P<quoted>[^"\n]{2,40})"|(?P<bare>[^\W\d][\w\-.]{1,39}))\s?[:=]\s?
  (?:"(?P<text>[^"\n]{1,200})"|(?P<number>[^\s"',;{}\[\]][^\s"',;{}\[\]|]{0,60}))""")
CELLS = {
    "|": re.compile(r"[^|\n]+"),
    "\t": re.compile(r"[^\t\n]+"),
    ";": re.compile(r'"(?:[^"\n]|"")*"|[^;\n]+'),
    ",": re.compile(r'"(?:[^"\n]|"")*"|[^,\n]+'),
    "  ": re.compile(r"\S+(?: \S+)*"),
}


def field(name):
    """The kind a field's name, a column's heading or a label stands for. Its spelling is decided here and nowhere else."""
    if len(name) > LONGEST:
        return None
    return FIELDS.get(re.sub(r"[ \-_]+", "_", unicodedata.normalize("NFC", name).strip(EDGE + ":_").lower()))


def named(kind, text, a, b):
    """The value of a field that says what it is: the whole value without its quotes and spaces, each row of it by itself."""
    if ENOUGH.get(kind, ENOUGH[None]).search(text, a, b):
        for row in ROWS.finditer(text, a, b):
            left = row.end() - len(row.group().lstrip(EDGE))
            right = row.start() + len(row.group().rstrip(EDGE))
            if any(c.isalnum() for c in text[left:right]):
                yield left, right, kind


def forms(text, kind):
    for m in FORMS[kind].finditer(text):
        yield *m.span(), kind


def checked(text):
    for kind, form, good in CHECKED:
        for m in form.finditer(text):
            if good(m.group()):
                yield *m.span(), kind
    for m in IBAN.finditer(text):
        end = m.end()
        while end > m.start() + 14:  # a word in capitals may stand behind it
            if iban(text[m.start() : end]):
                yield m.start(), end, "IBAN"
                break
            end = max(m.start(), *(text.rfind(space, m.start(), end) for space in "\t \u00a0"))


def words(text, kind):
    for m in WORDS[kind].finditer(text):
        while m:
            yield *m.span("value"), kind
            m = NEXT_PHONE.match(text, m.end()) if kind == "PHONE" else None
    if kind == "BIRTH_DATE":
        for m in BORN_AFTER.finditer(text):
            yield *m.span("value"), kind


def pairs(text):
    """`"phone": "29 123 45 67"` and `phone=291234567` inside a text."""
    for m in PAIR.finditer(text):
        kind = field(m["quoted"] or m["bare"])
        value = "text" if m["text"] else "number"
        if kind and (m["text"] or kind not in ("PERSON", "ADDRESS")):
            yield from named(kind, text, *m.span(value))


def tables(rows):
    """A column whose heading names it, down to the end of the table."""
    at, sign, columns, count = 0, None, {}, 0
    for line in rows.split("\n"):
        cells = {s: _cells(line, s, form) for s, form in CELLS.items() if s in line}
        for s, found in cells.items():
            heads = {i: kind for i, (a, b) in enumerate(found) if (kind := field(line[a:b]))}
            if heads and len(found) > 1:
                sign, columns, count = s, heads, len(found)
                break
        else:
            found = cells.get(sign, ())
            if not line.strip():
                sign = None
            elif len(found) == count or sign != "  ":
                for i, kind in columns.items():
                    if i < len(found):
                        for a, b, k in named(kind, line, *found[i]):
                            yield at + a, at + b, k
        at += len(line) + 1


def _cells(line, sign, form):
    """The places of a line's cells; an empty cell counts, so that the columns stay in step."""
    if sign == "  ":
        return [m.span() for m in form.finditer(line)]
    out, at = [], int(line.startswith("\ufeff"))  # a quote behind it still opens a cell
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


STEPS = [
    *(lambda view, kind=kind: words(view.seen, kind) for kind in WORDS),
    *(lambda view, kind=kind: forms(view.seen, kind) for kind in FORMS),
    lambda view: checked(view.seen),
    lambda view: pairs(view.seen),
    lambda view: tables(view.rows),
]
