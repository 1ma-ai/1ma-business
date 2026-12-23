"""The models are the pinned ones, and the licence of everything the finder runs with lies in the repository."""

import hashlib
import json
import re
import unittest
from importlib.metadata import distribution
from pathlib import Path

from real import MODELS, ROOT

LICENCES = ROOT / "licenses"
# The tokenizers wheel holds no licence: this one is the file of its repository at the tag v0.22.2.
OUTSIDE = {"tokenizers": {"c71d239df91726fc519c6eb72d318ec65820627232b2f796219e87dcf35d0ab4"}}
SPECS = json.loads((ROOT / "models.json").read_text("utf-8"))


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class Files(unittest.TestCase):
    def test_the_models_are_the_pinned_ones(self):
        for name, spec in SPECS.items():
            files = {file: spec["source"][file] for file in ("config.json", "tokenizer.json")} | spec["built"]
            self.assertEqual({path.name for path in (MODELS / name).iterdir()}, set(files))
            for file, expected in files.items():
                self.assertEqual(digest(MODELS / name / file), expected, f"{name}/{file}")

    def test_every_licence_is_here(self):
        packages = re.findall(r"(?m)^([\w-]+)==([\w.]+)", (ROOT / "requirements.txt").read_text("utf-8"))
        models = [spec["repository"].split("/")[1] for spec in SPECS.values()]
        self.assertEqual({path.name for path in LICENCES.iterdir()}, {*models, *(name for name, _ in packages)})
        for spec in SPECS.values():
            for path in (LICENCES / spec["repository"].split("/")[1]).iterdir():
                self.assertEqual(digest(path), spec["source"][path.name], path)
        for name, version in packages:
            installed = distribution(name)
            self.assertEqual(installed.version, version)
            theirs = {digest(Path(installed.locate_file(file))) for file in installed.files if re.search(r"(?i)licen[cs]e|notice", Path(file).name)}
            ours = {digest(path) for path in (LICENCES / name).iterdir()}
            self.assertTrue(ours)
            self.assertLessEqual(ours, theirs or OUTSIDE[name], name)


if __name__ == "__main__":
    unittest.main()
