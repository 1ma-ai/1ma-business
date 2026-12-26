"""The one view of a text: what is searched instead of the text, and the way back to it.

In the view the escapes of JSON read as JSON reads them, and what Unicode calls equal is written in one way: a letter
written as letter + mark is one letter.
The text itself never changes: every place found in the view is a place in the text.
"""

import re
import unicodedata
from array import array
from bisect import bisect_left
from weakref import WeakKeyDictionary

ESCAPE = re.compile(
    r"\\(?:u([dD][89abAB][0-9a-fA-F]{2})\\u([dD][c-fC-F][0-9a-fA-F]{2})|u([0-9a-fA-F]{4})|([\"/\\bfntr]))"
)
SPLIT = re.compile(r"[^\W\d_][\u0300-\u036f]+|[\u212a\u212b]")  # and the two letters that are signs too: K and Å
HALF = re.compile("[\ud800-\udfff]")  # half of a character pair: no letter, and no tokenizer takes it
WIDE = re.compile("[\U00010000-\U0010ffff]")  # two units in JavaScript
SIGNS = {"b": "\b", "f": "\f"}
# An escaped line break or tab stands as one of these until it is known who reads it. No text holds them: they are
# halves of a pair, and those are taken out before.
SIGNS |= {"n": "\ud800", "t": "\ud801", "r": "\ud802"}
AS_SPACE = str.maketrans("\ud800\ud801\ud802", "   ")
AS_BREAK = str.maketrans("\ud800\ud801\ud802", "\n\t\r")
AS_END = str.maketrans("\ud800\ud801\ud802", "\r\t\r")


def _signs(category):
    return [c for c in map(chr, range(0x1_0000)) if unicodedata.category(c) == category]


# A rule reads one space, one hyphen and one end of a line (`clean`): what it takes, guards against and is cut at is then
# the same for all of them. The long dashes are signs of a sentence and stay what they are.
SPACES = re.compile(rf"[{''.join(_signs('Zs'))}]|\r(?=\r?\n)")
HYPHENS = re.compile(
    rf"[\u2212{''.join(c for c in _signs('Pd') if c not in '-\u2015' and 'EM DASH' not in unicodedata.name(c))}]"
)
CLEAN = WeakKeyDictionary()  # every rule asks for it; it goes with its view


def clean(view):
    """The rows of a view with one sign for every space, hyphen and end of a line; each place stays what it was."""
    if view not in CLEAN:
        CLEAN[view] = HYPHENS.sub("-", SPACES.sub(" ", view.rows)).replace("\r", "\n")
    return CLEAN[view]


def _read(m):
    high, low, one, sign = m.groups()
    if high:
        return chr(0x10000 + ((int(high, 16) - 0xD800) << 10) + int(low, 16) - 0xDC00)
    return HALF.sub("\ufffd", chr(int(one, 16))) if one else SIGNS.get(sign, sign)


def _joined(m):
    return unicodedata.normalize("NFC", m.group())


def _replace(pattern, new, text, start):
    """The text with every match replaced; `start` says for each character where it begins in the original."""
    parts, begins, at = [], array("I"), 0
    for m in pattern.finditer(text):
        s = new(m)
        parts += text[at : m.start()], s
        # A joined letter begins where its split form began; what could not be joined keeps its own place. A few marks
        # have a joined form that is longer than what is written: what is more has the place of the last mark.
        begins += start[at : m.start() + 1] + start[max(m.start(), m.end() - len(s)) + 1 : m.end()]
        begins += start[m.end() - 1 : m.end()] * (len(s) - len(m.group()))
        at = m.end()
    return "".join([*parts, text[at:]]), begins + start[at:]


class View:
    """`rows` is searched: escaped line breaks and tabs are real ones there, and what is found ends at them. `seen` is
    the same for the words beside a number: an escaped line break ends the number there, but the word before it is heard."""

    def __init__(self, text):
        self.text, self.start = text, None
        seen = HALF.sub("\ufffd", text)
        if "\\" in seen or SPLIT.search(seen):
            seen, start = _replace(ESCAPE, _read, seen, array("I", range(len(text) + 1)))
            seen, self.start = _replace(SPLIT, _joined, seen, start)
        self.seen = self.rows = seen
        if self.start:
            self.seen, self.rows = seen.translate(AS_END), seen.translate(AS_BREAK)
        self.wide = [m.start() for m in WIDE.finditer(text)]

    def place(self, a, b, kind):
        """A range of the view as the answer gives it: units of UTF-16, and how it reads if an escape is inside."""
        if self.start:
            a, b = self.start[a], self.start[b]
        out = [a + bisect_left(self.wide, a), b + bisect_left(self.wide, b), kind]
        cut = self.text[a:b]
        reads = ESCAPE.sub(lambda m: _read(m).translate(AS_SPACE), cut)
        return out if reads == cut else [*out, reads]
