"""The scorer on an invented set with the whole agreed composition: a finder that finds all of it passes, and each
damage is refused for its own reason."""

import contextlib
import copy
import io
import itertools
import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import formats
from stand_in import KNOWN, StandIn, finder

import places
import score

NOT_IN_A_FILE = ("plain", "inflected", "initials", "table")  # the other kinds are found only as a repeat
FIRST = {"ru": ("Богдан", "Лукьян", "Демид", "Мирон"), "en": ("Bernard", "Lucian", "Desmond", "Myron")}
SYLLABLES = {"ru": ("Бар", "Суч", "Лен", "Дор", "Миг", "Ков"), "en": ("Bar", "Sut", "Len", "Dor", "Mig", "Ham")}
STREET = {
    "ru": ("{c}, г. Минск, ул. Лесная, д. {n}, кв. 7", "ул. Лесная, д. {n}, кв. 7", "г. Минск", "220030"),
    "en": ("{n} Mill Lane, Leeds {c}", "{n} Mill Lane, Flat 7", "Leeds", "LS1 4AP"),
}
STAY = {
    "ru": {"sum": "1 2{n} 500 руб.", "date": "12.03.20{n}", "quantity": "4 3{n} штук", "city": "Минск"},
    "en": {"sum": "$1,2{n}.00", "date": "03/12/20{n}", "quantity": "4 3{n} boxes", "city": "Leeds"},
}
MARKS = {"PHONE": "PHONE", "EMAIL": "EMAIL", "BIRTH_DATE": "DOB", "CARD": "BANK", "IBAN": "BANK", "ACCOUNT": "BANK"}  # others: DOC
FILL = {"ru": "Склад открыт каждый день, а заказы собирают утром. ", "en": "The warehouse is open daily and packs in the morning. "}


class Set:
    """Writes the files of a set and remembers what its finder has to find. `change` is what differs from the agreed."""

    def __init__(self, change=lambda lang, agreed: None):
        self.lists, self.names, self.texts = {name: [] for name in score.LISTS}, [], {"ru": [], "en": []}
        self.streets = []
        for lang in ("ru", "en"):
            agreed = json.loads(json.dumps(score.GATE[lang]["set"]))
            change(lang, agreed)
            self.fill(lang, agreed)

    def add(self, lang, kind, *parts):
        """One text. Parts are plain strings, or (list, type of the mark, value, more fields of the row)."""
        name, body, at = f"text-{len(self.texts[lang])}", "", 0  # the same ids in both languages
        for part in parts:
            if isinstance(part, str):
                body, at = body + part, at + len(part)
                continue
            which, mark, value, row = part
            body += value if mark is None else "{{%s:%s}}" % (mark, value)
            may = [[at + a, at + b] for a, b in row.get("may_stay", ())]
            place = {"id": name, "lang": lang, "start": at, "end": at + len(value), "value": value}
            place |= {"may_stay": may} if which in ("addresses", "numbers") else {}
            self.lists[which].append({**row, **place})
            at += len(value)
        self.texts[lang].append(f"=== {name} | {kind}\n{body}\n")
        return at

    def fill(self, lang, agreed):
        plain, size = FILL[lang] * 100, 0
        for kind, characters in agreed["clean"].items():
            size += self.add(lang, f"clean-{kind}", plain[:characters])
        kinds = ["long-table"] * agreed["long_tables"] + ["long"] * (agreed["texts_from_3000"] - agreed["long_tables"])
        parts, length = [], 0
        for some in self.values(lang, agreed):
            parts += [*some, "\n\n"]
            length += sum(len(part if isinstance(part, str) else part[2]) for part in some) + 2
            if length > (4000 if kinds else 2000):
                size += self.add(lang, kinds.pop(0) if kinds else "mixed", *parts, "ok")
                parts, length = [], 0
        size += self.add(lang, "mixed", *parts, "ok")
        while size < agreed["characters"]:
            size += self.add(lang, "mixed", plain[: min(2500, agreed["characters"] - size)])

    def values(self, lang, agreed):
        """Every value with the words around it."""
        first = [kind for kind, count in agreed["names"].items() if kind in NOT_IN_A_FILE for _ in range(count)]
        again = [kind for kind, count in agreed["names"].items() if kind not in NOT_IN_A_FILE for _ in range(count)]
        ordinary = [form for form, count in agreed["ordinary"].items() for _ in range(count)]
        both = 100  # names that count in both lists
        first += ["ordinary"] * (len(ordinary) - both)
        surnames = map("".join, itertools.product(SYLLABLES[lang], *[[s.lower() for s in SYLLABLES[lang]]] * 3))
        for i, (kind, second, surname) in enumerate(itertools.zip_longest(first, again, surnames)):
            if kind is None:
                break
            name = f"{FIRST[lang][i % 4]} {surname}"
            self.names.append(name)
            row = {"kind": kind, "counts": ["O"] if kind == "ordinary" else ["N", "O"] if i < both else ["N"]}
            if "O" in row["counts"]:
                row["o_form"] = ordinary.pop()
            some = [("labels", "PERSON", name, row)]
            if second:
                some += [" f_", ("labels", "PERSON", surname, {"kind": second, "counts": ["N"]}), "_1.txt"]
            yield some
        for i in range(agreed["addresses"]):
            whole, short, city, code = STREET[lang]
            coded = i < agreed["postcodes"]
            value = (whole if coded else short).format(n=10 + i, c=code)
            row = {"postcode": code if coded else None}
            if coded:
                row["may_stay"] = [(value.index(city), value.index(city) + len(city))]
            self.streets.append(re.search(r"ул.*\d, |\d+ Mill Lane", value).group().rstrip(", "))
            yield [("addresses", "ADDRESS", value, row)]
        for i, (kind, number, words) in enumerate(getattr(formats, lang.upper())[: agreed["formats"]]):
            for place, body in zip(("sentence", "chat", "table", "json", "log"), formats.places(lang, number, words, 2)):
                at = body.rindex(number)
                row = {"type": MARKS.get(kind, "DOC"), "format": f"{kind}{i}", "place": place}
                yield [body[:at], ("numbers", row["type"], number, row), body[at + len(number) :]]
        for kind, count in agreed["stay"].items():
            for i in range(count):
                yield [("stay", None, STAY[lang][kind].format(n=10 + i), {"kind": kind})]

    def write(self, directory):
        for lang, texts in self.texts.items():
            (directory / f"{lang}.txt").write_text("".join(texts), "utf-8")
        (directory / "kinds.json").write_text(json.dumps(self.lists), "utf-8")


