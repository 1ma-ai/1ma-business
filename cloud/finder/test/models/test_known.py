"""Each known text proves one model: only that model finds its name, and no rule does."""

import unittest
from unittest import mock

from real import MODELS
from stand_in import KNOWN, finder

import rules
from models import Models


class Known(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.models = Models(MODELS)

    def test_no_rule_finds_a_known_name(self):
        for known in KNOWN:
            view = finder.View(known["text"])
            self.assertEqual([place for step in rules.steps(view) for place in step()], [])

    def test_one_model_finds_it_and_without_that_model_nothing_works(self):
        finder.Finder(self.models).prove()
        for silent in (self.models.ru, self.models.en):
            with mock.patch.object(silent, "find", lambda text: []):
                self.assertRaises(finder.Broken, finder.Finder(self.models).prove)
                hidden = [bool(self.models.find(known["text"])) for known in KNOWN]
                self.assertEqual(hidden, [silent is self.models.en, silent is self.models.ru])


if __name__ == "__main__":
    unittest.main()
