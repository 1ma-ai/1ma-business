"""Run by drill.sh as root after drill.py: the company of company.py through the real service and reader.

`documents.py <folder of company.py>`
"""
import hashlib
import json
import re
import shlex
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import drill
from drill import ANNA, BORIS, NO_GROUP, ROOT, ask, rows, run

COMPANY, TEXT = Path(sys.argv[1]), ROOT / "text"
EXPECTED = json.loads((COMPANY / "expected.json").read_text())
UNREADABLE = "!! Text not readable"
# In the reader's place: what it does stands in the document.
PROBE = r'''
import json, os, signal, socket, sys, time
line = socket.socket(fileno=0)
_, files, _, _ = socket.recv_fds(line, 16, 1)
what, _, size = os.pread(files[0], 100, 0).decode().partition(" ")
line.sendall(b"+")
def answer(text):
    line.sendall(json.dumps([{"size": len(text)}]).encode() + b"\n" + text)
def write(folder):
    with open(f"{folder}/x", "w") as file: file.write("x")
def memory():
    fd = os.memfd_create("x")
    assert os.write(fd, b"x")
def others():
    assert [name for name in os.listdir("/proc") if name.isdigit() and int(name) != os.getpid()]
def root():
    # Trying it is enough to be killed.
    child = os.fork()
    if not child:
        try: os.setuid(0); os._exit(0)
        finally: os._exit(1)
    assert os.waitpid(child, 0)[1] == 0
if what == "look":
    tries = {
        "internet": lambda: socket.socket(socket.AF_INET).connect(("1.1.1.1", 80)),
        "service": lambda: socket.socket(socket.AF_UNIX).connect("/run/1ma-team/sock"),
        "reader": lambda: socket.socket(socket.AF_UNIX).connect("/run/1ma-read.sock"),
        "company": lambda: os.listdir("/srv/company"), "homes": lambda: os.listdir("/home"),
        "names": lambda: open("/var/lib/1ma-names/names.json"), "accounts": lambda: open("/etc/passwd"),
        "document again": lambda: os.open(f"/proc/self/fd/{files[0]}", os.O_RDWR),
        "document": lambda: os.write(files[0], b"x"),
        "memory": memory, "others": others, "root": root,
        **{f"write {folder}": (lambda folder=folder: write(folder)) for folder in
           ("/", "/tmp", "/var/tmp", "/run", "/dev", "/dev/shm", "/usr", "/opt/company/service/reader")},
    }
    said = []
    for name, work in tries.items():
        try: work(); said.append(f"{name}: OPEN")
        except (OSError, AssertionError): said.append(f"{name}: no")
    answer("\n".join(said).encode())
elif what == "stay":
    for number in range(1, 32):
        if number not in (signal.SIGKILL, signal.SIGSTOP): signal.signal(number, signal.SIG_IGN)
    while True: time.sleep(1)
else:
    size = int(size)
    answer(b"a" * (size - len(json.dumps([{"size": size}])) - 1))
'''


def save(path, data):
    start = time.time()
    answer = ask(ANNA, "PUT", "/file", data, path=path)
    assert "version" in answer, (path, answer)
    return time.time() - start


def reading():
    units = ["systemctl", "list-units", "--plain", "--no-legend", "--state=active", "1ma-read@*"]
    return bool(subprocess.check_output(units))


def finished(paths, seconds):
    """Waits until no row says that its file is still being read."""
    end = time.time() + seconds
    while True:
        states = {}
        for folder in {str(Path(path).parent) for path in paths}:
            found = rows(BORIS, "" if folder == "." else folder)
            states |= {str(Path(folder, name)): row.get("text") for name, row in found.items() if not row["folder"]}
        if "waiting" not in states.values():
            return {path: states[path] for path in paths}
        assert time.time() < end, [path for path, state in states.items() if state == "waiting"]
        time.sleep(0.5)


def ends(since):
    """How systemd says that readers ended, other than well."""
    log = subprocess.check_output(["journalctl", "--no-pager", "-o", "cat", "-u", "1ma-read@*", "--since", f"@{since}"], text=True)
    return Counter(re.findall(r"Failed with result '([\w-]+)'", log))


def whole_company():
    since, slowest = int(time.time()), "Hard/Time.xlsx"
    save(slowest, (COMPANY / slowest).read_bytes())
    for _ in range(100):
        if reading():
            break
        time.sleep(0.05)
    # Everything else is saved while one reader is busy with that one for a minute.
    longest = max(save(path, (COMPANY / path).read_bytes()) for path in sorted(EXPECTED) if path != slowest)
    assert reading() and rows(BORIS, "Hard")["Time.xlsx"]["text"] == "waiting", "the service waited for the reader"
    assert longest < 5, longest
    states = finished(EXPECTED, 240)
    print(f"{len(EXPECTED)} files in {time.time() - since:.0f} s, the longest save {longest:.2f} s, {dict(ends(since))}")
    assert ends(since)["timeout"] == 1 and ends(since)["oom-kill"] == 1, ends(since)
    wrong = []
    for path, want in EXPECTED.items():
        copy = TEXT / path / "text.txt"
        if not want.get("copy", True):
            assert states[path] is None and not copy.exists(), path
            continue
        seen = run(BORIS, "cat", copy).stdout.decode()
        try:
            compare(path, want, states[path], seen)
        except AssertionError as error:
            wrong.append((path, str(error), seen[:600]))
    assert not wrong, "\n".join(map(str, wrong))


