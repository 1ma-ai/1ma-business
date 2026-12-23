"""Rules for numbers: they run on the whole view of a text, and a number counts by its form, its check digits,
the word before it, the heading of its column or the name of its field. No model, no list of people."""

import json
import re
import unicodedata
from bisect import bisect_right
from functools import partial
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
GAP = r"[\t ]"  # around a word; a tab is the border of a cell, so no number holds one
JOIN, DOT = "[ -]", "[ .-]"  # what stands between two groups of a number
SEP = r"(?:[ ).-]{0,3}|[ .-]{0,2}\((?=\d{1,5}\)))"  # between two digits of a phone
NEAR = r"\)?(?:[ -]{0,2}|\.)"  # the same where the phone may be over: behind ` - ` or a bracket stands another number
EDGE = " \t\r\n\ufeff\"'*"  # around a name or a value and no part of it; U+FEFF is what a file may begin with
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
  | ["«“]?{DAY}(?:st|nd|rd|th)?["»”]?[ ]{{1,2}}(?:of[ ])?{MONTH}[ ]{{0,2}},?[ ]{{0,2}}{YEAR}(?:[ ]?г(?:ода|\.)?)?
  | {MONTH}[ ]{{1,2}}{DAY}(?:st|nd|rd|th)?,?[ ]{{1,2}}{YEAR})(?!\d)"""

PERSONAL = r"\d{7}[ABCHKEMАВСНКЕМ]\d{3}(?:[PР][BВ]|[BВ][AАIІ])\d"
INSURANCE = rf"\d{{3}}{JOIN}{{0,2}}\d{{3}}{JOIN}{{0,2}}\d{{3}}{JOIN}{{0,2}}\d\d"

# Inside Belarus, by its numbering plan (the public data of libphonenumber, region BY): 8, 0, a code and a number, nine
# digits together. The code has two digits for Minsk and the mobile operators, three for a region, four for a district.
MOBILE, REGION = "(?:17|25|29|33|44)", r"(?:1[5-7]|2[1-3])\d"
BELARUS = rf"""(?:8{JOIN}{{0,2}}\(0|8{JOIN}{{1,2}}0|80{JOIN}{{0,2}}\(?)
  (?:{MOBILE}\)?{JOIN}{{0,2}}\d{{3}}{JOIN}?\d\d{JOIN}?\d\d | {REGION}\)?{JOIN}{{0,2}}\d\d{JOIN}?\d\d{JOIN}?\d\d
    | {REGION}\d\)?{JOIN}{{0,2}}(?:\d\d{JOIN}?\d{{3}}|\d{JOIN}?\d\d{JOIN}?\d\d))"""

FORMS = {
    "PHONE": rf"""\+7(?:{SEP}\d){{10}} | \+375(?:{SEP}\d){{9}} | \+1(?:{SEP}\d){{10}}
      | \+44(?:{JOIN}?\(0\))?(?:{SEP}\d){{8}}(?:{NEAR}\d){{1,2}}(?<!\d\d[ ]\d) | \+\d{{1,3}}(?:{SEP}\d){{7}}(?:{NEAR}\d){{1,4}}(?<!\d\d[ ]\d)
      | 8[ ]?[(. -]{{1,2}}\d{{3}}[). -]{{0,2}}\d{{3}}{DOT}?\d\d{DOT}?\d\d | {BELARUS}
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

# A phone beside its word may have any groups: first the known ones, then two pairs with hyphens at the end, then whatever
# digits stand near each other. A price and a date do not count: "телефон стоит 12 500 руб."
MONEY = rf"{GAP}?(?:руб|р\.|₽|byn|usd|eur|rub|\$|€|£|%|шт|тыс|млн|коп)"
SUM = r"\d{1,3}(?:[ ]\d{3})+"


def _sum(length):
    """A sum of so many digits, with spaces or without."""
    return rf"\d{{{(length - 1) % 3 + 1}}}(?:[ ]?\d{{3}}){{{(length - 1) // 3}}}"


# `12500-13000 руб.` is a range, and `291234567 - 500 руб.` a phone and a price: a range ends as long as it begins.
RANGE = "|".join(rf"{_sum(n)}[ ]?-[ ]?(?:{_sum(n)}|{_sum(n + 1)})" for n in range(4, 8))
NO_SUM = rf"""(?!(?:{SUM}[ ]?-[ ]?)?{SUM}(?![ ]?-?\d) | \d{{1,3}}[ ]?-[ ]?\d{{1,3}}(?:[ ]000)+(?![ ]?-?\d)
  | (?:{RANGE}){MONEY})"""
