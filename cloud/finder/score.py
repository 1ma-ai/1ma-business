"""The quality gate: score.py <directory of a set> <directory of the models> <file for the misses>.

A set is ru.txt and en.txt with every value marked in its text, and kinds.json with what else is known of a value
(README.md). A set without the agreed composition is refused before anything is asked. Each text goes to a finder as
its own request, so that repeats never join two texts. The verdict and the counts are printed; what was missed goes
only into the file. The conditions stand in gate.json."""

import collections
import json
import re
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).parent
GATE = json.loads((HERE / "gate.json").read_text("utf-8"))
MARK = re.compile(r"\{\{([A-Z_]+)(\??):(.*?)\}\}", re.S)
RUN = re.compile(r"[^\W_]+")  # letters and digits: a value is judged by these, not by its signs and spaces
ADDRESS_WORDS = set(  # as in the measurement: what stays visible of an address when only these do says nothing
    "ул улица д дом кв квартира пр пр-т проспект бульвар корп корпус пом стр street st road rd lane avenue ave row grove"
    " crescent flat apt unit т г".split()
)
PLACES = ["chat", "json", "log", "sentence", "table"]
LISTS = {  # the types of the marks each list has a row for
    "labels": {"PERSON"},
    "addresses": {"ADDRESS"},
    "numbers": {"PHONE", "EMAIL", "DOB", "DOC", "BANK"},
    "stay": set(),
}


def inside(places, start, end):
    """Whether this is a list of [start, end], all of it between start and end."""
    return isinstance(places, list) and all(
        isinstance(place, list) and [type(at) for at in place] == [int, int] and start <= place[0] < place[1] <= end
        for place in places
    )


def judged(name, row, body):
    """The runs of a value that must be hidden: all but the parts and the words of an address that may stay."""
    for m in RUN.finditer(body, *row["at"]):
        free = name == "addresses" and m.group().lower() in ADDRESS_WORDS
        if not free and not any(a <= m.start() and m.end() <= b for a, b in row.get("may_stay", ())):
            yield m.span()


def load(directory):
    """The texts of a set, each with its marks (what must or may be hidden) and its rows of the four lists."""
    texts = {}
    for lang in ("ru", "en"):
        for block in re.split(r"(?m)^=== ", (directory / f"{lang}.txt").read_text("utf-8"))[1:]:
            head, body = block.split("\n", 1)
            name, kind = (part.strip() for part in head.split("|"))
            if (lang, name) in texts:
                raise SystemExit(f"{lang}.txt: two texts have the id {name}")
            text, at, marks = "", 0, {}
            for m in MARK.finditer(body := body.rstrip("\n")):
                text += body[at : m.start()]
                marks[len(text), len(text) + len(m[3])] = m[1], bool(m[2])
                text, at = text + m[3], m.end()
            text += body[at:]
            texts[lang, name] = {"id": name, "lang": lang, "kind": kind, "text": text, "marks": marks, **{n: [] for n in LISTS}}
    lists = json.loads((directory / "kinds.json").read_text("utf-8"))
    for name, types in LISTS.items():
        for row in lists[name]:
            text, place = texts[row["lang"], row["id"]], (row["start"], row["end"])
            start, end = place
            where = f"{name} in {row['lang']} {row['id']}"
            right = inside([[start, end]], 0, len(text["text"])) and text["text"][start:end] == row["value"]
            if right and types:
                mark, free = text["marks"].get(place, (None, True))
                right = mark in types and not free and (name != "numbers" or mark == row.get("type"))
            elif right:
                right = not any(start < b and a < end for a, b in text["marks"])
            if not right:
                raise SystemExit(f"kinds.json: a row of {where} does not fit its text")
            if any(start < other["end"] and other["start"] < end for other in text[name]):
                raise SystemExit(f"kinds.json: two rows of {where} share a place")
            if "may_stay" in row and not (name in ("addresses", "numbers") and inside(row["may_stay"], start, end)):
                raise SystemExit(f"kinds.json: a row of {where} has no such may_stay")
            text[name].append(row := {**row, "at": place})
            if types and not any(judged(name, row, text["text"])):
                raise SystemExit(f"kinds.json: a row of {where} leaves nothing to judge")
    for text in texts.values():
        for name in ("labels", "addresses"):
            if len(text[name]) != sum(mark in LISTS[name] and not free for mark, free in text["marks"].values()):
                raise SystemExit(f"kinds.json: {text['lang']} {text['id']} has other marks than {name}")
    return list(texts.values())


class Finder:
    """A finder of its own, for as long as the texts are asked."""

    def __init__(self, models):
        self.models = Path(models).resolve()

    def __enter__(self):
        self.directory = tempfile.TemporaryDirectory()
        self.path = f"{self.directory.name}/finder.sock"
        self.process = subprocess.Popen([sys.executable, "-I", "-B", HERE / "finder.py", self.models, self.path])
        while self.process.poll() is None and not Path(self.path).exists():
            time.sleep(0.05)
        return self

    def __exit__(self, *_):
        self.process.kill()
        self.process.wait()
        self.directory.cleanup()

    def find(self, text):
        """The hidden places of a text, in characters."""
        with socket.socket(socket.AF_UNIX) as s:
            s.connect(self.path)
            s.sendall(json.dumps([{"text": text}]).encode() + b"\n")
            answer = json.loads(s.makefile("rb").readline())
        if answer["status"] != "ok":
            raise SystemExit(f"the finder answered: {answer['status']}")
        at, back = 0, {}
        for i, c in enumerate(text):
            back[at] = i
            at += 2 if ord(c) > 0xFFFF else 1
        back[at] = len(text)
        return [(back[a], back[b]) for a, b, *_ in answer["items"][0]["places"]]


