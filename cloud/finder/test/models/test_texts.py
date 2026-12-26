"""What the finder finds in the used texts, counted as the gate counts, and what it must leave alone.

The people in these texts are invented. `measured` marks the names that both runs of the measurement of December
2026 found, one on each kind of processor; each run found more, and the least number to be found is a count for either.
It passed over single letters, so it counted «А. Щ.» as found although no model had returned it: that name has no mark."""

import json
import unittest

from real import TEXTS, Real

import formats
import score

ROWS = [  # what stands on each row, and how many of these rows hold something to hide
    ("employees", ("Ковалёв Артём", "Лисицкая Марина", "Дроздов Илья"), 3),
    ("employees", ("Michael Turner", "Laura Bennett", "Peter Hughes"), 3),
    ("sites", ("ул. Сурганова, д. 5, кв. 7", "ул. Кирова, д. 12, кв. 3"), 2),
    ("note", ("Минск, ул. Сурганова, д. 5", "150000 руб. оплачено"), 1),
]
LOST = {("ru-b25", "Фому"), ("ru-b08", "Мкртчян Самвел")}  # agreed: both were found only by rules version 1 leaves out


def places(finder, text):
    """In characters, as the scorer reads an answer."""
    back = [i for i, c in enumerate(text) for _ in range(2 if ord(c) > 0xFFFF else 1)] + [len(text)]
    return [(back[a], back[b]) for a, b, *_ in finder.places(text)[0]]


class Texts(Real):
    def count(self, name, lang):
        texts = [text for text in score.load(TEXTS / name) if text["lang"] == lang]
        n, misses = score.count(texts, [places(self.finder, text["text"]) for text in texts])
        print(name, lang, dict(n))
        self.assertEqual(n["addresses_missed"], 0)
        return texts, n, {(text, value) for what, _, text, value in misses if what == "name"}

    def blind(self, lang, names, wrong):
        texts, n, missed = self.count("blind", lang)
        self.assertGreaterEqual(n["names_hidden"], names)
        self.assertLessEqual(n.get("wrong", 0), wrong)
        rows = [((text["id"], row["value"]), row) for text in texts for row in text["labels"]]
        self.assertEqual({name for name, row in rows if row["kind"] == "plain"} & missed, set())
        self.assertLessEqual({name for name, row in rows if "measured" in row} & missed, LOST)

    def test_the_blind_russian_texts(self):
        self.blind("ru", 205, 9)

    def test_the_blind_english_texts(self):
        self.blind("en", 221, 40)

    def test_the_older_texts(self):
        self.assertGreaterEqual(self.count("old60", "ru")[1]["names_hidden"], 68)
        self.assertGreaterEqual(self.count("old60", "en")[1]["names_hidden"], 61)

    def test_every_name_of_the_oldest_texts(self):
        texts = [json.loads(line) for line in (TEXTS / "old100.jsonl").read_text("utf-8").splitlines()]
        self.assertEqual(sum(len(text["names"]) for text in texts), 104)
        for text in texts:
            hidden = {i for a, b in places(self.finder, text["text"]) for i in range(a, b)}
            for a, b in text["names"]:
                self.assertEqual([i for i in range(a, b) if text["text"][i].isalnum() and i not in hidden], [], text["id"])

    def test_every_format_of_a_number(self):
        for lang, numbers in (("ru", formats.RU), ("en", formats.EN)):
            for kind, number, words in numbers:
                for text in formats.places(lang, number, words):
                    at = text.rindex(number := number.strip("<>"))
                    hidden = {i for a, b in places(self.finder, text) for i in range(a, b)}
                    self.assertLessEqual({*range(at, at + len(number))}, hidden, text[-160:])

    def test_a_row_is_a_value_of_its_own(self):
        for field, rows, hidden in ROWS:
            for sign, escape in (("\n", r"\n"), ("\r\n", r"\r\n"), ("\t", r"\t")):
                for between in (sign, escape):
                    text = f'{{"{field}":"{between.join(rows)}"}}'
                    with self.subTest(text):
                        found = [text[a:b] for a, b in places(self.finder, text)]
                        self.assertEqual(len(found), hidden)
                        for value, row in zip(found, rows):
                            self.assertIn(value, row)

    def test_clean_text_stays(self):
        clean = [*formats.STAY, *(TEXTS / "clean.txt").read_text("utf-8").splitlines()]
        changed = [(text, found) for text in clean if (found := places(self.finder, text))]
        self.assertEqual(changed, [])


if __name__ == "__main__":
    unittest.main()
