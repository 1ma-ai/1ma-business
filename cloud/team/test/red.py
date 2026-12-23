"""Temporary: every limit and rule of the reader switched off once, to see its check fail."""
import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import documents
import drill
from documents import COMPANY, EXPECTED, TEXT, UNREADABLE, compare, finished, save
from drill import ANNA, BORIS, ask, rows, run

UNIT, READ = Path("/etc/systemd/system/1ma-read@.service"), Path("/opt/company/service/team/read.py")
PEAKS = Path("/root/peaks")
drill.CALLER = Path(drill.__file__).read_text()
missed = []


def empty():
    subprocess.run("systemctl stop '1ma-read@*'", shell=True)
    for name in rows():
        assert ask(ANNA, "DELETE", "/item", path=name) == {}


def without(*keys):
    lines = UNIT.read_text().splitlines(True)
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

# The unit: the same check as in documents.py, one group of settings less each time.
cage = ("TemporaryFileSystem", "BindReadOnlyPaths")
for name, keys in (
    ("no network", ("PrivateNetwork", "RestrictAddressFamilies")),
    ("no other files", cage),
    ("no other files, own user", (*cage, "User", "PrivateUsers", "CapabilityBoundingSet")),
    ("no place to write", (*cage, "LimitFSIZE")),
    ("no memory file", ("LimitFSIZE",)),
    ("no other programs", ("ProtectProc", "ProcSubset")),
):
    UNIT.write_text(without(*keys))
    error = failing(documents.in_the_readers_place)
    said(name, error and [line for line in str(error).split("', '") if "OPEN" in line])
    empty()
UNIT.write_text(good_unit)

source = Path(documents.__file__).read_text()
for name, old, new in (("ends after its time", "RuntimeMaxSec=5", "RuntimeMaxSec=infinity"),):
    assert old in source
    changed = {"__name__": "changed", "__file__": documents.__file__}
    exec(source.replace(old, new).replace("finished(saved, 60)", "finished(saved, 12)"), changed)
    said(name, failing(changed["in_the_readers_place"]))
    empty()

probe = Path("/opt/company/service/reader/eat.py")
probe.write_text("import json, socket\nline = socket.socket(fileno=0)\nsocket.recv_fds(line, 16, 1)\nline.sendall(b'+')\n"
                 "x = b'x' * (1500 << 20)\nline.sendall(json.dumps([{'size': 3}]).encode() + b'\\nate')\n")
for limit, want in (("1G", "unreadable"), ("infinity", None)):
    UNIT.write_text(good_unit.replace("team/read.py\n# The", "reader/eat.py\n# The").replace("MemoryMax=1G", f"MemoryMax={limit}"))
    assert "eat.py" in UNIT.read_text()
    reload()
    save("eat.docx", b"x")
    state = finished(["eat.docx"], 30)["eat.docx"]
    print("memory", limit, state, flush=True)
    assert state == want, state
    empty()
probe.unlink()
UNIT.write_text(good_unit)
reload()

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


# How much memory a reader takes, by the kernel's own count.
script = Path("/usr/local/bin/peak")
script.write_text('#!/bin/sh\ncat "/sys/fs/cgroup$(cut -d: -f3 /proc/self/cgroup)/memory.peak" >> /root/peaks\n')
script.chmod(0o755)
UNIT.write_text(good_unit.replace("RuntimeMaxSec=60\n", "RuntimeMaxSec=60\nExecStopPost=+/usr/local/bin/peak\n"))
reload()
assert again() == []
peaks = sorted(int(line) for line in PEAKS.read_text().split())
print(f"peak of {len(peaks)} readers: median {peaks[len(peaks) // 2] / 1e6:.0f} MB, highest {[round(x / 1e6) for x in peaks[-6:]]} MB", flush=True)
UNIT.write_text(good_unit)
reload()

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
print("not red:", missed)
sys.exit(bool(missed))
