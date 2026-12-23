"""The numbers that Word puts in front of paragraphs, in the text of a document. Run by drill.sh.

`word_numbers.py <folder with pandoc>`: made-up contracts (contracts.py), files of Word itself with the numbers
that Word shows (word-numbers/), and small documents for one rule each.
"""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
import read
from count import count, shown

W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
OFFICE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
LINKS = "http://schemas.openxmlformats.org/package/2006/relationships"
PATTERNS = ("%1.", "%1.%2.", "%1.%2.%3.")
STYLES = '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"/>'


def level(number, pattern=None, form="decimal", more="", start=1):
    pattern = PATTERNS[number] if pattern is None else pattern
    return f'<w:lvl w:ilvl="{number}"><w:start w:val="{start}"/><w:numFmt w:val="{form}"/>{more}<w:lvlText w:val="{pattern}"/></w:lvl>'


def rules(*lists, more=""):
    """Each list with a use of the same number, from 1."""
    lists = list(enumerate(lists, 1))
    made = "".join(f'<w:abstractNum w:abstractNumId="{name}">{levels}</w:abstractNum>' for name, levels in lists)
    return made + "".join(f'<w:num w:numId="{name}"><w:abstractNumId w:val="{name}"/></w:num>' for name, _ in lists) + more


def p(text, use=None, at=0, more=""):
    about = f'<w:numPr><w:ilvl w:val="{at}"/><w:numId w:val="{use}"/></w:numPr>' if use is not None else ""
    return f"<w:p><w:pPr>{about}{more}</w:pPr><w:r><w:t>{text}</w:t></w:r></w:p>"


def word(body, numbering, styles=STYLES, start="", document=f"<w:document {W}><w:body>%s</w:body></w:document>", large=None):
    """A Word file; `start` stands before the root of the numbering, and the part `large` ends with 3,000 spaces."""
    texts = {
        "_rels/.rels": f'<Relationships xmlns="{LINKS}"><Relationship Id="a" Type="{OFFICE}/officeDocument" Target="word/document.xml"/></Relationships>',
        "word/_rels/document.xml.rels": f'<Relationships xmlns="{LINKS}">'
        + "".join(f'<Relationship Id="{name}" Type="{OFFICE}/{name}" Target="{name}.xml"/>' for name in ("numbering", "styles"))
        + "</Relationships>",
        "word/document.xml": document % body,
        "word/numbering.xml": f"{start}<w:numbering {W}>{numbering}</w:numbering>",
        "word/styles.xml": f"<w:styles {W}>{styles}</w:styles>",
    }
    file = tempfile.TemporaryFile()
    with zipfile.ZipFile(file, "w", zipfile.ZIP_DEFLATED) as book:
        for name, text in texts.items():
            book.writestr(name, text + " " * 3000 if name == large else text)
    return file


def text(file):
    if isinstance(file, Path):
        with file.open("rb") as opened:
            return text(opened)
    return read.pandoc(file.fileno(), "docx")[0][1]


def before(file):
    with patch.object(read, "with_numbers", lambda text, *_: text):
        return text(file)


