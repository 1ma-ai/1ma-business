"""Both readers over the same made-up documents, each in the unit of the service. Run by run.sh as root.

`run.py <folder with the sets> <folder for the results>`

The unit file is the one of the repository, untouched. The readers take turns: before each document the program
that the unit starts is put in its place. The answer goes through write() of copies.py, so a document ends here as
it would for a person: "ready" or "unreadable".

Rules of comparison, fixed before the first run:
- A line that company.py expects is given if a line of the text is the same after same(): signs of headings, lists,
  bold and escapes aside, a tab counts as the edge of a cell, a raised or lowered figure may be written in any way
  that keeps it apart from what it stands on. It has to stand under the same heading or slide.
- Clause numbers: count.py. Parts of a document: how often the text holds the word.
- Whole: every number of the row 0, 1, 2 ... stands there once and in order; a repeated line as often as written.
"""
import glob
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
from io import BytesIO
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
import copies
from count import count

SETS, OUT = Path(sys.argv[1]), Path(sys.argv[2])
PROGRAM, UNIT = Path("/opt/company/service/team/read.py"), "/etc/systemd/system/1ma-read@.service"
READERS = ("present", "other")
GROUPS = "/sys/fs/cgroup/system.slice/system-1ma*read.slice/1ma-read@*"
UP, DOWN = "⁰¹²³⁴⁵⁶⁷⁸⁹", "₀₁₂₃₄₅₆₇₈₉"


def programs():
    text = PROGRAM.read_text()
    main = 'if __name__ == "__main__":\n'
    assert text.count(main) == 1
    made = {"present": text, "other": text.replace(main, f"{main}    sys.path.insert(0, PROGRAMS)\n    __import__('other').take(READ)\n")}
    for name, program in made.items():
        Path(f"{PROGRAM}.{name}").write_text(program)
    return made


def peaks(found, stop):
    """The highest memory and number of tasks of the units that run meanwhile."""
    while not stop.is_set():
        for group in glob.glob(GROUPS):
            now = found.setdefault(os.path.basename(group), {"memory": 0, "tasks": 0})
            for name, key in (("memory.peak", "memory"), ("pids.peak", "tasks"), ("pids.current", "tasks")):
                try:
                    now[key] = max(now[key], int(Path(group, name).read_text()))
                except (OSError, ValueError):
                    pass
        time.sleep(0.002)


def ask(kind, path):
    """One document through one unit: what came back, how long it took, and what the unit used."""
    found, stop = {}, threading.Event()
    watch = threading.Thread(target=peaks, args=(found, stop))
    watch.start()
    end = time.time() + 20
    try:
        with open(path, "rb") as document:
            while True:
                start = time.time()
                with socket.socket(socket.AF_UNIX) as line:
                    line.settimeout(90)
                    try:
                        line.connect(copies.READER)
                        socket.send_fds(line, [kind.encode()], [document.fileno()])
                        begun = line.recv(1) == b"+"
                    except OSError:
                        begun = False
                    if begun:
                        first, data = time.time() - start, bytearray()
                        try:
                            while piece := line.recv(1 << 20):
                                data += piece
                        except OSError:
                            pass  # the unit was ended
                        break
                assert time.time() < end, ("no reader could begin", kind, path)
                found.clear()  # the unit of the document before was still on its way out
                time.sleep(0.02)
        seconds = time.time() - start
    finally:
        stop.set()
        watch.join()
    ended = ""
    if not data:
        time.sleep(0.3)
        log = "".join(subprocess.check_output(["journalctl", "--no-pager", "-o", "cat", "-u", unit], text=True) for unit in found)
        ended = " ".join(dict.fromkeys(re.findall(r"result '[\w-]+'|status=\d+/\w+", log)))
    most = {key: max((one[key] for one in found.values()), default=0) for key in ("memory", "tasks")}
    return bytes(data), {"seconds": round(seconds, 2), "begun": round(first, 2), "mb": round(most["memory"] / 1e6), "tasks": most["tasks"], "ended": ended}


def person(kind, data):
    """What becomes of the answer: the state and the text of the copy."""
    copy = OUT / "copy"
    try:
        with open(copy, "w", encoding="utf-8", newline="") as file:
            state = "ready" if copies.write(BytesIO(data), kind, file, "head") else "unreadable"
    except (ValueError, TypeError, RecursionError):
        state = "unreadable"
    text = copy.read_text().partition("\n")[2] if state == "ready" else ""
    copy.unlink()
    return state, text


