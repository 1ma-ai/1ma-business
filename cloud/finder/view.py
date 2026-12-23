"""The one view of a text: what is searched instead of the text, and the way back to it.

In the view the escapes of JSON read as JSON reads them, and a letter written as letter + mark is one letter.
The text itself never changes: every place found in the view is a place in the text.
"""

import re
import unicodedata
from array import array
from bisect import bisect_left

ESCAPE = re.compile(
    r"\\(?:u([dD][89abAB][0-9a-fA-F]{2})\\u([dD][c-fC-F][0-9a-fA-F]{2})|u([0-9a-fA-F]{4})|([\"/\\bfntr]))"
)
SPLIT = re.compile(r"[^\W\d_][\u0300-\u036f]+")
HALF = re.compile("[\ud800-\udfff]")  # half of a character pair: no letter, and no tokenizer takes it
WIDE = re.compile("[\U00010000-\U0010ffff]")  # two units in JavaScript
SIGNS = {"b": "\b", "f": "\f"}
# An escaped line break or tab stands as one of these until it is known who reads it. No text holds them: they are
# halves of a pair, and those are taken out before.
SIGNS |= {"n": "\ud800", "t": "\ud801", "r": "\ud802"}
AS_SPACE = str.maketrans("\ud800\ud801\ud802", "   ")
AS_BREAK = str.maketrans("\ud800\ud801\ud802", "\n\t\r")


def _read(m):
    high, low, one, sign = m.groups()
    if high:
        return chr(0x10000 + ((int(high, 16) - 0xD800) << 10) + int(low, 16) - 0xDC00)
    return HALF.sub("\ufffd", chr(int(one, 16))) if one else SIGNS.get(sign, sign)


def _joined(m):
    """A few marks have a joined form that is longer than what is written: they stay, so every letter has its own place."""
    joined = unicodedata.normalize("NFC", m.group())
    return joined if len(joined) <= len(m.group()) else m.group()


def _replace(pattern, new, text, start):
    """The text with every match replaced; `start` says for each character where it begins in the original."""
    parts, begins, at = [], array("I"), 0
    for m in pattern.finditer(text):
        s = new(m)
        parts += text[at : m.start()], s
        # A joined letter begins where its split form began; what could not be joined keeps its own place.
        begins += start[at : m.start() + 1] + start[m.end() - len(s) + 1 : m.end()]
        at = m.end()
    return "".join([*parts, text[at:]]), begins + start[at:]


class View:
    """`seen` is searched. `rows` is the same with escaped line breaks and tabs kept: a table's
    columns and the lines of a list end there."""

    def __init__(self, text):
        self.text, self.start = text, None
        seen = HALF.sub("\ufffd", text)
        if "\\" in seen or SPLIT.search(seen):
            seen, start = _replace(ESCAPE, _read, seen, array("I", range(len(text) + 1)))
            seen, self.start = _replace(SPLIT, _joined, seen, start)
        self.seen = self.rows = seen
        if self.start:
            self.seen, self.rows = seen.translate(AS_SPACE), seen.translate(AS_BREAK)
        self.wide = [m.start() for m in WIDE.finditer(text)]

    def place(self, a, b, kind):
        """A range of the view as the answer gives it: units of UTF-16, and how it reads if an escape is inside."""
        if self.start:
            a, b = self.start[a], self.start[b]
        out = [a + bisect_left(self.wide, a), b + bisect_left(self.wide, b), kind]
        cut = self.text[a:b]
        reads = ESCAPE.sub(lambda m: _read(m).translate(AS_SPACE), cut)
        return out if reads == cut else [*out, reads]
