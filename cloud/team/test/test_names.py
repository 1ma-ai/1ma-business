"""The name rules and the closed list, for files and for folders."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import names

# What the three agents load by themselves from a folder or from the folders above a file they read:
# OpenCode 2.6.4 (core/src/instruction-discovery.ts, core/src/config/discovery.ts), Codex 0.179.0
# (core/src/agents_md.rs; its fallback names are a setting, which we do not set) and Claude Code
# 2.1.354 (docs: memory, settings, mcp).
LOADED = (
    "AGENTS.md", "AGENTS.override.md", "CLAUDE.md", "CLAUDE.local.md", "opencode.json", "opencode.jsonc",
)
LOADED_DOTTED = (".opencode", ".codex", ".agents", ".claude", ".mcp.json")


class Names(unittest.TestCase):
    def refused(self, code, path, folder=False):
        with self.assertRaises(names.Refused, msg=repr(path)) as caught:
            names.check(path, folder)
        self.assertEqual(caught.exception.code, code, repr(path))

    def test_ordinary_names(self):
        for path in (
            "Договор № 5 (копия).docx", "Прайс, 2026.xlsx", "a/b/c/d.pdf", "Contracts/Übersicht.PDF",
            "report.v2.final.xlsm", "page.html", "logo.svg", "mail.eml", "no ending", "1Cv8.dt",
            "Shell.docx", "python.pdf", "Knowledge base.docx", "Contracts/Knowledge", "x" * 120,
        ):
            self.assertEqual("/".join(names.check(path)), path)
            names.check(path, True)

    def test_rules_hold_for_files_and_folders(self):
        bad = ["", ".", "..", ".hidden", "-rf", "end.", "end ", "x" * 121, "я" * 121, "😀" * 61]
        bad += [f"a{c}b" for c in '<>:"\\|?*\0\n\t\x7f\x85\u2028\u2029\u202e\u200f\u2066']
        for name in bad:
            self.refused("name", name)
            self.refused("name", name, True)
            self.refused("name", name + "/file.txt")
        self.refused("name", "\ud800.txt")
        self.refused("name", None)
        for path in ("/etc", "a//b", "a/", "a/../b", "/".join(["x" * 99] * 4) + "/y"):
            self.refused("name", path)

    def test_one_form(self):
        self.assertEqual(names.check("Cafe\u0301.txt"), ["Caf\u00e9.txt"])
        self.assertEqual(names.folded("ПРАЙС.XLSX"), names.folded("прайс.xlsx"))
        self.assertEqual(names.folded("Cafe\u0301"), names.folded("CAF\u00c9"))

    def test_knowledge_is_kept_for_later(self):
        for path in ("Knowledge", "KNOWLEDGE", "knowledge/a.md"):
            self.refused("name", path, True)

    def test_closed_list(self):
        for ending in names.closed["programs"] + names.closed["code"] + names.closed["archives"]:
            code = "archive" if ending in names.closed["archives"] else "type"
            for name in (f"a.{ending}", f"a.b.{ending.upper()}", f"a.{ending}. .", f"a.{ending} "):
                self.refused(code, name)
        for name in (*LOADED, "agents.md", "Claude.md", "node_modules", "Node_Modules. ", "bunfig.toml"):
            self.refused("type", name)
            self.refused("type", name, True)
            self.refused("type", f"Contracts/{name}/readme.txt")
        self.refused("type", "Tool.app/Contents/file.txt")
        for name in LOADED_DOTTED:
            self.refused("name", name)
            self.refused("name", name, True)

    def test_ordinary_names_near_the_closed_list(self):
        for path in ("Agents 2026.xlsx", "Claude Monet.pdf", "Agents/list.docx", "package.json"):
            names.check(path)
        names.check("acme.com/contract.pdf")
        names.check("notes.sh", True)

    def test_leftovers_are_skipped(self):
        for name in ("~$Contract.docx", "Thumbs.db", "THUMBS.DB", ".DS_Store", "Contracts/.DS_Store"):
            self.refused("skipped", name)

    def test_the_list_is_written_folded(self):
        for patterns in json.loads(Path(names.__file__).with_name("refused.json").read_text()).values():
            self.assertEqual([names.folded(p) for p in patterns], patterns)


if __name__ == "__main__":
    unittest.main()
