"""From what was found to what is hidden: final ranges of one text, and the repeats over all texts of a request.

Ranges are places in a view (view.py): (start, end, kind). Everything here reads its `rows`: a line break or a tab,
written as itself or as an escape, ends a name and an address, because behind it stands another person's."""

import re
from array import array

from rules import clean

WORD = re.compile(r"(?:[^\W_]|[\u0300-\u036f])+")
TAG = re.compile(r"\[\[[A-Z_]{2,30}_\d{1,6}\]\]")
S = r"[ \u00a0]"  # between the parts of one value
ROW = r"\n\r\t\f\v\x85\u2028\u2029"  # between two rows or two columns
BREAK = r"\n\r\f\v\x85\u2028\u2029"  # between two rows
BLANKS = re.compile(rf"[{BREAK}][ {BREAK}]*| (?=[ {BREAK}])[ {BREAK}]+")  # more than one space
LONG = 100  # characters; a longer value is looked for by its beginning, not at each place of its first word
LINE = re.compile(rf"\S(?:[^{ROW}]*\S)?")  # what stands in a row, without the blanks of any kind around it

INITIALS = rf"(?P<i>[А-ЯЁІЎA-Z]\.(?:{S}{{0,2}}[А-ЯЁІЎA-Z]\.)?)"
BEFORE_NAME = re.compile(rf"(?<![^\W_]){INITIALS}{S}{{0,3}}\Z")
# In `Иванов, П. Петров` the letter is the next person's.
AFTER_NAME = re.compile(rf"(?:,(?!{S}{{0,3}}{INITIALS.replace('?P<i>', '?:')}{S}{{0,3}}[А-ЯЁІЎA-Z]))?{S}{{0,3}}{INITIALS}(?![^\W_])")
CYRILLIC = re.compile(r"[А-Яа-яЁёІіЎў]")


def _alnum(c):
    return c.isalnum() or "\u0300" <= c <= "\u036f"


def widen(rows, a, b):
    """To the borders of the words a range touches."""
    while a > 0 and _alnum(rows[a - 1]) and _alnum(rows[a]):
        a -= 1
    while b < len(rows) and _alnum(rows[b]) and _alnum(rows[b - 1]):
        b += 1
    return a, b


def join(rows, tokens):
    """Follow BIO predictions, keeping line and cell boundaries even inside one token."""
    out, previous = [], None
    for a, b, label in tokens:
        if label == "O":
            previous = None
            continue
        bio, kind = label.split("-", 1)
        for part in LINE.finditer(rows, a, b):
            start, end = part.span()
            if bio == "I" and previous == kind and not re.search(f"[{ROW}]", rows[out[-1][1]:start]):
                out[-1][1] = max(end, out[-1][1])
            else:
                out.append([start, end, kind])
            previous = kind
    return [(*widen(rows, a, b), kind) for a, b, kind in out if WORD.search(rows, a, b)]


def _initials(rows, a, b):
    """`Петров И. С.`, `И. С. Петров`, `Whitlock, G.`; only in the script of the name and on its line."""
    same = bool(CYRILLIC.search(rows, a, b))
    before = BEFORE_NAME.search(rows[max(0, a - 12) : a])
    if before and bool(CYRILLIC.search(before["i"])) == same:
        return a - len(before.group()), b
    after = AFTER_NAME.match(rows, b)
    if after and rows[a + 1] != "." and bool(CYRILLIC.search(after["i"])) == same:
        b = after.end()
    return a, b


def merge(places):
    """Overlapping ranges become one, of the kind of the longest."""
    out = []
    for a, b, kind in sorted(places, key=lambda p: (p[0], -p[1])):
        if out and a < out[-1][1]:
            if b - a > out[-1][3]:
                out[-1][2:] = kind, b - a
            out[-1][1] = max(b, out[-1][1])
        else:
            out.append([a, b, kind, b - a])
    return [(a, b, kind) for a, b, kind, _ in out]


def final(view, names, numbers):
    """What the models found (names) and what the rules found (numbers), as it will be hidden."""
    rows = view.rows
    out = [(*widen(rows, a, b), kind) for a, b, kind in numbers]
    for a, b, kind in names:
        if kind == "PERSON":
            while a < b and not _alnum(rows[a]):
                a += 1
            while a < b and not _alnum(rows[b - 1]):
                b -= 1
            if a < b:
                out.append((*_initials(rows, *widen(rows, a, b)), kind))
        else:
            out.append((a, b, kind))
    return merge((*widen(rows, a, b), kind) for a, b, kind in out)


