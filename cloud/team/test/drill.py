"""Run by drill.sh as root: real OS users against the real unit on a disk with quotas.

`drill.py call <method> <call> <query as JSON>` asks as the user who runs it, `drill.py many <files>` changes
so many files and takes it all back.
"""
import errno
import fcntl
import grp
import hashlib
import http.client
import json
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode

ROOT, NAMES = Path("/srv/company"), Path("/var/lib/1ma-names/names.json")
ANNA, BORIS, UNKNOWN, BELOW, NO_GROUP = 20001, 20002, 20003, 19001, 20004
MB = 10**6


def send(method, route, query, body=b""):
    line = http.client.HTTPConnection("localhost", timeout=60)
    line.sock = socket.socket(socket.AF_UNIX)
    line.sock.connect("/run/1ma-team/sock")
    line.request(method, f"{route}?{urlencode(query)}", body)
    return line.getresponse()


def call(method, route, query):
    reply = send(method, route, json.loads(query), sys.stdin.buffer.read())
    head = {"status": reply.status, "version": reply.headers["version"]}
    sys.stdout.buffer.write(json.dumps(head).encode() + b"\n" + reply.read())


def many(count):
    """What an agent can do in an hour, and one command that takes it back. Prints how long each part took."""
    took, start = {}, time.monotonic()

    def done(part):
        nonlocal start
        took[part], start = round(time.monotonic() - start, 1), time.monotonic()

    def answer(*asked):
        reply = send(*asked)
        found = json.loads(reply.read())
        assert reply.status == 200, (asked, found)
        return found

    # Every second one is a document with a copy of its text.
    names = [f"{number}.{'txt' if number % 2 else 'docx'}" for number in range(count)]
    versions = [answer("PUT", "/file", {"path": f"In/{name}"}, b"before")["version"] for name in names]
    done("save")
    since = now()
    for number, (name, version) in enumerate(zip(names, versions)):
        answer("POST", "/move", {"path": f"In/{name}", "to": f"Out/{number % 50}/{name}"})
        if number % 3 == 0:
            answer("PUT", "/file", {"path": f"Out/{number % 50}/{name}", "from": version}, b"after")
    done("change")
    calls, result = [], {"finished": None}
    while not result["finished"]:
        began = time.monotonic()
        result = answer("POST", "/undo", {"since": since})
        calls.append(time.monotonic() - began)
    done("undo")
    assert (result["left"], result["skipped"]) == (0, []), result
    print(json.dumps({"files": count, **took, "calls": len(calls), "longest call": round(max(calls), 1)}))


def now():
    time.sleep(0.01)
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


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


def edit(sql):
    """Changes the database while the service is down. How many rows it changed."""
    service("stop")
    with sqlite3.connect(ROOT / "journal.sqlite") as db:
        count = db.execute(sql).rowcount
    db.close()
    subprocess.run(["chown", "-R", "1ma-team:1ma-people", ROOT / "journal.sqlite"], check=True)
    service("start")
    return count


def answers():
    for _ in range(100):
        if run(ANNA, "/usr/bin/python3", "-I", "-c", CALLER, "call", "GET", "/list", "{}").returncode == 0:
            return
        time.sleep(0.1)
    raise AssertionError("the service does not answer")


def rows(uid=ANNA, path=""):
    return {row["name"]: row for row in ask(uid, "GET", "/list", path=path)["items"] if row.get("canOpen", True)}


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


