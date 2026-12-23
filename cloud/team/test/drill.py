"""Run by drill.sh as root: real OS users against the real unit on a disk with quotas.

`drill.py call <method> <call> <query as JSON>` asks as the user who runs it.
"""
import errno
import grp
import http.client
import json
import os
import socket
import sqlite3
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlencode

ROOT, NAMES = Path("/srv/company"), Path("/var/lib/1ma-names/names.json")
ANNA, BORIS, UNKNOWN, BELOW, NO_GROUP = 20001, 20002, 20003, 19001, 20004
MB = 10**6


def call(method, route, query):
    line = http.client.HTTPConnection("localhost", timeout=60)
    line.sock = socket.socket(socket.AF_UNIX)
    line.sock.connect("/run/1ma-team/sock")
    body = sys.stdin.buffer.read()
    line.request(method, f"{route}?{urlencode(json.loads(query))}", body)
    reply = line.getresponse()
    head = {"status": reply.status, "version": reply.headers["version"]}
    sys.stdout.buffer.write(json.dumps(head).encode() + b"\n" + reply.read())


def run(uid, *argv, body=b"", **more):
    groups = [] if uid == NO_GROUP else [grp.getgrnam("1ma-people").gr_gid]
    return subprocess.run(argv, input=body, capture_output=True, user=uid, group=uid, extra_groups=groups, cwd="/", **more)


def ask(uid, method, route, body=b"", **query):
    done = run(uid, "/usr/bin/python3", "-I", "-c", CALLER, "call", method, route, json.dumps(query), body=body)
    assert done.returncode == 0, done.stderr.decode()
    head, _, data = done.stdout.partition(b"\n")
    head = json.loads(head)
    return (head["version"], data) if head["version"] else json.loads(data)


def people(**states):
    everyone = {
        "1": {"name": "Anna", "state": "active", "since": "a"},
        "2": {"name": "Boris", "state": "active", "since": "b"},
    }
    for number, state in states.items():
        everyone[number.strip("_")]["state"] = state
    fresh = NAMES.with_suffix(".new")
    fresh.write_text(json.dumps(everyone))
    fresh.rename(NAMES)


def service(verb):
    subprocess.run(["systemctl", verb, "1ma-team"], check=True)
    if verb != "stop":
        answers()


def answers():
    for _ in range(100):
        if run(ANNA, "/usr/bin/python3", "-I", "-c", CALLER, "call", "GET", "/list", "{}").returncode == 0:
            return
        time.sleep(0.1)
    raise AssertionError("the service does not answer")


def rows(uid=ANNA, path=""):
    return {row["name"]: row for row in ask(uid, "GET", "/list", path=path)["items"]}


def two_people():
    first = ask(ANNA, "PUT", "/file", b"one", path="Client docs/plan.txt")["version"]
    seen = rows(BORIS, "Client docs")["plan.txt"]
    assert (seen["who"], seen["version"]) == ("Anna", first), seen
    # What the second person's agent does: reads the folder itself, writes only through the service.
    file = ROOT / "files/Client docs/plan.txt"
    assert run(BORIS, "cat", file).stdout == b"one"
    for command in (["tee", file], ["rm", file], ["touch", ROOT / "files/x"], ["ls", ROOT / "versions"], ["cat", ROOT / "journal.sqlite"]):
        assert run(BORIS, *command).returncode != 0, command
    assert ask(BORIS, "GET", "/file", path="Client docs/plan.txt") == (first, b"one")
    second = ask(BORIS, "PUT", "/file", b"two", path="Client docs/plan.txt", **{"from": first})["version"]
    assert rows(ANNA, "Client docs")["plan.txt"]["who"] == "Boris"
    # The first person still has the old version open.
    refused = ask(ANNA, "PUT", "/file", b"three", path="Client docs/plan.txt", **{"from": first})
    assert (refused["code"], refused["who"], refused["version"]) == ("exists", "Boris", second), refused
    assert ask(ANNA, "PUT", "/file", b"three", path="Client docs/plan.txt")["code"] == "exists"
    assert file.read_bytes() == b"two"


def only_employees():
    for uid in (0, UNKNOWN, BELOW):
        for method, route in (("GET", "/list"), ("GET", "/file"), ("PUT", "/file"), ("DELETE", "/item")):
            assert ask(uid, method, route, path="Client docs/plan.txt") == {"code": "who"}, uid
    for state in ("invited", "removing", "removed", "", None):
        people(_1=state)
        assert ask(ANNA, "GET", "/list") == {"code": "who"}, state
    people()
    denied = run(NO_GROUP, "/usr/bin/python3", "-I", "-c", CALLER, "call", "GET", "/list", "{}")
    assert b"PermissionError" in denied.stderr
    assert run(NO_GROUP, "ls", ROOT).returncode != 0