class Model(StandIn):
    """Finds each name without its first and last letter, never in a file name, and the street of an address."""

    def __init__(self, whole):
        super().__init__()
        self.known, self.values = {known["text"] for known in KNOWN}, {}
        self.values |= dict.fromkeys(whole.names, "PERSON") | dict.fromkeys(whole.streets, "ADDRESS")
        self.form = re.compile(r"(?<!\w)(?:%s)(?!\w)" % "|".join(map(re.escape, sorted(self.values, key=len, reverse=True))))

    def find(self, window):
        if window in self.known:
            return super().find(window)
        found = [(m.start(), m.end(), self.values[m.group()]) for m in self.form.finditer(window)]
        return [(a + 1, b - 1, kind) if kind == "PERSON" else (a, b, kind) for a, b, kind in found]


class Asked:
    """The real finder around that model, in this process; `without` are kinds taken out of its answers."""

    whole, without, everything = None, (), False

    def __init__(self, _):
        self.finder = finder.Finder(Model(self.whole))

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def find(self, text):
        out = []
        request = finder.Request([finder.Item({"text": text})], out.append, lambda: None)
        for _ in self.finder._work(request):
            pass
        places = [(a, b) for a, b, kind, *_ in out[0]["items"][0]["places"] if kind not in self.without]
        return [(0, len(text))] if self.everything else places