def way_back():
    """One person's agent moves, overwrites and deletes; a colleague goes on working; the undo takes back only the first."""
    for name in ("price.txt", "old.txt", "plan.docx"):
        ask(ANNA, "PUT", "/file", b"one", path=f"Offers/{name}")
    tree = ROOT / "files"
    before = {name: (tree / "Offers" / name).stat().st_ino for name in ("price.txt", "old.txt", "plan.docx")}
    since = now()
    assert ask(ANNA, "POST", "/move", path="Offers/price.txt", to="2027/Prices/price.txt") == {}
    seen = rows(ANNA, "2027/Prices")["price.txt"]["version"]
    ask(ANNA, "PUT", "/file", b"two", path="2027/Prices/price.txt", **{"from": seen})
    assert "item" in ask(ANNA, "DELETE", "/item", path="Offers/old.txt")
    assert ask(ANNA, "POST", "/move", path="Offers/plan.docx", to="Offers/Plan.docx", **{"from": "1-00000000"})["code"] == "exists"
    assert ask(ANNA, "POST", "/move", path="Offers/plan.docx", to="Offers/Plan.docx") == {}
    ask(BORIS, "PUT", "/file", b"of Boris", path="2027/boris.txt")
    assert run(BORIS, "cat", tree / "2027/Prices/price.txt").stdout == b"two"
    assert [(row["name"], row["who"]) for row in ask(BORIS, "GET", "/trash")["items"]] == [("old.txt", "Anna")]
    versions = ask(BORIS, "GET", "/versions", path="2027/Prices/price.txt")["versions"]
    assert [row["version"][0] for row in versions] == ["2", "1"], versions

    result = ask(ANNA, "POST", "/undo", since=since)
    assert result["finished"] and result["skipped"] == [{"path": "2027", "code": "changed"}], result
    # The second person reads all of it, the very same files as before.
    assert {name: (tree / "Offers" / name).stat().st_ino for name in before} == before
    assert run(BORIS, "cat", *(tree / "Offers" / name for name in before)).stdout == b"one" * 3
    assert run(BORIS, "cat", ROOT / "text/Offers/plan.docx/text.txt").stdout.startswith(b"File ")
    assert not (ROOT / "text/Offers/Plan.docx").exists()
    assert list(rows(BORIS, "2027")) == ["boris.txt"]
    # Undoing somebody else's changes is not possible, bringing one deleted file back is.
    assert ask(BORIS, "POST", "/undo", since=since)["undone"] == 1
    assert "2027" in rows() and rows(ANNA, "2027") == {}
    ask(ANNA, "DELETE", "/item", path="Offers")
    key = ask(BORIS, "GET", "/trash")["items"][0]["item"]
    assert ask(BORIS, "POST", "/untrash", item=key) == {"path": "Offers"}
    assert run(ANNA, "cat", *(tree / "Offers" / name for name in before)).stdout == b"one" * 3
    for name in ("Offers", "2027"):
        ask(ANNA, "DELETE", "/item", path=name)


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
    ask(ANNA, "PUT", "/file", b"in a folder", path="Board/2026/May/offer.txt")
    ask(ANNA, "PUT", "/file", b"no document", path="Board/2026/May/offer.docx")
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
        for place, name in (("files/Board/2026/May", "offer.txt"), ("text/Board/2026/May/offer.docx", "text.txt"))
    ]
    assert [one.stdout.readline() for one in inside] == ["True\n"] * 2
    assert edit("DELETE FROM rights WHERE unit = (SELECT unit FROM item WHERE name = 'Board')") == 1
    assert [one.communicate("\n", timeout=20)[0] for one in inside] == ["closed\n"] * 2
    for tree in ("files", "text"):
        assert run(BORIS, "ls", ROOT / tree / "Board").returncode != 0, tree
        assert run(NO_GROUP, "ls", ROOT / tree).returncode != 0, tree
    assert {"name": "Board", "folder": True, "locked": True, "canOpen": False} in ask(BORIS, "GET", "/list")["items"]
    assert ask(BORIS, "GET", "/file", path="Board/2026/May/offer.txt") == {"code": "missing"}
    assert ask(BORIS, "DELETE", "/item", path="Board") == {"code": "missing"}
    assert run(BORIS, "cat", ROOT / "files/top.txt").stdout == b"at the top"
    assert ask(ANNA, "POST", "/folder", path="Knowledge") == {"code": "name"}
    assert edit("INSERT INTO rights SELECT unit, 'everyone' FROM item WHERE name = 'Board'") == 1


