import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[2]))
from view import View  # noqa: E402

# As it stands in the text, as it is searched, as it reads when an escape is inside.
PIECES = [
    *((c, c, c) for c in "аЯb7 _-./\n\"'🙂😀"),
    (r"\u0418", "И", "И"),
    (r"\u0069", "i", "i"),
    (r"\ud83d\ude42", "🙂", "🙂"),
    (r"\/", "/", "/"),
    (r"\"", '"', '"'),
    (r"\\", "\\", "\\"),
    (r"\n", " ", " "),
    (r"\t", " ", " "),
    (r"\x", r"\x", r"\x"),
    ("и\u0306", "й", "и\u0306"),
    ("e\u0301", "é", "e\u0301"),
    ("x\u0301", "x\u0301", "x\u0301"),
    (r"\u0435\u0308", "ё", "е\u0308"),
    ("\ud800", "\ufffd", "\ud800"),
    (r"\ud800", "\ufffd", "\ufffd"),
    (r"\b", "\b", "\b"),
    (r"\f", "\f", "\f"),
    *((c, c, c) for c in map(chr, range(0x20))),
    *((f"\\u{ord(c):04x}", c, c) for c in map(chr, range(0x20))),
    # Joined, these would be longer than they stand.
    *((c, c, c) for c in ("x\u0344\u0344", "\ufb2c\u0301", "\ufb2d\u0301", "b" + "\u0344" * 4)),
]
BREAKS = {r"\n": "\n", r"\t": "\t", r"\r": "\r"}


def units(s):
    return len(s.encode("utf-16-le", "surrogatepass")) // 2


class Views(unittest.TestCase):
    def test_every_place_of_the_view_is_its_place_in_the_text(self):
        chance = random.Random(1)
        for _ in range(10_000):
            pieces = chance.choices(PIECES, k=chance.randint(1, 14))
            text, seen, _ = ("".join(part) for part in zip(*pieces))
            view = View(text)
            self.assertEqual(view.seen, seen)
            self.assertEqual(view.rows, "".join(BREAKS.get(p[0], p[1]) for p in pieces))
            i = chance.randrange(len(pieces))
            before, inside = pieces[:i], pieces[i : chance.randint(i + 1, len(pieces))]
            a = len("".join(p[1] for p in before))
            place = view.place(a, a + len("".join(p[1] for p in inside)), "PERSON")
            start = units("".join(p[0] for p in before))
            stands, reads = ("".join(p[k] for p in inside) for k in (0, 2))
            expected = [start, start + units(stands), "PERSON"]
            self.assertEqual(place, expected if stands == reads else [*expected, reads], ascii(text))

    def test_a_letter_whose_joined_form_is_longer_moves_nothing(self):
        for begin in ("x\u0344\u0344", "\ufb2c\u0301", "\ufb2d\u0301", "x b" + "\u0344" * 4, "  " + "\u0344" * 4, "e\u0301\u0344\u0344"):
            text = begin + " Лев"
            view = View(text)
            at = view.seen.index("Лев")
            self.assertEqual(view.place(at, at + 3, "PERSON"), [len(begin) + 1, len(text), "PERSON"], ascii(begin))

    def test_a_control_character_is_only_itself(self):
        for c in map(chr, range(0x20)):
            for written in (c, f"\\u{ord(c):04x}"):
                text = f"Лев{written}Анна"
                view = View(text)
                self.assertEqual((view.seen, view.rows), (f"Лев{c}Анна",) * 2)
                reads = [] if written == c else [f"Лев{c}Анна"]
                self.assertEqual(view.place(0, 8, "PERSON"), [0, len(text), "PERSON", *reads])

    def test_an_escaped_backslash_begins_nothing(self):
        self.assertEqual(View(r"C:\\new").seen, "C:\\new")
        self.assertEqual(View(r"\\u0418").seen, r"\u0418")


if __name__ == "__main__":
    unittest.main()
