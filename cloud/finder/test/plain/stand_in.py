"""A finder with a stand-in for the models, so that everything around them is tested without weights.

Started as a program it serves like the real one: stand_in.py <socket> <JSON with the stand-in's settings>."""

import json
import re
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).parents[2]
sys.path.insert(0, str(ROOT))
import finder  # noqa: E402
from places import join  # noqa: E402

KNOWN = finder.KNOWN
RU, EN = (known["name"] for known in KNOWN)
FRESH = [{"text": known["text"], "fresh": True} for known in KNOWN]  # as the gateway adds them


class StandIn:
    """Finds the names it was given where they stand between spaces, and pieces of addresses anywhere; the words of `joins`
    it gives as tokens, which are joined as those of the models are. It can be slow, raise, find nothing in some texts, or nothing at all after some windows."""

    def __init__(self, names=(), streets=(), joins=(), seconds=0, blind=(), dies_after=10**9, raises_at="\0"):
        self.names, self.seconds, self.blind, self.dies_after = [*names, RU, EN], seconds, blind, dies_after
        self.joins = [re.compile(words) for words in joins]
        self.streets, self.raises_at, self.windows = streets, raises_at, []

    def find(self, window):
        time.sleep(self.seconds)
        self.windows.append(window)
        if self.raises_at in window:
            raise ValueError(window)
        if len(self.windows) > self.dies_after or window in self.blind:
            return []
        names = "|".join(map(re.escape, self.names))
        found = [(*m.span(), "PERSON") for m in re.finditer(rf"(?<!\S)(?:{names})(?!\S)", window)]
        for words, kind in zip(self.joins, ("PERSON", "ADDRESS")):
            found += join(window, [(*m.span(), "I-" + kind) for m in words.finditer(window)])
        tokens = [(*m.span(), "I-ADDRESS") for piece in self.streets for m in re.finditer(re.escape(piece), window)]
        return found + join(window, sorted(tokens))


def fail_at_planted(where):
    """One of the steps that read only a text raises when it is given a text with the word Planted."""
    owner, name = {
        "place": (finder.View, "place"),
        "find": (finder.Repeats, "find"),
        "a step": (finder, "steps"),
        "a place of a step": (finder, "steps"),
        "a later place of a step": (finder, "steps"),
    }.get(where, (finder, where))
    real = getattr(owner, name)

    def fails(*given):
        texts = [getattr(one, "seen", one) for one in given]
        if any("Planted" in text for text in texts if isinstance(text, str)):
            raise ValueError(*texts)
        return () if name == "steps" and where != "steps" else real(*given)

    def late(view):
        if "Planted" in view.seen:
            yield from [(0, 1, "PHONE")] * (finder.PLACES + 1)  # more than are read at once
        yield from fails(view)

    planted = {
        "a step": lambda view: [lambda: fails(view)],
        "a place of a step": lambda view: [lambda: (yield from fails(view))],
        "a later place of a step": lambda view: [lambda: late(view)],
    }
    setattr(owner, name, planted.get(where, fails))


class Running:
    """The finder as its own process: with a socket, a standard error, an end."""

    def __init__(self, command=None, **settings):
        self.directory = tempfile.TemporaryDirectory()
        self.path = f"{self.directory.name}/finder.sock"
        self.command = command or [sys.executable, "-B", __file__, self.path, json.dumps(settings)]

    def __enter__(self):
        self.log = open(f"{self.directory.name}/log", "w+b")
        self.process = subprocess.Popen(self.command, stdout=self.log, stderr=self.log, cwd="/")
        while self.process.poll() is None and "ready" not in self.written():
            time.sleep(0.01)
        return self

    def __exit__(self, *_):
        self.process.kill()
        self.process.wait()
        self.log.close()
        self.directory.cleanup()

    def written(self):
        return Path(self.log.name).read_text("utf-8")

    def connect(self, request):
        s = socket.socket(socket.AF_UNIX)
        s.connect(self.path)
        line = request if isinstance(request, bytes) else json.dumps(request).encode()
        s.sendall(line + b"\n")
        return s

    def ask(self, request):
        return answer(self.connect(request))

    def until_full(self):
        """Waits until the requests let in leave no room for one more item. The question itself is never let in: its
        second item is refused, unless there was no room to read the first."""
        until = time.monotonic() + 30
        while (given := self.ask([{"text": ""}, 1])) != {"status": "not ready"}:
            assert given == {"status": "refused", "why": "item"} and time.monotonic() < until, given
            time.sleep(0.01)

    def most_memory(self):
        """In bytes, since it started."""
        return int(re.search(r"VmHWM:\s+(\d+) kB", Path(f"/proc/{self.process.pid}/status").read_text())[1]) * 1024

    def places(self, *items):
        """The places of each item, after the checks the gateway makes on every answer."""
        items = [{"text": item} if isinstance(item, str) else item for item in items]
        given = self.ask(items)
        assert given["status"] == "ok", given
        assert len(given["items"]) == len(items)
        for item, found in zip(items, given["items"]):
            check(item, found)
        return [[tuple(place) for place in found["places"]] for found in given["items"]]


def answer(s):
    with s, s.makefile("rb") as f:
        line = f.readline()
    return json.loads(line) if line else None


def check(item, found):
    import hashlib

    mark, label = "identifier" if item.get("identifier") else "", item.get("label", "")
    whole = f"{mark}\0{len(finder.units(label)) // 2}\0{label}{item['text']}"
    assert found["sha256"] == hashlib.sha256(whole.encode("utf-16-le", "surrogatepass")).hexdigest()
    end = 0
    for start, stop, kind, *reads in found["places"]:
        assert end <= start < stop <= len(finder.units(item["text"])) // 2, found
        cut = cut16(item["text"], start, stop)
        assert bool(reads) <= ("\\" in cut) and all(len(r) <= len(cut) for r in reads), found
        piece = reads[0] if reads else cut
        assert piece == piece.strip() and not re.search(r"[\t\n\r]", piece), ascii(cut)  # no blank of any kind at its ends
        end = stop


def cut16(text, a, b):
    return finder.units(text)[2 * a : 2 * b].decode("utf-16-le", "surrogatepass")


if __name__ == "__main__":
    settings = json.loads(sys.argv[2])
    if where := settings.pop("fails_in", None):
        fail_at_planted(where)
    sys.exit(finder.main(StandIn(**settings), sys.argv[1]))
