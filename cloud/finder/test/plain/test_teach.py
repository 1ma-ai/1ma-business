"""Marked values survive refilling, normalization and splitting."""

import sys
import unittest
from types import SimpleNamespace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[2]))
from teach.teach import LABELS, aligned, fill, samples  # noqa: E402


class Marks(unittest.TestCase):
    def test_bad_marks(self):
        for body in ("{{DOB:}}", "{{bad:x}}", "{{X:bad}}", "{{PERSON:a", "{{ADDRESS:a {{PERSON:b}}}}", "{{DOC?:a}}"):
            with self.assertRaises(ValueError):
                fill(body, {})

    def test_positions_of_linked_mentions(self):
        body = r"🙂 к {{PERSON_DAT:Лие}}, ещё раз к {{PERSON_DAT:Лие}}\n{{ADDRESS:Пруд 5}}"
        replaced = fill(body, {("PERSON_DAT", "Лие"): "Василисе", ("ADDRESS", "Пруд 5"): "Таль 2"})
        self.assertEqual(replaced["text"], r"🙂 к Василисе, ещё раз к Василисе\nТаль 2")
        self.assertEqual([replaced["text"][a:b] for a, b in replaced["marks"]], ["Василисе", "Василисе", "Таль 2"])

    def test_normalized_labels_and_escaped_row_boundary(self):
        item = fill(r"🙂{{ADDRESS:Ёж\n5}} {{STAY:40}}", {})
        def encode(text, add_special_tokens=True):
            if add_special_tokens:
                return SimpleNamespace(ids=[1, 2])
            self.assertEqual(text, "🙂Ёж\n5 40")
            return SimpleNamespace(ids=list(range(len(text))), offsets=[(i, i+1) for i in range(len(text))])
        row, = aligned(item, SimpleNamespace(encode=encode), dict(tokens=512, shared_tokens=128))
        self.assertEqual(row["labels"], [-100, 0, LABELS.index("B-ADDRESS"), LABELS.index("I-ADDRESS"),
                                         -100, LABELS.index("I-ADDRESS"), -100, 0, 0, -100])

    def test_redraw_visible_slot_without_a_label(self):
        towns = [f"Town {i}" for i in range(60)]
        items = samples(["Branch {{STAY_TOWN:a}}"], [], 2, {"STAY_TOWN": towns})
        self.assertEqual(len({x["text"] for x in items}), 2)
        for x in items:
            self.assertIn(x["stay"][0]["value"], towns)
            self.assertEqual(x["marks"], {})

    def test_fills_are_disjoint_from_check(self):
        examples = ["от {{PERSON_GEN:" + value + "}}" for value in ("Нины", "Яны", "Аллы", "Ивы", "Зои")]
        with self.assertRaises(ValueError):
            samples(examples, [fill(examples[1], {})])


if __name__ == "__main__":
    unittest.main()
