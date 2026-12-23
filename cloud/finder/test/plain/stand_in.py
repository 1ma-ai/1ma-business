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


KNOWN = finder.KNOWN
RU, EN = (known["name"] for known in KNOWN)
FRESH = [{"text": known["text"], "fresh": True} for known in KNOWN]  # as the gateway adds them


class StandIn:
    """Finds the names it was given where they stand between spaces. It can be slow, raise, find nothing in some texts, or nothing at all after some windows."""

    def __init__(self, names=(), seconds=0, blind=(), dies_after=10**9, raises_at="\0"):
        self.names, self.seconds, self.blind, self.dies_after = [*names, RU, EN], seconds, blind, dies_after
        self.raises_at, self.windows = raises_at, []

    def find(self, window):
        time.sleep(self.seconds)
        self.windows.append(window)
        if self.raises_at in window:
            raise ValueError(window)
        if len(self.windows) > self.dies_after or window in self.blind:
            return []
        names = "|".join(map(re.escape, self.names))
        return [(*m.span(), "PERSON") for m in re.finditer(rf"(?<!\S)(?:{names})(?!\S)", window)]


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
        end = stop


def cut16(text, a, b):
    return finder.units(text)[2 * a : 2 * b].decode("utf-16-le", "surrogatepass")


if __name__ == "__main__":
    sys.exit(finder.main(StandIn(**json.loads(sys.argv[2])), sys.argv[1]))