def composition(texts):
    """What the texts of one language are made of, to be compared with what was agreed."""
    rows = {name: [row for text in texts for row in text[name]] for name in LISTS}
    sizes = [(text["kind"], len(text["text"])) for text in texts]
    clean, marks_in_clean = collections.Counter(), 0
    for text in texts:
        if text["kind"].startswith("clean-"):
            clean[text["kind"].removeprefix("clean-")] += len(text["text"])
            marks_in_clean += len(text["marks"])
    must = sum(not free for text in texts for _, free in text["marks"].values())
    formats = collections.defaultdict(list)
    for row in rows["numbers"]:
        formats[row["format"]].append(row["place"])
    return {
        "names": dict(collections.Counter(row["kind"] for row in rows["labels"] if "N" in row["counts"])),
        "ordinary": dict(collections.Counter(row["o_form"] for row in rows["labels"] if "O" in row["counts"])),
        "addresses": len(rows["addresses"]),
        "postcodes": sum(bool(row["postcode"]) for row in rows["addresses"]),
        "formats": len(formats),
        "formats_in_every_place_once": sum(sorted(places) == PLACES for places in formats.values()),
        "stay": dict(collections.Counter(row["kind"] for row in rows["stay"])),
        "characters": sum(size for _, size in sizes),
        "clean": dict(clean),
        "texts_from_3000": sum(size >= 3000 for _, size in sizes),
        "texts_from_4000_to_5000": sum(4000 <= size <= 5000 for _, size in sizes),
        "long_tables": sum(kind.startswith("long-table") for kind, _ in sizes),
        "long_tables_from_4000_to_5000": sum(kind.startswith("long-table") and 4000 <= size <= 5000 for kind, size in sizes),
        "marks_in_clean_texts": marks_in_clean,
        "marks_without_a_row": must - sum(len(rows[name]) for name, types in LISTS.items() if types),
    }


def count(texts, places):
    """What was found in the texts of one language, and the list of what was not."""
    n, misses = collections.Counter(), []  # a miss: what, language, id, value
    formats, kinds = collections.Counter(), collections.Counter()
    for text, hidden in zip(texts, places):
        body = text["text"]
        clear = [True] * len(body)
        for a, b in hidden:
            clear[a:b] = [False] * (b - a)

        def missed(what, name, row):
            """Whether a run of the value that must be hidden can still be read, in part or whole."""
            if gone := any(any(clear[a:b]) for a, b in judged(name, row, body)):
                misses.append((what, text["lang"], text["id"], row["value"]))
            return gone

        for row in text["labels"]:
            gone = missed("name", "labels", row)
            if "N" in row["counts"]:
                n["names_hidden"] += not gone
                kinds[row["kind"]] += not gone
            if "O" in row["counts"]:
                n["ordinary_missed"] += gone
        for row in text["addresses"]:
            n["addresses_missed"] += missed("address", "addresses", row)
        for row in text["numbers"]:
            gone = missed(row["format"], "numbers", row)
            n["numbers_missed"] += gone
            formats[row["format"]] += gone
        for row in text["stay"]:
            if not all(clear[slice(*row["at"])]):
                n["stay_changed"] += 1
                misses.append(("changed", text["lang"], text["id"], row["value"]))
        # A range that touches no mark is one wrong hit; beside a value, each run more is one.
        for a, b in hidden:
            touched = [place for place in text["marks"] if a < place[1] and place[0] < b]
            for start, end in [m.span() for m in RUN.finditer(body, a, b)] if touched else [(a, b)]:
                if not any(start < stop and begin < end for begin, stop in touched):
                    n["wrong"] += 1
                    misses.append(("wrong", text["lang"], text["id"], body[start:end]))
    n["one_format_missed"] = max(formats.values(), default=0)
    return {**n, "names_hidden_by_kind": dict(kinds)}, misses


def refusals(n, conditions):
    """Which conditions do not hold; an empty list is a pass."""
    out = []
    for condition, limit in conditions.items():
        if condition.endswith("_at_least") and n.get(what := condition[:-9], 0) < limit:
            out.append(f"{what} {n.get(what, 0)}, at least {limit}")
        if condition.endswith("_at_most") and n.get(what := condition[:-8], 0) > limit:
            out.append(f"{what} {n[what]}, at most {limit}")
    return out


def main(directory, models, file):
    texts, right = load(Path(directory)), True
    by_lang = {lang: [text for text in texts if text["lang"] == lang] for lang in ("ru", "en")}
    for lang, mine in by_lang.items():
        agreed = GATE[lang]["set"]
        for what, given in composition(mine).items():
            if given != agreed[what]:
                right = False
                print(f"REFUSED: the {lang} set has {what} {given}, agreed {agreed[what]}")
    if not right:
        return 1
    with Finder(models) as finder:
        results = {lang: count(mine, [finder.find(text["text"]) for text in mine]) for lang, mine in by_lang.items()}
    refused = {lang: refusals(n, GATE[lang]) for lang, (n, _) in results.items()}
    print("REFUSED" if any(refused.values()) else "PASSED")
    for lang, (n, _) in results.items():
        print(lang, "; ".join(refused[lang]) or "every condition holds")
        print("  ", json.dumps(n, sort_keys=True))
    misses = [miss for _, some in results.values() for miss in some]
    Path(file).write_text("".join("\t".join(map(str, miss)) + "\n" for miss in misses), "utf-8")
    return 1 if any(refused.values()) else 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