# Five or six digits written like a date are a phone only right behind the word: "телефон куплен 25-12-24" is a date.
NO_DATE = rf"(?:(?(beside)(?=\d\d?-\d\d-\d\d(?![.-]?\d))|(?!))|(?=\d\d?-\d\d-\d\d-\d)|(?!{DATE}))"
GROUPS = rf"{MOBILE}{JOIN}\d{{3}}{JOIN}\d\d{JOIN}\d\d"
OVER = r"(?![^\W_]|[.-]\d)"
KNOWN = rf"(?:{FORMS['PHONE']} | {MOBILE}(?:{JOIN}\d{{3}}{JOIN}\d\d{JOIN}\d\d|\d{{7}}(?!{MONEY}))){OVER}"  # its groups alone say what it is
LOCAL = rf"""{NO_SUM}{NO_DATE}(?:
  (?:{FORMS["PHONE"]} | {GROUPS} | [+(]{{0,2}}\d(?:{SEP}\d){{0,9}}?-\d\d-\d\d){OVER}
  | [+(]{{0,2}}\d(?:{SEP}\d){{4}}(?:(?:{NEAR}\d){{0,8}}(?:[ ]-[ ]\d\d){{2}}|(?:{NEAR}\d){{0,10}}(?<!\d\d[ ]\d))(?!\d|{MONEY}))"""

NO_PART = r"(?<!\+)(?<!\d[.,\-/])"  # a phone is not the end of a longer number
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

