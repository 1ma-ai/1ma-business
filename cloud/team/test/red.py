"""Temporary: every limit and rule of the reader switched off once, to see its check fail."""
import json
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import documents
import drill
from documents import COMPANY, EXPECTED, TEXT, UNREADABLE, compare, finished, save
from drill import ANNA, BORIS, ask, rows, run

UNIT, READ = Path("/etc/systemd/system/1ma-read@.service"), Path("/opt/company/service/team/read.py")
drill.CALLER = Path(drill.__file__).read_text()
missed = []


def empty():
    subprocess.run("systemctl stop '1ma-read@*'", shell=True)
    for name in rows():
        assert ask(ANNA, "DELETE", "/item", path=name) == {}


def without(*keys):
    lines = good_unit.splitlines(True)
    kept = [line for line in lines if line.split("=")[0] not in keys]
    assert len(lines) - len(kept) >= len(keys), keys
    return "".join(kept)


def reload():
    subprocess.run(["systemctl", "daemon-reload"], check=True)


def said(name, error):
    print("red  " if error else "GREEN", name, "|", str(error)[:300].replace("\n", " "), flush=True)
    if not error:
        missed.append(name)


def failing(work):
    try:
        work()
    except AssertionError as error:
        return error or "assertion"


good_unit, good_read = UNIT.read_text(), READ.read_text()

# The rules: everything read again after each change; the slow ones stay out.
names = ("цветном фоне", "Скан с текстом", "Копейки", "Saved formulas", "Formulas without")
ordinary = {path: want for path, want in EXPECTED.items() if any(name in path for name in names)}
assert len(ordinary) == 5

def again():
    empty()
    for path in ordinary:
        save(path, (COMPANY / path).read_bytes())
    states = finished(ordinary, 90)
    wrong = []
    for path, want in ordinary.items():
        seen = (TEXT / path / "text.txt").read_text()
        error = failing(lambda: compare(path, want, states[path], seen))
        if error:
            wrong.append((path, str(error)[:120]))
    return wrong


for name, old, new in (
    ("dots per inch as whole numbers", "map(float, more[-4:-2])", "map(int, more[-4:-2])"),
    ("a shade counts as a scan", "if min(across, down) >= 1:", "if True:"),
    ("raised text joins", 'text += moved(inline(inside), "^", RAISED)', "text += inline(inside)"),
    ("lowered text joins", 'text += moved(inline(inside), "_", LOWERED)', "text += inline(inside)"),
    ("every formula lacks a value", "elif not value and", "elif"),
    ("an empty result is a missing one", 'elif not value and node.get("t") != "str" and', "elif not value and"),
    ("a scan with its text", "FEW_LETTERS, LARGE_PICTURE = 200, 10", "FEW_LETTERS, LARGE_PICTURE = 1000, 10"),
):
    assert good_read.count(old) == 1, name
    READ.write_text(good_read.replace(old, new))
    said(name, again()[:2])
READ.write_text(good_read)
assert again() == []
print("not red:", missed)
sys.exit(bool(missed))
