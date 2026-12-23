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
]


def units(s):
    return len(s.encode("utf-16-le", "surrogatepass")) // 2


class Views(unittest.TestCase):
    def test_every_place_of_the_view_is_its_place_in_the_text(self):
        chance = random.Random(1)
        for _ in range(3000):
            pieces = chance.choices(PIECES, k=chance.randint(1, 14))
            text, seen, _ = ("".join(part) for part in zip(*pieces))
            view = View(text)
            self.assertEqual(view.seen, seen)
            i = chance.randrange(len(pieces))
            before, inside = pieces[:i], pieces[i : chance.randint(i + 1, len(pieces))]
            a = len("".join(p[1] for p in before))
            place = view.place(a, a + len("".join(p[1] for p in inside)), "PERSON")
            start = units("".join(p[0] for p in before))
            stands, reads = ("".join(p[k] for p in inside) for k in (0, 2))
            expected = [start, start + units(stands), "PERSON"]
            self.assertEqual(place, expected if stands == reads else [*expected, reads], ascii(text))

    def test_an_escaped_backslash_begins_nothing(self):
        self.assertEqual(View(r"C:\\new").seen, "C:\\new")
        self.assertEqual(View(r"\\u0418").seen, r"\u0418")


if __name__ == "__main__":
    unittest.main()
