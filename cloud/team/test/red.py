"""Temporary: every limit and rule of the reader switched off once, to see its check fail."""
import json
import re
import shutil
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
ordinary = {path: want for path, want in EXPECTED.items() if path not in ("Hard/Time.xlsx", "Hard/Memory.docx", "Hard/Output.xlsx") and want.get("copy", True)}
for path in ordinary:
    save(path, (COMPANY / path).read_bytes())
finished(ordinary, 60)


def again():
    subprocess.run(["systemctl", "stop", "1ma-team"], check=True)
    for one in TEXT.iterdir():
        shutil.rmtree(one)
    drill.service("start")
    states = finished(ordinary, 90)
    wrong = []
    for path, want in ordinary.items():
        seen = (TEXT / path / "text.txt").read_text()
        error = failing(lambda: compare(path, want, states[path], seen))
        if error:
            wrong.append((path, str(error)[:120]))
    return wrong


for name, old, new in (
    ("a scan with a stamp", " or count < FEW_LETTERS and covered[number] >= LARGE_PICTURE", ""),
    ("a page without text", "not count or ", ""),
    ("a sheet says that values are missing", '"cells": "no saved value" in own.values()', '"cells": False'),
    ("a cell without a saved value", 'elif not value and node.get("t") != "str"', 'elif False and node.get("t") != "str"'),
    ("a cell with an error", 'if node.get("t") == "e":', "if False:"),
    ("a hidden sheet", '"hidden": sheet.visible != SheetVisibleEnum.Visible', '"hidden": False'),
    ("a picture in Word and PowerPoint", 'text += "[picture]"', 'text += ""'),
    ("a picture in Excel", '["[picture]"] * pictures', "[]"),
    ("a slide without a title", "if title != f\"Slide {name[6:]}\":", "if True:"),
    ("a new Word file named .doc", 'if start.startswith(b"PK"):', "if False:"),
    ("no Word file named .doc", 'if start != bytes.fromhex("d0cf11e0a1b11ae1"):', "if False:"),
    ("the place of a cell", "skip_empty_area=False", "skip_empty_area=True"),
):
    assert good_read.count(old) == 1, name
    READ.write_text(good_read.replace(old, new))
    said(name, again()[:2])
READ.write_text(good_read)
assert again() == []

READ.write_text(good_read.replace("    if not os.path.exists(program):\n        return\n", ""))
assert READ.read_text() != good_read
empty()
said("a program is missing", failing(documents.a_program_is_missing))
READ.write_text(good_read)
empty()

subprocess.run(["systemctl", "stop", "1ma-team", "1ma-read.socket"], check=True)
team = Path("/etc/systemd/system/1ma-team.service")
good_team = team.read_text()
team.write_text("".join(line for line in good_team.splitlines(True) if not line.startswith("Wants=")))
assert team.read_text() != good_team
reload()
drill.service("start")
path = next(path for path in ordinary if path.endswith(".docx"))
save("socket.docx", (COMPANY / path).read_bytes())
said("the service starts the reader's socket", failing(lambda: finished(["socket.docx"], 5)))
team.write_text(good_team)
print("not red:", missed, flush=True)
reload()

# How much memory a reader takes, by the kernel's own count, read from outside while it lives.
peaks, over = {}, threading.Event()


def watch():
    while not over.is_set():
        for file in Path("/sys/fs/cgroup/system.slice").glob("system-1ma*read.slice/1ma-read@*/memory.peak"):
            try:
                peaks[file.parent.name] = int(file.read_text())
            except OSError:
                pass  # just ended
        time.sleep(0.003)


empty()
for path in ordinary:
    save(path, (COMPANY / path).read_bytes())
threading.Thread(target=watch).start()
try:
    assert again() == []
finally:
    over.set()
found = sorted(peaks.values())
print(f"peak of {len(found)} readers: median {found[len(found) // 2] / 1e6:.0f} MB, highest {[round(x / 1e6) for x in found[-6:]]} MB", flush=True)
sys.exit(bool(missed))