def rights():
    ask(ANNA, "PUT", "/file", b"in a folder", path="Offers/2026/May/offer.txt")
    ask(ANNA, "PUT", "/file", b"no document", path="Offers/2026/May/offer.docx")
    ask(ANNA, "PUT", "/file", b"at the top", path="top.txt")
    # Programs of the second person stand further down in both trees and stay there.
    script = (
        "import os, sys\nos.chdir(sys.argv[1])\nprint(len(open(sys.argv[2]).read()) > 9, flush=True)\ninput()\n"
        "try: print(open(sys.argv[2]).read())\nexcept PermissionError: print('closed')"
    )
    people_group = grp.getgrnam("1ma-people").gr_gid
    inside = [
        subprocess.Popen(
            ["/usr/bin/python3", "-I", "-c", script, ROOT / place, name], stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, text=True, user=BORIS, group=BORIS, extra_groups=[people_group],
        )
        for place, name in (("files/Offers/2026/May", "offer.txt"), ("text/Offers/2026/May/offer.docx", "text.txt"))
    ]
    assert [one.stdout.readline() for one in inside] == ["True\n"] * 2
    service("stop")
    with sqlite3.connect(ROOT / "journal.sqlite") as db:
        gone = db.execute("DELETE FROM rights WHERE unit = (SELECT unit FROM item WHERE name = 'Offers')")
        assert gone.rowcount == 1
    db.close()
    subprocess.run(["chown", "-R", "1ma-team:1ma-people", ROOT / "journal.sqlite"], check=True)
    service("start")
    assert [one.communicate("\n", timeout=20)[0] for one in inside] == ["closed\n"] * 2
    for tree in ("files", "text"):
        assert run(BORIS, "ls", ROOT / tree / "Offers").returncode != 0, tree
        assert run(NO_GROUP, "ls", ROOT / tree).returncode != 0, tree
    assert "Offers" not in rows(BORIS)
    assert ask(BORIS, "GET", "/file", path="Offers/2026/May/offer.txt") == {"code": "missing"}
    assert ask(BORIS, "DELETE", "/item", path="Offers") == {"code": "missing"}
    assert run(BORIS, "cat", ROOT / "files/top.txt").stdout == b"at the top"
    assert ask(ANNA, "POST", "/folder", path="Knowledge") == {"code": "name"}


def killed():
    """The unit comes back by itself, in the same directory, and a cut upload leaves nothing."""
    before, place = rows(), os.stat("/run/1ma-team").st_ino
    line = socket.socket(socket.AF_UNIX)
    pid = os.fork()
    if not pid:
        os.setgroups([grp.getgrnam("1ma-people").gr_gid])
        os.setgid(ANNA)
        os.setuid(ANNA)
        line.connect("/run/1ma-team/sock")
        line.sendall(b"PUT /file?path=half.txt HTTP/1.0\r\ncontent-length: 1000000\r\n\r\n" + b"x" * 500000)
        time.sleep(20)
        os._exit(0)
    for _ in range(100):
        if any((ROOT / "incoming").glob("*/file")):
            break
        time.sleep(0.05)
    else:
        raise AssertionError("the upload did not begin")
    subprocess.run(["systemctl", "kill", "-s", "KILL", "1ma-team"], check=True)
    time.sleep(1.5)
    answers()
    os.kill(pid, 9)
    os.waitpid(pid, 0)
    assert rows() == before
    assert not list((ROOT / "incoming").iterdir())
    assert os.stat("/run/1ma-team").st_ino == place


def limits():
    # The person's own limit and the folder's hold side by side on one disk.
    own = run(ANNA, "dd", "if=/dev/zero", "of=/mnt/drill/anna/x", "bs=1M", "count=6")
    assert b"quota" in own.stderr.lower(), own.stderr
    left = os.statvfs(ROOT / "files")
    assert left.f_blocks * left.f_frsize == 600 << 20, left
    assert left.f_files == 300, left
    whole = os.statvfs("/mnt/drill")
    assert whole.f_blocks * whole.f_frsize > 1500 * MB

    block = os.urandom(90 * MB)
    saved = []
    for number in range(9):
        answer = ask(ANNA, "PUT", "/file", block, path=f"big {number}.bin")
        if "code" in answer:
            break
        saved.append(answer["version"])
    assert answer == {"code": "full"} and len(saved) >= 4, (answer, len(saved))
    assert ask(ANNA, "PUT", "/file", block, path="big 0.bin", **{"from": saved[0]}) == {"code": "full"}
    assert (ROOT / "files/big 0.bin").read_bytes() == block
    kept = len(list((ROOT / "versions").glob("*/*")))
    # The kernel's own answer past the reserve is one the service knows.
    past = run(
        int(subprocess.check_output(["id", "-u", "1ma-team"])), "/usr/bin/python3", "-I", "-c",
        "import errno,os\ntry:\n with open('/srv/company/past','wb') as f:\n  while True: f.write(bytes(1<<20)); f.flush()\n"
        "except OSError as e: print(errno.errorcode[e.errno])\nfinally: os.unlink('/srv/company/past')",
    )
    assert past.stdout.decode().strip() in ("ENOSPC", "EDQUOT"), past
    for number in range(len(saved)):
        assert ask(ANNA, "DELETE", "/item", path=f"big {number}.bin") == {}
    assert len(list((ROOT / "versions").glob("*/*"))) == kept, "a delete removed a version"

    # The trash keeps its bytes; more room by size leaves the number of files as the limit.
    subprocess.run(["xfs_quota", "-x", "-c", "limit -p bhard=1500m 1", "/mnt/drill"], check=True)
    for number in range(300):
        answer = ask(ANNA, "PUT", "/file", b"x", path=f"many/{number}.txt")
        if "code" in answer:
            break
    assert answer == {"code": "full"} and number > 20, (answer, number)
    assert os.statvfs(ROOT / "files").f_favail >= 100
    assert ask(ANNA, "DELETE", "/item", path="many") == {}
    assert "many" not in rows()
    subprocess.run(["xfs_quota", "-x", "-c", "limit -p ihard=20000 1", "/mnt/drill"], check=True)
    assert "version" in ask(ANNA, "PUT", "/file", b"x", path="again.txt")


if __name__ == "__main__":
    if sys.argv[1:2] == ["call"]:
        call(*sys.argv[2:])
    else:
        # Other users cannot read this checkout.
        CALLER = Path(__file__).read_text()
        people()
        service("start")
        for part in (two_people, only_employees, rights, killed, limits):
            part()
            print("ok", part.__name__, flush=True)
        for name in rows():
            assert ask(ANNA, "DELETE", "/item", path=name) == {}