class Numbers(unittest.TestCase):
    maxDiff = None

    def lines(self, file, *lines):
        self.assertEqual(text(file).split("\n"), list(lines))

    def as_before(self, file, *lines):
        self.lines(file, *lines)
        self.assertEqual(before(file).split("\n"), list(lines))

    def test_contracts(self):
        """Every clause of every contract, with what a person has typed by hand among them."""
        with tempfile.TemporaryDirectory() as folder:
            subprocess.run([sys.executable, HERE / "contracts.py", folder], check=True, stdout=subprocess.DEVNULL)
            contracts = json.loads(Path(folder, "numbers.json").read_text())
            self.assertEqual(sum(len(one["clauses"]) for one in contracts.values()), 224)
            for name, one in contracts.items():
                with self.subTest(name):
                    self.assertEqual(count(text(Path(folder, name)), one["clauses"]), [])

    def test_as_word_shows_them(self):
        for name, wanted in json.loads((HERE / "word-numbers/labels.json").read_text()).items():
            with self.subTest(name):
                found = text(HERE / "word-numbers" / name)
                self.assertEqual([[shown(found, clause), clause] for _, clause in wanted], wanted)

    def test_when_a_level_starts_again(self):
        """The numbers are Word's: numbering-lvlrestart in NumberingRestartTest.java of docx4j (word-numbers/README.md)."""
        for restart, wanted in (
            ('<w:lvlRestart w:val="0"/>', "1. 1.1. 1.1.1. 1.1.2. 1.2. 1.2.3. 2. 2.1.4."),
            ('<w:lvlRestart w:val="1"/>', "1. 1.1. 1.1.1. 1.1.2. 1.2. 1.2.3. 2. 2.1.1."),
            ("", "1. 1.1. 1.1.1. 1.1.2. 1.2. 1.2.1. 2. 2.1.1."),
        ):
            with self.subTest(restart):
                numbering = rules(level(0) + level(1) + level(2, more=restart))
                self.lines(word("".join(p("x", 1, at) for at in (0, 1, 2, 2, 1, 2, 0, 2)), numbering), *(f"{one} x" for one in wanted.split()))

    def test_two_uses_of_a_list_go_on_counting(self):
        numbering = rules(level(0), more='<w:num w:numId="2"><w:abstractNumId w:val="1"/></w:num>')
        self.lines(word(p("x", 1) + p("y", 2) + p("z", 1), numbering), "1. x", "2. y", "3. z")

    def test_a_use_with_a_level_of_its_own(self):
        """Word takes neither the start nor the restart from it (2.1.292 and 2.1.282 of MS-OI29500), only its look."""
        own = '<w:num w:numId="2"><w:abstractNumId w:val="1"/><w:lvlOverride w:ilvl="1">%s</w:lvlOverride></w:num>'
        for why, override, wanted in (
            ("a start", level(1, "%1-%2", start=8), "1. 1-1 2. 2-1 2-2"),
            ("a restart", level(1, "%1-%2", more='<w:lvlRestart w:val="0"/>'), "1. 1-1 2. 2-1 2-2"),
            ("a new start beside it", '<w:startOverride w:val="5"/>' + level(1, "%1-%2", start=8), "1. 1-5 2. 2-5 2-6"),
        ):
            with self.subTest(why):
                body = "".join(p("x", 2, at) for at in (0, 1, 0, 1, 1))
                self.lines(word(body, rules(level(0) + level(1), more=own % override)), *(f"{one} x" for one in wanted.split()))

        style = STYLES + '<w:style w:type="numbering" w:styleId="L"><w:pPr><w:numPr><w:numId w:val="2"/></w:numPr></w:pPr></w:style>'
        named = '<w:abstractNum w:abstractNumId="9"><w:numStyleLink w:val="L"/></w:abstractNum><w:num w:numId="3"><w:abstractNumId w:val="9"/></w:num>'
        numbering = rules(level(0) + level(1), more=own % level(1, "%1-%2") + named)
        self.lines(word(p("x", 3) + p("x", 3, 1), numbering, style), "1. x", "1-1 x")

    def test_versions_of_one_paragraph_count_once(self):
        """The reader gives neither, and the next number is Word's."""
        versions = f'<mc:AlternateContent xmlns:mc="urn:x"><mc:Choice Requires="w14">{p("new", 1)}</mc:Choice><mc:Fallback>{p("old", 1)}</mc:Fallback></mc:AlternateContent>'
        self.lines(word(p("one", 1) + versions + p("three", 1), rules(level(0))), "1. one", "3. three")

    def test_the_forms_of_numbers(self):
        for form, start, *wanted in (
            ("russianLower", 9, "и", "к", "л"),
            ("russianUpper", 23, "Ч", "Ш", "Щ"),
            ("lowerLetter", 26, "z", "aa", "bb"),
            ("upperRoman", 1998, "MCMXCVIII", "MCMXCIX", "MM"),
            ("decimalZero", 9, "09", "10", "11"),
        ):
            with self.subTest(form):
                self.lines(word(p("x", 1) * 3, rules(level(0, "%1)", form, start=start))), *(f"{one}) x" for one in wanted))

    def test_a_number_nobody_knows_stays_as_it_was(self):
        ordinal = level(0, "%1", "ordinal")
        own = level(0).replace("<w:numFmt", "<w:other").replace('<w:start w:val="1"/>', '<w:start w:val="1"/><mc:AlternateContent xmlns:mc="urn:x"/>')
        for why, numbering, at, *wanted in (
            ("a form that is not known", rules(ordinal), 0, "1. x", "2. x"),
            ("a form that Word describes elsewhere", rules(own), 0, "x", "x"),
            ("01 in front of a legal number", rules(level(0, form="decimalZero") + level(1, more="<w:isLgl/>")), 1, "1. x", "2. x"),
            ("half of the number is not known", rules(ordinal + level(1)), 1, "1. x", "2. x"),
            ("a level inside is asked for", rules(level(0, "%2.") + level(1)), 0, "1. x", "2. x"),
            ("no such level", rules(level(0)), 4, "x", "x"),
            ("a tenth level", rules("".join(level(one, "№") for one in range(10))), 9, "1. x", "2. x"),
            ("no such list", rules(), 0, "x", "x"),
            ("a use of a list that is not there", '<w:num w:numId="1"><w:abstractNumId w:val="7"/></w:num>', 0, "x", "x"),
            ("a pattern without an end", rules(level(0, "%1" * 51)), 0, "1. x", "2. x"),
            ("signs, not numbers", rules(level(0, "•", "bullet")), 0, "- x", "- x"),
        ):
            with self.subTest(why):
                self.as_before(word(p("x", 1, at) * 2, numbering), *wanted)

        self.lines(word(p("x", 1) + p("y", 1, 4) + p("z", 1), rules(level(0, "№ %1"))), "№ 1 x", "y", "№ 2 z")
        kept = rules(level(0, "%2.") + level(1, more='<w:lvlRestart w:val="0"/>'))
        self.lines(word(p("x", 1) + p("y", 1, 1) + p("z", 1), kept), "1. x", "   1.1. y", "2. z")

    def test_after_the_last_known_number(self):
        """There is none, and no 1 of a new list."""
        for form, start, *wanted in (
            ("russianLower", 25, "щ. x", "x"),
            ("russianUpper", 25, "Щ. x", "x"),
            ("lowerLetter", 780, "z" * 30 + ". x", "x"),
            ("upperRoman", 3999, "MMMCMXCIX. x", "x"),
            ("lowerLetter", 0, "x", "a. x"),
        ):
            with self.subTest(form):
                self.lines(word(p("x", 1) * 2, rules(level(0, "%1.", form, start=start))), *wanted)

    def test_a_list_beside_an_unknown_level(self):
        """The unknown level keeps the reader's own number, and the level below has Word's."""
        numbering = rules(level(0, "%1", "ordinal") + level(1, "(%2)", "lowerLetter"))
        self.lines(word(p("A", 1) + p("B", 1, 1) + p("C", 1), numbering), "1. A", "   (a) B", "2. C")

    def test_styles(self):
        numbering = rules(level(0) + level(1))
        usual = STYLES.replace("/>", '><w:pPr><w:numPr><w:numId w:val="1"/></w:numPr></w:pPr></w:style>')
        self.lines(word("<w:p><w:r><w:t>x</w:t></w:r></w:p>" * 2, numbering, usual), "1. x", "2. x")
        self.lines(word(p("off", 0) + p("on"), numbering, usual), "off", "1. on")
        circle = "".join(f'<w:style w:type="paragraph" w:styleId="{one}"><w:basedOn w:val="{other}"/></w:style>' for one, other in ("AB", "BA"))
        self.as_before(word(p("x", more='<w:pStyle w:val="A"/>') + p("y", 1), rules(level(0, "№ %1")), STYLES + circle), "x", "1. y")

    def test_tracked_changes(self):
        """A paragraph whose end is deleted is one with the next, as the reader gives it."""
        for change in ("del", "moveFrom"):
            with self.subTest(change):
                gone = p("one ", 1, more=f'<w:rPr><w:{change} w:id="1" w:author="A"/></w:rPr>')
                self.lines(word(p("first", 1) + gone + p("two", 1, 1) + p("last", 1), rules(level(0) + level(1))), "1. first", "1.1. one two", "2. last")

    def test_a_number_does_not_go_with_what_is_moved_away(self):
        """Pandoc carries what is left of a deleted paragraph past a heading into the next text."""
        away = '<w:p><w:pPr><w:rPr><w:moveFrom w:id="1" w:author="A"/></w:rPr></w:pPr><w:moveFrom w:id="2" w:author="A"><w:r><w:t>away</w:t></w:r></w:moveFrom></w:p>'
        styles = STYLES + '<w:style w:type="paragraph" w:styleId="H"><w:name w:val="heading 1"/></w:style>'
        self.lines(word(away + p("Heading", 1, more='<w:pStyle w:val="H"/>') + p("text"), rules(level(0)), styles), "", "# 1. Heading", "text")

    def test_a_hidden_paragraph_counts(self):
        """In Word too: the next number tells that one is hidden. The reader gives its text."""
        hidden = p("b", 1, more="<w:rPr><w:vanish/></w:rPr>").replace("<w:r>", "<w:r><w:rPr><w:vanish/></w:rPr>")
        self.lines(word(p("a", 1) + hidden + p("c", 1), rules(level(0))), "1. a", "2. b", "3. c")

    def test_the_end_of_a_section_has_no_number(self):
        """Nor does an empty paragraph give the sign of its list to the next one."""
        end = '<w:p><w:pPr><w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr><w:sectPr/></w:pPr></w:p>'
        self.lines(word(p("one", 1) + end + p("two", 1), rules(level(0))), "1. one", "2. two")
        empty = '<w:p><w:pPr><w:numPr><w:ilvl w:val="0"/><w:numId w:val="2"/></w:numPr></w:pPr></w:p>'
        for form in ("bullet", "ordinal"):
            self.lines(word(p("one", 1) + empty + p("two", 1), rules(level(0), level(0, "•", form))), "1. one", "2. two")

    def test_a_large_document(self):
        """A reader has a minute."""
        since = time.monotonic()
        found = text(word("".join(p("x " * 50, 1, one % 3) for one in range(12000)), rules(level(0) + level(1) + level(2)))).split("\n")
        self.assertLess(time.monotonic() - since, 30)
        self.assertEqual([line.split()[0] for line in found[-3:]], ["4000.", "4000.1.", "4000.1.1."])

    def test_signs_of_xml(self):
        self.lines(word(p("x", 1), rules(level(0, "&lt;§&amp;%1&gt;"))), "<§&1> x")
        self.lines(word(p("x", 1).replace("<w:p>", "<w:p w:rsidR='\"a>'>"), rules(level(0))), "1. x")

    def test_another_prefix(self):
        """Pandoc reads a document only if its root declares `w`, and then the numbers may use it anywhere."""
        body, other = p("x", 1).replace("w:", "x:"), W.replace(":w=", ":x=")
        root = f"<x:document {other} %s><x:body>%%s</x:body></x:document>"
        self.lines(word(body * 2, rules(level(0, "№ %1")), document=root % W), "№ 1 x", "№ 2 x")
        for read_it in (before, text):
            with self.assertRaises(subprocess.CalledProcessError):
                read_it(word(body, rules(level(0)), document=root % ""))

    def test_broken_rules(self):
        """The document is read as before, whatever is wrong with the parts that hold the rules."""
        body, good = p("x", 1) * 2, rules(level(0, "№ %1"))
        self.lines(word(body, good), "№ 1 x", "№ 2 x")
        entity = '<!DOCTYPE w:numbering [<!ENTITY a "aaaaaaaaaa">]>'
        for why, file in (
            ("a declaration", word(body, good, start=entity)),
            ("a tag without an end", word(body, good + "<w:num>")),
            ("a level without a place", word(body, good.replace(' w:ilvl="0"', ""))),
            ("too deep", word(body, good + "<w:x>" * read.DEPTH + "</w:x>" * read.DEPTH)),
            ("styles with a declaration", word(body, good, styles=f"{STYLES}<!ENTITY>")),
        ):
            with self.subTest(why):
                self.assertEqual(text(file), before(file))
                self.assertNotIn("№", text(file))


    def test_large_parts(self):
        """Each of the four parts that become a tree has the limit, and the text stays."""
        body, numbering = p("x", 1) * 2, rules(level(0, "№ %1"))
        with patch.object(read, "PART", 3000):
            self.lines(word(body, numbering), "№ 1 x", "№ 2 x")
            for name in ("document.xml", "_rels/document.xml.rels", "numbering.xml", "styles.xml"):
                with self.subTest(name):
                    self.lines(word(body, numbering, large=f"word/{name}"), "1. x", "2. x")


if __name__ == "__main__":
    read.PROGRAMS = os.path.abspath(sys.argv.pop(1))
    unittest.main(warnings="ignore")  # a part is written a second time