def snapshot():
    roots = [ROOT / tree for tree in ("files", "text")]
    inodes = [tree.stat().st_ino for tree in roots]
    unit = next(row["unit"] for row in ask(0, "GET", "/rights")["items"] if row["name"] == "Board")
    path = "top.txt"
    version = rows()[path]["version"]

    active, waiting = threading.Event(), threading.Event()

    def changes():
        with open(NAMES.with_name("lock")) as request:
            fcntl.flock(request, fcntl.LOCK_SH)
            active.set()
            assert waiting.wait(10)
            assert "version" in ask(ANNA, "PUT", "/file", b"new", path=path, **{"from": version})
            assert ask(ANNA, "POST", "/move", path=path, to="moved.txt") == {}
            assert "item" in ask(ANNA, "DELETE", "/item", path="moved.txt")

    def remove():
        assert active.wait(10)
        people(_2="removing")
        waiting.set()
        with open(NAMES.with_name("lock")) as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            people(_2="removed")

    with tempfile.TemporaryDirectory() as work, ThreadPoolExecutor(2) as pool:
        def restic(*args):
            subprocess.run(["restic", "--no-cache", "-r", work + "/repo", *args], cwd=ROOT, check=True,
                           env={**os.environ, "RESTIC_PASSWORD": "drill"}, stdout=subprocess.DEVNULL)

        restic("init")
        sock = Path("/run/1ma-read.sock")
        saved = sock.rename(sock.with_suffix(".held"))
        with socket.socket(socket.AF_UNIX) as reader:
            reader.bind(str(sock))
            os.chown(sock, saved.stat().st_uid, saved.stat().st_gid)
            sock.chmod(saved.stat().st_mode)
            reader.listen()
            reader.settimeout(10)
            ask(ANNA, "PUT", "/file", b"unrepeatable", path="forgotten.docx")
            line, _ = reader.accept()
            saved.replace(sock)
        assert line.recv(16) == b"docx"
        key = (ROOT / "text/forgotten.docx/text.txt").read_text().split()[1].rstrip(",")
        order = json.dumps({key: ask(0, "GET", "/erase", item=key)["token"]}).encode()
        with open(ROOT / "copying") as lock:
            fcntl.flock(lock, fcntl.LOCK_SH)
            removal = pool.submit(remove)
            changing = pool.submit(changes)
            assert waiting.wait(10)
            assert send("POST", "/copy", {}).status == 200
            removal.result()
            changing.result()
            assert ask(0, "POST", "/erase", order) == {"code": "busy"}
            assert run(ANNA, "cat", ROOT / "dump").returncode != 0
            restic("backup", "dump", "versions")
        assert ask(0, "POST", "/erase", order) == {}
        line.sendall(b'+[{"size":12}]\nunrepeatable')
        line.close()
        restic("restore", "latest", "--target", work + "/back")
        assert not any((ROOT / "incoming").iterdir())
        for file in ROOT.rglob("*"):
            data = bytes(file) + (file.read_bytes() if file.is_file() else b"")
            assert b"forgotten" not in data and b"unrepeatable" not in data
        service("stop")
        rights = NAMES.with_name("rights.json")
        rights.write_text(json.dumps({unit: {"who": []}}))
        shutil.rmtree(ROOT / "versions")
        for suffix in ("-wal", "-shm"):
            (ROOT / ("journal.sqlite" + suffix)).unlink(missing_ok=True)
        for name, target in (("dump", "journal.sqlite"), ("versions", "versions")):
            subprocess.run(["cp", "-a", Path(work, "back", name), ROOT / target], check=True)
        mark = ROOT / "restoring"
        mark.touch()
        service("start")
        assert not mark.exists() and [tree.stat().st_ino for tree in roots] == inodes
        assert ask(0, "GET", "/erase", item=key) == {"code": "missing"}
        assert ask(BORIS, "GET", "/list") == {"code": "who"}
        assert all(run(ANNA, "ls", tree / "Board").returncode != 0 for tree in roots)
        with sqlite3.connect(f"file:{ROOT}/journal.sqlite?mode=ro", uri=True) as db:
            for key, number, size, digest in db.execute("SELECT item, number, size, sha256 FROM version"):
                data = (ROOT / "versions" / key / str(number)).read_bytes()
                assert (len(data), hashlib.sha256(data).hexdigest()) == (size, digest)
        db.close()
        people()
        fresh = rights.with_suffix(".new")
        fresh.write_text("{}")
        fresh.replace(rights)
        assert ask(0, "POST", "/rights", unit=unit) == {}