class Repeats:
    """What was found once is hidden everywhere it is written the same way, whatever blanks stand between its words."""

    def __init__(self):
        # value -> kind; its first word, or its beginning if it is long -> length -> the value, or None for several of this length
        self.kinds, self.lengths = {}, {}
        self.last, self.stop, self.reach = None, None, {}  # the view looked at last, how far, up to where each kind is given

    def learn(self, view, places, words=True):
        """The values at these places and, for a name, its words too, if the place is that of names only."""
        rows = clean(view)
        for a, b, kind in places:
            found = [m for m in WORD.finditer(rows, a, b)]
            letters = [m.group() for m in found if not m.group().isdigit()]
            if b - a >= 4 and (letters or sum(len(m.group()) for m in found) >= 6):
                self._add(BLANKS.sub(" ", rows[found[0].start() : b]), found[0].group(), kind)
            if kind == "PERSON" and words:
                capital = any(w[0].isupper() for w in letters)
                for w in letters:
                    # `Лев`, `Li`, `ЖУК` repeat; two or three small letters are more often a word than a name
                    if (w[0].isupper() or not capital) and (len(w) >= 4 or (len(w) >= 2 and not w.islower())):
                        self._add(w, w, kind)

    def learn_rows(self, view, rows, names):
        """The rows of a field that repeat as a whole: a name of two or more words, by its label or by a word of a name that
        was found in the request."""
        for a, b, kind in rows:
            words = WORD.findall(view.rows, a, b)
            if len(words) > 1 and (kind == "PERSON" or not names.isdisjoint(words)):
                self.learn(view, [(a, b, "PERSON")], words=False)

    def _add(self, value, first, kind):
        if value in self.kinds:
            return
        self.kinds[value] = kind
        begin = value[:LONG] if len(value) > LONG else first
        same = self.lengths.get(begin, {})
        self.lengths[begin] = dict(sorted({**same, len(value): None if len(value) in same else value}.items(), reverse=True))

    def _beginning(self, rows, at, word):
        """The values that stand at this word, the longest first."""
        for begin in (rows[at : at + LONG], word):
            for n, one in self.lengths.get(begin, {}).items():  # a long value is compared in its place, not copied from it
                if rows.startswith(one, at) if one else len(one := rows[at : at + n]) == n and one in self.kinds:
                    yield one

    def find(self, view, start, stop):
        """The repeats that begin between start and stop. One look at each word, also inside a repeat: another may begin
        there. A row is given once for each kind, however many repeats it is in."""
        if self.last is None or self.last[0] is not view:
            whole = clean(view)
            self.last = view, whole, *flat(whole)
            self.stop = None
        if start != self.stop:
            self.reach = {}
        _, whole, rows, begins = self.last
        out, reach, self.stop = [], self.reach, stop
        tags = [m.span() for m in TAG.finditer(rows, max(0, start - 45), stop + 45)] if "[[" in rows else []
        for m in WORD.finditer(rows, start):
            at = m.start()
            if at >= stop:
                break
            inside = at == start and at and _alnum(rows[at - 1])  # the piece before ended in the middle of a word
            if inside or any(a < at < b for a, b in tags):
                continue
            for value in self._beginning(rows, at, m.group()):
                n, kind = len(value), self.kinds[value]
                if not (at + n < len(rows) and _alnum(rows[at + n - 1]) and _alnum(rows[at + n])):
                    a, b = (begins[at], begins[at + n - 1] + 1) if begins else (at, at + n)
                    if kind == "PERSON":
                        a, b = _initials(whole, a, b)
                    seen = reach.get(kind, 0)
                    if b > seen:
                        # what the last one gave is not read again, but for its last character, which joins the two
                        rows_of = LINE.finditer(view.rows, max(a, seen - 1), b)
                        out += [(*row.span(), kind) for row in rows_of if row.end() > seen]
                        reach[kind] = b
                    break
        return out


def flat(rows):
    """The rows with one space for all blanks between two words, and where each character stands in them."""
    parts, begins, at = [], array("I"), 0
    if not BLANKS.search(rows):
        return rows, None
    for m in BLANKS.finditer(rows):
        parts += rows[at : m.start()], " "
        begins.extend(range(at, m.start() + 1))
        at = m.end()
    begins.extend(range(at, len(rows)))
    return "".join([*parts, rows[at:]]), begins
