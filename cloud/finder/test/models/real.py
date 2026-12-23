"""The finder as it runs on the server: its own process, both models. FINDER_MODELS names their directory; without it
these tests fail, they are not skipped."""

import os
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parent / "plain"))
from stand_in import ROOT, Running  # noqa: E402

MODELS = Path(os.environ["FINDER_MODELS"]).resolve()
TEXTS = HERE.parent / "texts"


class Finder(Running):
    def __init__(self):
        super().__init__()
        self.command = [sys.executable, "-I", "-B", ROOT / "finder.py", MODELS, self.path]


class Real(unittest.TestCase):
    """A finder for the tests of a class. From the first request on it has written nothing: "ready" is its last line.

    Before that line onnxruntime may write what it thinks of the machine."""

    @classmethod
    def setUpClass(cls):
        cls.finder = cls.enterClassContext(Finder())

    @classmethod
    def tearDownClass(cls):
        assert cls.finder.written().partition("finder: ready\n")[1:] == ("finder: ready\n", "")