def compare(path, want, state, seen):
    head, *lines = seen.split("\n")
    sha256 = hashlib.sha256((COMPANY / path).read_bytes()).hexdigest()
    first = re.fullmatch(r"File ([0-9a-f]{8})[0-9a-f]{24}, version 1-\1-([0-9a-f]{8}), sha256 \2, saved 20\d\d-\d\d-\d\d", head)
    assert first and first[2] == sha256[:8], head
    if not want["readable"]:
        assert (state, lines) == ("unreadable", [UNREADABLE, ""]), state
        return
    assert state is None and lines[: len(want["head"])] == want["head"], state
    place, found = None, set()
    for line in lines:
        if line.startswith(("== ", "#")):
            place = line
        found |= {(place, line.strip()), (None, line.strip())}
    for one in want["finds"]:
        assert tuple(one) in found, one
    assert sum(line.startswith("!! ") for line in lines) == marks(want), "marks"


def marks(want):
    """How many lines of a copy say that something is missing."""
    if not want["readable"]:
        return 1
    return want["pages"] + sum(line.startswith("!! ") for line in want["head"])


def one_search():
    """As the agents are told to search: the word and what could not be read, in one command."""
    copied = {path: want for path, want in EXPECTED.items() if want.get("copy", True)}
    path = "Договоры/Сырный двор 2.docx"
    _, word = EXPECTED[path]["finds"][0]
    trap = next(path.split("/")[0] for path in EXPECTED if "$(" in path)
    work = Path("/tmp/search")
    work.mkdir()
    work.chmod(0o777)
    for folder, word, hits in ((TEXT, word, 1), (TEXT / trap, "Discount", 1)):
        command = f"cd {work} && grep -r -e '^!! ' -e {shlex.quote(word)} {shlex.quote(str(folder))}"
        found = run(BORIS, "sh", "-c", command).stdout.decode().splitlines()
        said = [line.split("/text.txt:", 1)[1] for line in found]
        inside = [want for path, want in copied.items() if (TEXT / path).is_relative_to(folder)]
        missing = sum(line.startswith("!! ") for line in said)
        assert missing == sum(map(marks, inside)) > 0, (missing, folder)
        assert len(said) - missing == hits, said
        print(f"one search: {hits} with the word, {missing} lines about what was not read")
    assert not list(work.iterdir()), "a name was run"
    assert run(NO_GROUP, "cat", TEXT / path / "text.txt").returncode != 0


def in_the_readers_place():
    """A document that has taken over its reader still gets nothing and nowhere."""
    probe, unit = Path("/opt/company/service/reader/probe.py"), Path("/etc/systemd/system/1ma-read@.service.d/probe.conf")
    probe.write_text(PROBE)
    probe.chmod(0o644)
    unit.parent.mkdir()
    # Shorter than on a server; that the minute holds was seen above.
    unit.write_text(f"[Service]\nExecStart=\nExecStart=/usr/bin/python3 -I -B {probe}\nRuntimeMaxSec=5\n")
    subprocess.run(["systemctl", "daemon-reload"], check=True)
    try:
        since = int(time.time())
        saved = {"look.docx": "look", "exact.docx": "size 20000000", "more.docx": "size 20000001", "stay.docx": "stay"}
        for path, what in saved.items():
            save(path, what.encode())
        states = finished(saved, 60)
        looked = (TEXT / "look.docx/text.txt").read_text().splitlines()[1:]
        assert len(looked) == 20 and all(line.endswith(": no") for line in looked), looked
        assert states == {"look.docx": None, "exact.docx": None, "more.docx": "unreadable", "stay.docx": "unreadable"}, states
        assert (TEXT / "more.docx/text.txt").read_text().splitlines()[1:] == [UNREADABLE]
        assert ends(since)["timeout"] == 1, ends(since)
    finally:
        unit.unlink()
        unit.parent.rmdir()
        probe.unlink()
        subprocess.run(["systemctl", "daemon-reload"], check=True)


def a_program_is_missing():
    """Its files wait and are read once it is there; that is not the document's fault."""
    pandoc, pdfimages = Path("/opt/company/service/reader/pandoc"), Path("/usr/bin/pdfimages")
    # The last two need a second program, and only once they are looked into.
    for program, path in (
        (pandoc, "Offers/Green Hill Dairy 1.pptx"),
        (pandoc, "Сложное/Новый под старым именем.doc"),
        (pdfimages, "Сложное/Письмо с логотипом.pdf"),
    ):
        later = f"later{Path(path).suffix}"
        program.rename(program.with_name("away"))
        try:
            save(later, (COMPANY / path).read_bytes())
            time.sleep(1)
            assert rows()[later]["text"] == "waiting", path
        finally:
            program.with_name("away").rename(program)
        assert finished([later], 20) == {later: None}


if __name__ == "__main__":
    # Other users cannot read this checkout.
    drill.CALLER = Path(drill.__file__).read_text()
    for part in (whole_company, one_search, in_the_readers_place, a_program_is_missing):
        part()
        print("ok", part.__name__, flush=True)
    for name in rows():
        assert "item" in ask(ANNA, "DELETE", "/item", path=name)
    # drill.py closed this folder; nobody can delete it.
    assert [folder.name for folder in TEXT.iterdir()] == ["Board"]