NUMBERS = {  # the form of a number beside its word, or in a field with its name
    "PHONE": LOCAL,
    "BIRTH_DATE": DATE,
    "PASSPORT": r"\d\d[ ]?\d\d[ ]?(?:№[ ]?|номер[ ])?\d{6} | \d\d[ ]?(?:№[ ]?)?\d{7} | [^\W\d_]{2}[ ]?(?:№[ ]?)?\d{7}",
    "PERSONAL_NUMBER": PERSONAL,
    "TAX_NUMBER": r"\d{12}|[ABCEHKMАВСЕНКМ][ABCEHKMOPTАВСЕНКМОРТ]\d{7}",
    "INSURANCE_NUMBER": f"{INSURANCE}|{PERSONAL}",  # in Belarus it is the personal number
    "ACCOUNT": rf"\d{{20}}|\d{{5}}{DOT}\d{{3}}{DOT}\d{DOT}\d{{4}}{DOT}\d{{7}}",
}
IN_FIELD = {  # what is a number in a row of a field, whatever its other rows are
    kind: rule(rf"(?P<beside>){START}(?P<value>{form}){END}") for kind, form in {**NUMBERS, "CARD": CARD, "IBAN": IBAN}.items()
}
# Right behind a word: signs only, or a colon.
BESIDE = r"[^\w\n$€£₽]{0,6}?|[^\d\n$€£₽]{0,25}?:[ ]{0,2}"
WORDS = {  # the words, and what may stand between them and the number
    "PHONE": (
        r"(?P<noun>тел(?:ефон\w{0,3})?|моб(?:ильн\w{2,3})?|факс|вайбер|в[ао]тсап|phones?|tel(?:ephone)?|mobile|cell|fax|whatsapp|viber)"
        r"|(?:call|text|ring|reach|звони\w{0,2}|позвони\w{0,2}|набери\w{0,2})(?:{G}(?:me|us|him|her|at|on|мне|нам|ему|ей|на|по)){1,2}",
        rf"(?:(?(noun)(?P<beside>{BESIDE})|(?!))|[^\d\n$€£₽]{{0,25}}?)",
    ),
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
WORDS = {
    kind: rule(rf"(?<![^\W_])(?:{word.replace('{G}', GAP)})(?![^\W_]){gap}{START}(?P<value>{NUMBERS[kind]}){END}")
    for kind, (word, gap) in WORDS.items()
}
BORN_AFTER = rule(rf"{START}(?P<value>{DATE}){GAP}{{0,2}},?{GAP}?\(?(?:г\.?{GAP}?р\b|г(?:ода?|\.)?{GAP}?рожд|рожд)")
# The word counts for the next phone too: behind a sign or `or`, or behind a space alone if its groups are those of a phone.
AND = r"(?:[,;/]|(?:и|or|and)(?![^\W_]))"
PHONE, DIGIT = rule(KNOWN), re.compile(r"\d")
NEXT_PHONE = rule(rf"(?P<beside>{GAP}?{AND}{GAP}{{0,2}})(?P<value>{LOCAL}){END} | [ ](?:-[ ])?(?P<known>{KNOWN})")
# The same on the next line, where a phone that begins its line counts too if the one above it began its own.
NEXT_ROW = rule(
    rf"""(?P<beside>[ ]{{0,2}}(?P<sign>{AND}|[.)])?[ ]*\n{GAP}*(?P<and>{AND}[ ]{{0,2}})?[^\w\n$€£₽+(]{{0,4}})
    (?:(?P<known>{KNOWN})|(?P<value>{LOCAL}){END})"""
)

# --- a value that its field or its column names

ENOUGH = {  # what a value must hold to be what the name says; the rest of a cell may be anything
    "PERSON": rule(r"[^\W\d_]{2}"),
    "PHONE": rule(r"\d(?:[\t ().-]{0,3}\d){4}"),
    "EMAIL": rule(r"@"),
    "ADDRESS": rule(r"(?s:[^\W\d_]{2}.*\d|\d.*[^\W\d_]{2})"),
    "BIRTH_DATE": rule(DATE),
    "PASSPORT": rule(r"\d(?:\D{0,3}\d){5}"),
    "CARD": rule(r"\d(?:\D{0,3}\d){11}"),
    "IBAN": rule(r"[A-Z]{2}\d\d.{8}"),
    None: rule(r"\d(?:\D?\d){6}"),
}
PAIR = rule(r"""(?<![\w"])(?:"(?P<quoted>[^"]{2,40})"|(?P<bare>[^\W\d][\w\-.]{1,39}))\s?[:=](?:[ ]{0,2}\n|\s)?
  (?:"(?P<text>[^"]{1,200})"|(?P<number>[^\s"',;{}\[\]][^\s"',;{}\[\]|]{0,60}))""")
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
    name = HYPHENS.sub("-", SPACES.sub(" ", unicodedata.normalize("NFC", name))).strip(EDGE + ":_")
    return FIELDS.get(re.sub(r"[ \-_]+", "_", name.lower()))


class Row(tuple):
    """A place (start, end, kind) that says nothing by itself: a row of a field that has several, or a part of a number
    that goes on below. `whole` is where all of it begins and ends."""

    def __new__(cls, start, end, kind, whole):
        row = super().__new__(cls, (start, end, kind))
        row.whole = whole
        return row


def named(kind, value, at=0):
    """The value of a field that says what it is, without its quotes and spaces; `at` is where it begins."""
    if not ENOUGH.get(kind, ENOUGH[None]).search(value):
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
    for a, b in rows:
        yield Row(a, b, kind, (rows[0][0], rows[-1][1]))
        if kind in IN_FIELD:
            for m in IN_FIELD[kind].finditer(value[a - at : b - at]):
                yield a + m.start("value"), a + m.end("value"), kind


def pairs(text):
    """`"phone": "29 123 45 67"` and `phone=291234567` inside a text."""
    m = PAIR.search(text)
    while m:
        kind = field(m["quoted"] or m["bare"])
        value = "text" if m["text"] else "number"
        if kind and (m["text"] or kind not in ("PERSON", "ADDRESS")):
            yield from named(kind, m[value], m.start(value))
        # What is quoted over a line end may be no value but what stands between two of them.
        m = PAIR.search(text, m.start(value) if "\n" in m[value] else m.end())


# --- a number by its form, its check digits or the word before it: (where the match begins and ends, the number, its kind)


def forms(kind, text):
    for m in FORMS[kind].finditer(text):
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


def words(kind, text):
    for m in WORDS[kind].finditer(text):
        yield *m.span(), *m.span("value"), kind


def born_after(text):
    for m in BORN_AFTER.finditer(text):
        yield *m.span(), *m.span("value"), "BIRTH_DATE"


RULES = [
    *(partial(words, kind) for kind in WORDS),
    born_after,
    *(partial(forms, kind) for kind in FORMS),
    *(partial(checked, *one) for one in CHECKED),
]


BY_PHONE = RULES[0]
BY_SIGN = partial(forms, "EMAIL")  # the only one that needs no digit


def on_lines(rule, text):
    for _, end, a, b, kind in rule(text):
        yield a, b, kind
        if rule is BY_PHONE:
            yield from more_phones(text, a, b)


def more_phones(text, a, b):
    """The phones that follow the one from a to b, each as if it stood behind the word itself."""
    column = not text[text.rfind("\n", 0, a) + 1 : a].strip(" \t-*")  # it begins its line
    while True:
        if m := NEXT_PHONE.match(text, b):
            column = False
        elif (m := NEXT_ROW.match(text, b)) and (m["known"] or column or m["and"] or (m["sign"] or ".") not in ".)"):
            column = True
        else:
            return
        a, b = m.span("known" if m["known"] else "value")
        yield a, b, "PHONE"


def over_breaks(rule, text):
    """A rule over one line end, which reads as a space there: a word and its number on the next line, a number that
    goes on there. It only adds to what the lines give by themselves. An empty line is never looked over."""
    for flat, rows in _two_lines(text):
        for start, stop, a, b, kind in rule(flat):
            begin, end, first, second = rows[bisect_right(rows, start, key=lambda row: row[0]) - 1]
            if not start < end < stop:
                continue
            if not a < end < b:
                if a > end and _is_cell(flat, begin, end, b):
                    continue
                shift = second - end - 1 if a > end else first - begin
                yield a + shift, b + shift, kind
                if rule is BY_PHONE:
                    yield from more_phones(text, a + shift, b + shift)
            elif not _whole(rule, flat[start:end], kind, flat[a:b], end - a):
                whole = a + first - begin, second + b - end - 1
                yield Row(whole[0], end + first - begin, kind, whole)
                yield Row(second, whole[1], kind, whole)
                if rule is BY_PHONE:
                    yield from more_phones(text, second, whole[1])


def _two_lines(text, size=50_000):
    """Each line with the one below it, a space between them, many in one string; and for each where it begins in the
    string, where its line end is, and where the two lines begin in the text."""
    parts, rows, length, before, at = [], [], 0, "", 0
    for line in text.split("\n"):
        here = line.strip(" ") if line.strip() else ""
        there = at + len(line) - len(line.lstrip(" "))
        if before and here and (DIGIT.search(before) or DIGIT.search(here)):
            rows.append((length, length + len(before), above, there))
            parts.append(f"{before} {here}\n")
            length += len(parts[-1])
            if length > size:
                yield "".join(parts), rows
                parts, rows, length = [], [], 0
        before, above, at = here, there, at + len(line) + 1
    if rows:
        yield "".join(parts), rows


def _whole(rule, line, kind, value, length):
    """Whether the part of a number before the line end is a number itself, so that what stands below it is another one.
    A phone whose groups are known only together is one number."""
    if not any(b - a == length and b == len(line) for _, _, a, b, _ in rule(line)):
        return False
    return kind != "PHONE" or not PHONE.fullmatch(value) or bool(PHONE.fullmatch(value[:length]))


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


# --- tables


def lines(view, text):
    """Where each line begins and ends, and whether it stands in a string of JSON that holds more than one line. Such a
    string ends at its quote, and what stands around it is a line outside. The view knows which signs are escapes; behind
    an escape that stands in no string, the quotes up to the real end of the line are those of the cells."""
    at, inside, plain, quote, start = 0, False, False, None, view.start
    for m in re.finditer(r'"|\n|\Z', text):
        i = m.start()
        escape = bool(start and m.group()) and start[i + 1] - start[i] > 1
        if m.group() == '"':
            if escape or plain:
                continue
            if inside:
                yield at, i, True
                at, inside = i + 1, False
            else:
                quote = i if quote is None else None  # it opens a string or closes one
            continue
        if escape and quote is not None:
            yield at, quote, False
            at, inside = quote + 1, True
        yield at, i, inside
        at, quote, inside, plain = i + 1, None, inside and escape, escape and not inside


def tables(view):
    """A column whose heading names it, down to the end of the table. A string of JSON is a text of its own."""
    text, outside, before = clean(view), {}, False
    for at, end, inside in lines(view, text):
        if inside and not before:
            within = {}
        for a, b, kind in _row(text[at:end], within if inside else outside):
            yield at + a, at + b, kind
        before = inside


def _row(line, columns):
    """The values of a line under the headings above it. `columns` are theirs: the sign between the cells and, if that
    is spaces, how many cells there are -> place of a cell -> kinds, the newest heading first.

    A line with a listed word may be a heading or a row: `карта` names a column and a way to pay. It is a row if a column
    holds what its heading says and that is more than a name, and a heading if a listed word stands where a name should.
    Else it is read as both: what is found in it counts, and the columns above it go on together with its own."""
    if not line.strip():
        columns.clear()
        return
    cells = {s: _cells(line, s, form) for s, form in CELLS.items() if s in line}
    values, heading = [], False
    for (sign, count), kinds in columns.items():
        found = cells.get(sign, ())
        for i, (a, b) in enumerate(found if count in (0, len(found)) else ()):
            if i in kinds:
                listed = field(line[a:b])
                heading = heading or bool(listed) and "PERSON" in kinds[i]
                value = next(filter(None, (list(named(kind, line[a:b], a)) for kind in kinds[i])), [])
                values += value if not listed else []
    if all(kind == "PERSON" for *_, kind in values):
        if heading:
            columns.clear()
            values = []
        for sign, found in cells.items():
            heads = {i: kind for i, (a, b) in enumerate(found) if (kind := field(line[a:b]))}
            if heads and len(found) > 1:
                kinds = columns.setdefault((sign, len(found) if sign == "  " else 0), {})
                for i, kind in heads.items():
                    kinds[i] = [kind, *(other for other in kinds.get(i, ()) if other != kind)]
                break
    yield from values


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
    passes = [on_lines, over_breaks] if "\n" in text else [on_lines]
    return [*(partial(one, rule, text) for one in passes for rule in found), partial(pairs, text), partial(tables, view)]