def read(reader, path, name):
    shutil.copyfile(f"{PROGRAM}.{reader}", PROGRAM)
    kind = copies.KINDS[copies.ending(name)]
    data, about = ask(kind, path)
    state, text = person(kind, data)
    if state != "ready" and data:
        first = json.loads(data.partition(b"\n")[0])
        if isinstance(first, list) and first and "why" in first[0]:
            about |= {"why": first[0]["why"], "kept": first[0]["text"]}
    target = OUT / "texts" / reader / f"{name}.txt"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text or f"[{state}] {about.get('why', '')} {about['ended']}\n{about.get('kept', '')}")
    return about | {"state": state, "text": text}


def same(line):
    for signs, mark in ((UP, "^"), (DOWN, "_")):
        line = re.sub(f"[{signs}]+", lambda found: mark + "".join(str(signs.index(one)) for one in found[0]), line)
    line = re.sub(r"<sup>(.*?)</sup>|\^\((.*?)\)|\^([^\s^]+)\^", lambda found: "^" + next(one for one in found.groups() if one is not None), line)
    line = re.sub(r"<sub>(.*?)</sub>|_\((.*?)\)", lambda found: "_" + next(one for one in found.groups() if one is not None), line)
    line = re.sub(r"\\([^\w\s])", r"\1", line).replace("**", "")
    line = re.sub(r"^\s*(?:[-*+] |#+ )", "", line)
    cells = [re.sub(r"\s+", " ", cell).strip() for cell in re.split(r"[|\t]", line.strip().strip("|"))]
    return " | ".join(cells)


def finds(want, text):
    """The expected lines that are not there."""
    slide = heading = None
    found = set()
    for line in text.split("\n"):
        if line.startswith("== "):
            slide = line
        elif line.startswith("#"):
            heading = same(line)
        found |= {(place, same(line)) for place in (slide, heading, None)}
    missing = []
    for where, line in want["finds"]:
        where = where if where is None or where.startswith("== ") else same(where)
        if (where, same(line)) not in found:
            missing.append(line)
    if want.get("head"):  # lines that have to stand first, in this order
        first = [same(line) for line in text.split("\n") if line.strip()][: len(want["head"])]
        missing += [line for line, seen in zip(want["head"], first + [None] * len(want["head"])) if same(line) != seen]
    return missing


def judge_company(want, one):
    if not want["readable"]:
        return "as expected" if one["state"] == "unreadable" else "GIVEN AS A TEXT"
    missing = finds(want, one["text"])
    total = len(want["finds"]) + len(want["head"])
    return f"{total - len(missing)} of {total}" + (f", not: {missing}" if missing else "")


def judge_contract(want, one):
    wrong = count(one["text"], want["clauses"])
    one["exact"], one["all"] = len(want["clauses"]) - len(wrong), len(want["clauses"])
    said = f"{one['exact']} of {one['all']}" + (f", e.g. {[(asked, shown) for asked, shown, _ in wrong[:3]]}" if wrong else "")
    # What a document that ended with a warning would have given: counted beside, never in its place.
    one["kept_exact"] = one["exact"]
    if one.get("kept"):
        one["kept_exact"] = one["all"] - len(count(one["kept"], want["clauses"]))
        said += f"; behind its warning {one['kept_exact']} of {one['all']}"
    return said


def judge_part(want, one):
    text, said = one["text"] or one.get("kept", ""), []
    if "words" in want:
        said.append(" ".join(f"{word}={text.count(word)}" for word in want["words"]))
    if "places" in want:
        seen = {}
        for number, part in re.findall(r"== Slide (\d+)[^\n]*==\n(.*?)(?=\n== Slide|\Z)", one["text"], re.S):
            seen |= {word: int(number) for word in want["places"] if word in part}
        said.append(f"slides {'as shown' if seen == want['places'] else seen}")
    if "near" in want:
        said.append(repr(next((line for line in text.split("\n") if want["near"] in line), None)))
    if "whole" in want:
        numbers = [int(number) for number in re.findall(want["whole"]["pattern"], text)]
        good = numbers == list(range(want["whole"]["many"]))
        said.append(f"whole {len(numbers)} of {want['whole']['many']}{'' if good else ' NOT IN ORDER OR NOT ALL'}")
    for line, many in want.get("repeated", {}).items():
        said.append(f"repeated {text.count(line)} of {many}")
    if want.get("no"):
        said.append("as expected" if one["state"] == "unreadable" else "GIVEN AS A TEXT")
    return "; ".join(said) or f"{len(text)} letters"