class Scorer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.whole = Set()

    def verdict(self, whole=None, **damage):
        """The first line, and the reasons for each language."""
        whole, out = whole or self.whole, io.StringIO()
        with tempfile.TemporaryDirectory() as directory, mock.patch.object(score, "Finder", Asked):
            whole.write(Path(directory))
            with mock.patch.multiple(Asked, whole=whole, **damage), contextlib.redirect_stdout(out):
                code = score.main(directory, "", f"{directory}/misses")
            misses = Path(directory, "misses")
            self.misses = misses.read_text("utf-8") if misses.exists() else ""
        lines = out.getvalue().splitlines()
        self.assertEqual((lines[0].split(":")[0], code), ("REFUSED", 1) if code else ("PASSED", 0))
        self.assertFalse([name for name in whole.names if name in out.getvalue()])
        return lines[0], [re.sub(r" \d+,", "", line[3:]) for line in lines[1:] if line[:3] in ("ru ", "en ")]

    def test_a_finder_that_finds_all_passes(self):
        self.assertEqual(self.verdict(), ("PASSED", ["every condition holds"] * 2))

    def test_without_addresses(self):
        self.assertEqual(self.verdict(without=("ADDRESS",)), ("REFUSED", ["addresses_missed at most 5"] * 2))
        told = [line.split("\t") for line in self.misses.splitlines()]
        rows = [["address", row["lang"], row["id"], row["value"]] for row in self.whole.lists["addresses"]]
        self.assertEqual([line for line in told if line[0] == "address"], rows)

    def test_without_cards(self):
        reasons = "numbers_missed at most 4; one_format_missed at most 2"
        self.assertEqual(self.verdict(without=("CARD",)), ("REFUSED", [reasons] * 2))

    def test_how_a_value_is_judged(self):
        body = "Ждём: А. Б. Лось-Дуб, ул. Лесная, д. 7, Минск; сумма 500 руб."
        spots = {word: (body.index(word), body.index(word) + len(word)) for word in ("А. Б. Лось-Дуб", "ул. Лесная, д. 7, Минск", "500 руб.")}
        name, address, stay = spots.values()
        text = {"id": "a", "lang": "ru", "text": body, "marks": {name: ("PERSON", False), address: ("ADDRESS", False)}, "numbers": []}
        text["labels"] = [{"at": name, "value": "", "kind": "plain", "counts": ["N", "O"]}]
        text["addresses"] = [{"at": address, "value": "", "may_stay": [[address[1] - 5, address[1]]]}]
        text["stay"] = [{"at": stay, "value": ""}]

        def judged(*words):
            hidden = [(body.index(word), body.index(word) + len(word)) for word in words]
            n, _ = score.count([text], [hidden])
            return tuple(n.get(what, 0) for what in ("names_hidden", "ordinary_missed", "addresses_missed", "stay_changed", "wrong"))

        whole = "А. Б. Лось-Дуб", "ул. Лесная, д. 7, Минск"
        for hidden, right in [
            (whole, (1, 0, 0, 0, 0)),
            (("А", "Б", "Лось", "Дуб", "Лесная", "7"), (1, 0, 0, 0, 0)),  # signs, address words and the city may stay
            (("Б. Лось-Дуб", whole[1]), (0, 1, 0, 0, 0)),  # an initial can be read
            (("А. Б. Лось-Ду", whole[1]), (0, 1, 0, 0, 0)),  # a letter can be read
            ((whole[0], "ул. Лесная, д"), (1, 0, 1, 0, 0)),  # the house can be read
            (("Ждём: А. Б. Лось-Дуб", whole[1]), (1, 0, 0, 0, 1)),  # a word more in the range of a name
            ((*whole, "; сумма "), (1, 0, 0, 0, 1)),  # a range beside every value is one, whatever it holds
            ((*whole, "сумма 500"), (1, 0, 0, 1, 1)),
        ]:
            with self.subTest(hidden=hidden):
                self.assertEqual(judged(*hidden), right)

    def test_another_composition_is_refused_and_nothing_is_asked(self):
        def hard(lang, agreed):
            agreed["names"].update(dict.fromkeys(("in-filename", "unicode", "code", "lowercase"), 1))

        def other(what, value):
            return lambda lang, agreed: agreed[what].update(value) if isinstance(value, dict) else agreed.update({what: value})

        for what, change in [
            ("names", hard),
            ("ordinary", other("ordinary", {"list": 199})),
            ("addresses", other("addresses", 149)),
            ("postcodes", other("postcodes", 74)),
            ("formats", other("formats", 29)),
            ("stay", other("stay", {"city": 49})),
            ("characters", other("characters", 69_999)),
            ("clean", other("clean", {"news": 1999})),
            ("texts_from_3000", other("texts_from_3000", 4)),
            ("long_tables", other("long_tables", 1)),
        ]:
            with self.subTest(what=what):
                self.refused(Set(change), what)

    def refused(self, whole, what):
        """Before anything is asked, for what the composition says."""
        with mock.patch.object(Asked, "__init__", side_effect=AssertionError):
            self.assertRegex(self.verdict(whole)[0], rf"\AREFUSED: the ru set has {what} .*, agreed ")

    def no_set(self, whole, why):
        """Before anything is asked, for files that contradict themselves."""
        with mock.patch.object(Asked, "__init__", side_effect=AssertionError):
            self.assertRaisesRegex(SystemExit, why, self.verdict, whole)

    def test_long_tables_are_long(self):
        whole = copy.deepcopy(self.whole)
        kinds = [text.split("\n", 1)[0].split(" | ")[1] for text in whole.texts["ru"]]
        short = [i for i, kind in enumerate(kinds) if kind == "mixed"][:2]
        for i, kind in [(i, "long") for i, kind in enumerate(kinds) if kind == "long-table"] + [(i, "long-table") for i in short]:
            whole.texts["ru"][i] = whole.texts["ru"][i].replace(f"| {kinds[i]}\n", f"| {kind}\n", 1)
        self.refused(whole, "long_tables_from_4000_to_5000")

    def test_a_mark_where_none_is_agreed(self):
        for mark in ("GEO?", "SECRET"):  # one that may be hidden, and one that must be
            whole = copy.deepcopy(self.whole)
            whole.texts["ru"][0] = whole.texts["ru"][0].replace("Склад", "{{%s:Склад}}" % mark, 1)
            self.refused(whole, "marks_in_clean_texts")
        for mark in ("PHONE", "EMAIL", "DOB", "DOC", "BANK", "SECRET"):
            whole = copy.deepcopy(self.whole)
            whole.texts["ru"][-1] = whole.texts["ru"][-1].replace("склад", "{{%s:склад}}" % mark, 1).replace("Склад", "{{%s:Склад}}" % mark, 1)
            self.assertIn("{{" + mark, whole.texts["ru"][-1])
            self.refused(whole, "marks_without_a_row")

    def test_a_row_stands_once(self):
        for name in score.LISTS:
            whole = copy.deepcopy(self.whole)
            whole.lists[name][-1] = copy.deepcopy(whole.lists[name][-2])
            # Of names and addresses the other mark is then without a row; the copy is told first.
            self.no_set(whole, f"two rows of {name} in en text-\\d+ share a place")

    def test_two_rows_share_nothing(self):
        for name in ("stay",):  # the marks of the other lists cannot share a character
            for a, b in ((0, 1), (1, 0), (1, 1)):
                whole = copy.deepcopy(self.whole)
                row = whole.lists[name][0]
                part = {"start": row["start"] + a, "end": row["end"] - b, "value": row["value"][a : len(row["value"]) - b]}
                whole.lists[name].insert(1, row | part)
                self.no_set(whole, f"two rows of {name} in ru text-\\d+ share a place")

    def test_a_place_is_two_whole_numbers_inside_the_text(self):
        size = len(score.MARK.sub(r"\3", self.whole.texts["ru"][0].split("\n", 1)[1].rstrip("\n")))
        for place in (
            *({"start": size - 5, "end": size + 9}, {"start": -5, "end": size}, {"start": -9, "end": -5}, {"start": 5, "end": 5}),
            *({"start": 9, "end": 5}, {"start": 5.0, "end": 9}, {"start": False, "end": 5}, {"start": "5", "end": 9}, {"start": 5, "end": None}),
        ):
            for name in score.LISTS:
                whole = copy.deepcopy(self.whole)
                text = whole.texts["ru"][0].split("\n", 1)[1].rstrip("\n")
                try:
                    value = text[place["start"] : place["end"]]
                except TypeError:
                    value = ""
                whole.lists[name][0].update(place, id="text-0", value=value)
                with self.subTest(place=place, name=name):
                    self.no_set(whole, f"a row of {name} in ru text-0 does not fit its text")

    def test_what_may_stay_lies_inside_its_value(self):
        def of(name, change):
            whole = copy.deepcopy(self.whole)
            row = whole.lists[name][0]
            row["may_stay"] = change(row["start"], row["end"])
            return whole

        for change in (
            *(lambda a, b: None, lambda a, b: [a, b - 1], lambda a, b: [[a]], lambda a, b: [[a, a + 1, b]], lambda a, b: "", lambda a, b: {}),
            *(lambda a, b: [[a - 1, a + 1]], lambda a, b: [[b - 1, b + 1]], lambda a, b: [[a + 1, a + 1]], lambda a, b: [[a + 2, a + 1]]),
            *(lambda a, b: [[a, a + 1], [b, b + 1]], lambda a, b: [[a + 0.0, a + 1]], lambda a, b: [[a, None]], lambda a, b: [[False, b]]),
        ):
            for name in ("addresses", "numbers"):
                self.no_set(of(name, change), f"a row of {name} in ru text-\\d+ has no such may_stay")
        for name in ("labels", "stay"):
            for change in (lambda a, b: [], lambda a, b: [[a, a + 1]]):
                self.no_set(of(name, change), f"a row of {name} in ru text-\\d+ has no such may_stay")

    def test_something_of_every_value_is_judged(self):
        for name, first in (("addresses", "220030"), ("numbers", "+7")):
            whole = copy.deepcopy(self.whole)
            row = whole.lists[name][0]
            self.assertTrue(row["value"].startswith(first))
            cut = row["start"] + len(first)
            row["may_stay"] = [[row["start"], cut], [cut, row["end"]]]
            self.no_set(whole, f"a row of {name} in ru text-\\d+ leaves nothing to judge")
        whole = copy.deepcopy(self.whole)
        row = next(row for row in whole.lists["addresses"] if row["value"].startswith("ул. Лесная"))
        row["may_stay"] = [[row["start"] + 4, row["start"] + 17], [row["end"] - 1, row["end"]]]  # `ул` and `кв` are left
        self.assertEqual(row["value"], "ул. Лесная, д. %s, кв. 7" % row["value"][15:-7])
        self.no_set(whole, "a row of addresses in ru text-\\d+ leaves nothing to judge")

    def test_a_number_stands_on_a_mark_of_its_type(self):
        for change in (
            lambda lists: lists["numbers"][0].update(type="DOC"),
            lambda lists: lists["numbers"][0].pop("type"),
            lambda lists: lists["numbers"][0].update({k: lists["labels"][0][k] for k in ("id", "start", "end", "value")}, type="PERSON"),
            lambda lists: lists["numbers"][0].update({k: lists["labels"][0][k] for k in ("id", "start", "end", "value")}),
        ):
            whole = copy.deepcopy(self.whole)
            change(whole.lists)
            self.no_set(whole, "a row of numbers in ru text-\\d+ does not fit its text")

    def test_a_secret_has_no_row_among_the_numbers(self):
        whole = copy.deepcopy(self.whole)
        row = whole.lists["numbers"][0]
        row["type"], at = "SECRET", int(row["id"].split("-")[1])
        whole.texts["ru"][at] = whole.texts["ru"][at].replace("{{PHONE:%s}}" % row["value"], "{{SECRET:%s}}" % row["value"], 1)
        self.no_set(whole, "a row of numbers in ru text-\\d+ does not fit its text")

    def test_what_must_stay_shares_nothing_with_a_mark(self):
        for name in ("labels", "addresses", "numbers"):
            for a, b in ((0, 3), (2, 0), (1, 1)):
                whole = copy.deepcopy(self.whole)
                mark = whole.lists[name][0]
                place = {"id": mark["id"], "start": mark["start"] + a, "end": mark["end"] - b}
                whole.lists["stay"][0].update(place, value=mark["value"][a : len(mark["value"]) - b])
                self.no_set(whole, "a row of stay in ru text-\\d+ does not fit its text")

    def test_an_id_stands_once_in_a_language(self):
        whole = copy.deepcopy(self.whole)
        whole.texts["ru"].insert(0, f"=== text-{len(whole.texts['ru']) - 1} | mixed\n{FILL['ru'] * 30}\n")
        self.no_set(whole, "ru.txt: two texts have the id text-")

    def test_without_repeats_and_widening(self):
        with mock.patch.object(places, "widen", lambda seen, a, b: (a, b)), mock.patch.object(
            places.Repeats, "find", lambda self, view, start, stop: []
        ):
            first, reasons = self.verdict()
        self.assertEqual(first, "REFUSED")
        for reason, names in zip(reasons, (501, 543)):
            self.assertEqual(reason, f"names_hidden at least {names}; ordinary_missed at most 8")

    def test_a_finder_that_hides_everything(self):
        first, reasons = self.verdict(everything=True)
        self.assertEqual(first, "REFUSED")
        for reason, wrong in zip(reasons, (50, 150)):
            self.assertEqual(reason, f"stay_changed at most 5; wrong at most {wrong}")

    def test_a_row_that_fits_no_mark_is_no_set(self):
        with tempfile.TemporaryDirectory() as directory:
            self.whole.write(Path(directory))
            for name in score.LISTS:
                lists = json.loads(Path(directory, "kinds.json").read_text("utf-8"))
                lists[name][0]["start"] += 1
                with tempfile.TemporaryDirectory() as other:
                    self.whole.write(Path(other))
                    Path(other, "kinds.json").write_text(json.dumps(lists), "utf-8")
                    self.assertRaisesRegex(SystemExit, f"a row of {name} in", score.load, Path(other))


if __name__ == "__main__":
    unittest.main()