def chosen():
    file = NAMES.with_name("rights.json")
    assert json.loads(file.read_text()) == {} and file.stat().st_uid == 0
    units = {row["name"]: row["unit"] for row in ask(0, "GET", "/rights")["items"]}
    board = units["Board"]
    for method in ("GET", "POST"):
        assert ask(ANNA, method, "/rights", unit=board) == {"code": "who"}

    def decide(grants):
        with open(NAMES.with_name("lock")) as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            fresh = file.with_suffix(".new")
            fresh.write_text(json.dumps(grants))
            fresh.rename(file)

    def access(allowed):
        for _ in range(50):
            if all((run(BORIS, "ls", ROOT / tree / "Board").returncode == 0) == allowed for tree in ("files", "text")):
                return
            time.sleep(0.1)
        raise AssertionError("folder permissions")

    folder = "Board/2026/May"
    script = """
import ctypes, os, sys
os.chdir(sys.argv[1])
lib = ctypes.CDLL(None)
watch = lib.inotify_init1(os.O_NONBLOCK)
assert lib.inotify_add_watch(watch, b".", 0x180) >= 0
directory = os.open(".", os.O_DIRECTORY)
with open(sys.argv[2], "rb") as old:
    data = old.read()
    print("ready", flush=True)
    input()
    assert "later" not in os.listdir(directory)
    try:
        assert b"later" not in os.read(watch, 65536)
    except BlockingIOError:
        pass
    old.seek(0)
    assert old.read() == data
    try:
        os.stat("later")
    except (PermissionError, FileNotFoundError):
        sys.exit(0)
    sys.exit(1)
"""
    group = grp.getgrnam("1ma-people").gr_gid
    for action in ("close", "reduce", "remove"):
        decide({board: "everyone" if action == "close" else {"who": [1, 2]}})
        access(True)
        watchers = [
            subprocess.Popen(["python3", "-I", "-c", script, ROOT / tree / folder, name], user=BORIS, group=BORIS,
                             extra_groups=[group], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
            for tree, name in (("files", "offer.txt"), ("text", "offer.docx/text.txt"))
        ]
        assert all(w.stdout.readline() == "ready\n" for w in watchers)
        if action == "remove":
            people(_2="removed")
        else:
            decide({board: {"who": [1, 3]}})
        access(False)
        path = folder + "/later/new.docx"
        version = ask(ANNA, "PUT", "/file", b"new", path=path)["version"]
        for w in watchers:
            w.communicate("done\n", timeout=10)
            assert w.returncode == 0
        for tree, name in (("files", path), ("text", path + "/text.txt")):
            assert run(ANNA, "cat", ROOT / tree / name).returncode == 0
            for uid in (BORIS, UNKNOWN):
                assert run(uid, "cat", ROOT / tree / name).returncode != 0
        assert ask(BORIS, "GET", "/file", path=path) == {"code": "who" if action == "remove" else "missing"}
        if action == "reduce":
            assert ask(ANNA, "POST", "/move", path=path, to="shared.txt", **{"from": version}) == {}
            assert run(BORIS, "cat", ROOT / "files/shared.txt").stdout == b"new"
            assert path in {row["path"] for row in ask(ANNA, "GET", "/trash")["items"]}
        assert "item" in ask(ANNA, "DELETE", "/item", path=folder + "/later")
        if action != "remove":
            assert all(not row["path"].startswith(folder) for row in ask(BORIS, "GET", "/trash")["items"])
    people()
    access(True)
    service("restart")
    assert json.loads(file.read_text())[board] == {"who": [1, 2]}
    file.unlink()
    assert ask(ANNA, "GET", "/list") == {"code": "unavailable"}
    decide({board: "everyone"})
    assert ask(0, "POST", "/rights", unit=board) == {}
    decide({board: {"who": []}})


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


def quota(limit):
    subprocess.run(["xfs_quota", "-x", "-c", f"limit -p {limit} 1", "/mnt/drill"], check=True)


def to_the_last(limit):
    """From a little above its mark each kind of change works until it is refused, and a delete still does then."""
    filler = ROOT / "filler"
    filler.mkdir()

    def folder(number):
        return ask(ANNA, "POST", "/folder", path=f"{limit} {number}")

    def move(number):
        [path] = [f"Moved/{name}/x.txt" for name in rows(path="Moved") if rows(path=f"Moved/{name}")]
        return ask(ANNA, "POST", "/move", path=path, to=f"Moved/{limit} {number}/x.txt")

    def restore(_):
        new, old = (row["version"] for row in ask(ANNA, "GET", "/versions", path="twice.txt")["versions"][:2])
        return ask(ANNA, "POST", "/restore", path="twice.txt", version=old, **{"from": new})

    def untrash(_):
        [key] = [row["item"] for row in ask(ANNA, "GET", "/trash")["items"] if row["name"] == "deleted.txt"]
        answer = ask(ANNA, "POST", "/untrash", item=key)
        return answer if "code" in answer else ask(ANNA, "DELETE", "/item", path=answer["path"])

    def undo(_):
        since = now()
        assert "item" in ask(ANNA, "DELETE", "/item", path=f"{limit}.txt")
        return ask(ANNA, "POST", "/undo", since=since)

    for act, share in ((folder, 1), (move, 0.5), (restore, 0.5), (untrash, 0.5), (undo, 0.5)):
        left = os.statvfs(ROOT / "files")
        if limit == "ihard":
            quota(f"ihard={left.f_files - left.f_favail + int(100 * share) + 30}")  # a move announces 24
        else:
            used = (left.f_blocks - left.f_bavail) * left.f_frsize
            quota(f"bhard={(used + int(50 * MB * share) + 5 * MB) // 1024}k")
        if share < 1:
            assert ask(ANNA, "PUT", "/file", b"x", path="no.txt") == {"code": "full"}
        for number in range(30):
            answer = act(number)
            if "code" in answer:
                break
            assert not answer.get("skipped"), (limit, act.__name__, answer)
            if limit == "ihard":
                (filler / f"{act.__name__} {number}").touch()
            else:
                with open(filler / "bytes", "ab") as file:
                    file.write(bytes(MB))
        assert answer.get("code") == "full" and number, (limit, act.__name__, number, answer)
        assert "item" in ask(ANNA, "DELETE", "/item", path=f"Spare/{limit} {act.__name__}")
        print("  ", limit, act.__name__, number, flush=True)
    shutil.rmtree(filler)


def after_thirty_days(block, kept, count):
    """Everything big lies in the trash and the folder is full. The first save that is refused makes the room."""
    assert ask(ANNA, "PUT", "/file", block, path="new.bin") == {"code": "full"}
    before = ask(ANNA, "GET", "/versions", path="twice.txt")["versions"]
    assert edit("UPDATE item SET trashed = '2020-01-01T00:00:00.000+00:00' WHERE name LIKE 'big %'") == count
    began = time.monotonic()
    while (answer := ask(ANNA, "PUT", "/file", block, path="new.bin")) == {"code": "full"}:
        assert time.monotonic() - began < 30, "nothing left the full folder"
        time.sleep(0.2)
    assert "version" in answer, answer
    print(f"a full folder took a save again after {time.monotonic() - began:.1f} s")
    assert len(list((ROOT / "versions").glob("*/*"))) == kept - count + 1
    assert [row["name"] for row in ask(ANNA, "GET", "/trash")["items"] if row["name"].startswith("big ")] == []
    assert ask(ANNA, "GET", "/versions", path="twice.txt")["versions"] == before
    assert "item" in ask(ANNA, "DELETE", "/item", path="new.bin")


def limits():
    # The person's own limit and the folder's hold side by side on one disk.
    own = run(ANNA, "dd", "if=/dev/zero", "of=/mnt/drill/anna/x", "bs=1M", "count=6")
    assert b"quota" in own.stderr.lower(), own.stderr
    left = os.statvfs(ROOT / "files")
    assert left.f_blocks * left.f_frsize == 600 << 20, left
    assert left.f_files == 300, left
    whole = os.statvfs("/mnt/drill")
    assert whole.f_blocks * whole.f_frsize > 1500 * MB

    first = ask(ANNA, "PUT", "/file", b"one", path="twice.txt")["version"]
    ask(ANNA, "PUT", "/file", b"two", path="twice.txt", **{"from": first})
    acts = ("folder", "move", "restore", "untrash", "undo")
    spare = [f"Spare/{limit} {act}" for limit in ("bhard", "ihard") for act in acts]
    for path in ("deleted.txt", "bhard.txt", "ihard.txt", "Moved/0/x.txt", *spare):
        assert "version" in ask(ANNA, "PUT", "/file", b"one", path=path)
    ask(ANNA, "DELETE", "/item", path="deleted.txt")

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
    for number in range(30):
        if ask(ANNA, "PUT", "/file", block[: 2 * MB], path=f"small {number}.bin") == {"code": "full"}:
            break
    to_the_last("bhard")
    kept = len(list((ROOT / "versions").glob("*/*")))
    # The kernel's own answer past the reserve is one the service knows.
    past = run(
        int(subprocess.check_output(["id", "-u", "1ma-team"])), "/usr/bin/python3", "-I", "-c",
        "import errno,os\ntry:\n with open('/srv/company/past','wb') as f:\n  while True: f.write(bytes(1<<20)); f.flush()\n"
        "except OSError as e: print(errno.errorcode[e.errno])\nfinally: os.unlink('/srv/company/past')",
    )
    assert past.stdout.decode().strip() in ("ENOSPC", "EDQUOT"), past
    for number in range(len(saved)):
        assert "item" in ask(ANNA, "DELETE", "/item", path=f"big {number}.bin")
    assert len(list((ROOT / "versions").glob("*/*"))) == kept, "a delete removed a version"
    after_thirty_days(block, kept, len(saved))

    # The trash keeps its bytes; more room by size leaves the number of files as the limit.
    quota("bhard=1500m ihard=350")
    for number in range(300):
        answer = ask(ANNA, "PUT", "/file", b"x", path=f"many/{number}.txt")
        if "code" in answer:
            break
    assert answer == {"code": "full"} and number > 20, (answer, number)
    assert os.statvfs(ROOT / "files").f_favail >= 100
    to_the_last("ihard")
    assert "item" in ask(ANNA, "DELETE", "/item", path="many")
    assert "many" not in rows()
    quota("ihard=20000")
    assert "version" in ask(ANNA, "PUT", "/file", b"x", path="again.txt")


def one_command():
    done = run(ANNA, "/usr/bin/python3", "-I", "-c", CALLER, "many", os.environ.get("DRILL_FILES", "300"))
    assert done.returncode == 0, done.stderr.decode()
    print(done.stdout.decode(), end="")


if __name__ == "__main__":
    if sys.argv[1:2] == ["call"]:
        call(*sys.argv[2:])
    elif sys.argv[1:2] == ["many"]:
        many(int(sys.argv[2]))
    else:
        # Other users cannot read this checkout.
        CALLER = Path(__file__).read_text()
        people()
        mark = ROOT / "restoring"
        mark.touch()
        subprocess.run(["systemctl", "start", "1ma-team"], check=True)
        for _ in range(100):
            if failed := b"exit-code" in subprocess.check_output(["systemctl", "show", "1ma-team", "-p", "Result"]):
                break
            time.sleep(0.1)
        service("stop")
        assert failed and not NAMES.with_name("rights.json").exists()
        mark.unlink()
        service("start")
        for part in (two_people, way_back, only_employees, rights, snapshot, chosen, killed, limits, one_command):
            part()
            print("ok", part.__name__, flush=True)
        for name in rows():
            assert "item" in ask(ANNA, "DELETE", "/item", path=name)