def starts():
    """What a start costs, with nothing of the programs in memory and with everything."""
    for state, many in (("cold", 3), ("warm", 5)):
        for reader, kind in (("present", "docx"), ("other", "docx"), ("other", "alone")):
            shutil.copyfile(f"{PROGRAM}.{reader}", PROGRAM)
            taken = []
            for _ in range(many):
                if state == "cold":
                    subprocess.run(["sync"], check=True)
                    Path("/proc/sys/vm/drop_caches").write_text("3")
                data, about = ask(kind, SETS / "company/Contracts/Green Hill Dairy 1.docx")
                assert data, (reader, kind, about)
                taken.append((about["seconds"], about["mb"], about["tasks"]))
            print(f"start {state:5} {reader:8} {kind:6} seconds, MB, tasks: {taken}", flush=True)


def documents():
    for path, want in json.loads((SETS / "company/expected.json").read_text()).items():
        if copies.ending(path) in copies.KINDS and want.get("copy", True) and not path.endswith(("Time.xlsx", "Output.xlsx")):
            other = copies.KINDS[copies.ending(path)] in ("pdf", "excel")
            yield "untouched" if other else "company", SETS / "company" / path, path, want, judge_company
    contracts = json.loads((SETS / "contracts/numbers.json").read_text())
    for folder, end in (("contracts", "docx"), ("saved", "docx"), ("old", "doc")):
        for name, want in contracts.items():
            yield folder, SETS / folder / f"{Path(name).stem}.{end}", f"{folder}/{Path(name).stem}.{end}", want, judge_contract
    for name, want in json.loads((SETS / "parts/parts.json").read_text()).items():
        yield name.split("/")[0], SETS / "parts" / name, name, want, judge_part


def main():
    OUT.mkdir(exist_ok=True)
    programs()
    print(subprocess.check_output(["sha256sum", UNIT], text=True).split()[0], "the unit")
    print("processors:", os.cpu_count(), "kernel:", os.uname().release, flush=True)
    starts()
    everything, last = [], None
    for group, path, name, want, judge in documents():
        if group != last:
            print(f"\n## {group}")
            last = group
        both = {}
        for reader in READERS:
            one = both[reader] = read(reader, path, name)
            one["said"] = judge(want, one)
            how = one.get("why") or one["ended"]
            print(f"{name} [{reader}] {one['state']}, {one['seconds']} s, {one['mb']} MB, {one['tasks']} tasks{f' ({how})' if how else ''}: {one['said']}", flush=True)
        if group == "untouched":
            assert both["present"]["text"] == both["other"]["text"] and both["present"]["state"] == both["other"]["state"], name
        everything.append({"group": group, "name": name, "named": want.get("named"), **{reader: {key: value for key, value in one.items() if key != "text"} for reader, one in both.items()}})
    (OUT / "results.json").write_text(json.dumps(everything, ensure_ascii=False, indent=1))
    print("\n## sums")
    for reader in READERS:
        for folder in ("contracts", "saved", "old"):
            for named in (True, False):
                rows = [row[reader] for row in everything if row["group"] == folder and row["named"] is named]
                full = sum(row["exact"] == row["all"] for row in rows)
                print(f"{reader}: {folder}, {'asked for' if named else 'beyond'}: {sum(row['exact'] for row in rows)} of {sum(row['all'] for row in rows)} numbers, {full} of {len(rows)} contracts in full; warnings aside {sum(row['kept_exact'] for row in rows)}")
        most = {key: max((row[reader][key], row["name"]) for row in everything if row["group"] != "untouched" and row[reader]["state"] == "ready") for key in ("seconds", "mb", "tasks")}
        print(f"{reader}: the most of a document that was read: {most}")


if __name__ == "__main__":
    main()
