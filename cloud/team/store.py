"""The company folder on disk: the tree, versions, trash and journal. One process, the only writer.

files/      what people see (as /company, read-only)
text/       the text of documents, <path of the file>/text.txt (as /company-text, read-only)
versions/   <item id>/<number>, a hard link to every version, the present one too
incoming/   changes being made; emptied at every start
"""
import errno
import fcntl
import hashlib
import json
import os
import re
import secrets
import shutil
import sqlite3
import sys
import threading
import unicodedata
from collections import namedtuple
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

import copies
import names
from names import Refused

ROOT = "root"
# Every mount the service sees, one in a line. Other systems, where only the tests run, have no such list.
MOUNTS = "/proc/self/mountinfo" if sys.platform == "linux" else os.devnull
SCHEMA = """
CREATE TABLE IF NOT EXISTS item (
  id TEXT PRIMARY KEY, folder INTEGER NOT NULL, parent TEXT NOT NULL, name TEXT NOT NULL,
  folded TEXT NOT NULL, unit TEXT NOT NULL, version INTEGER, trashed TEXT, trashed_op TEXT);
CREATE UNIQUE INDEX IF NOT EXISTS one_name ON item (parent, folded) WHERE trashed IS NULL;
CREATE TABLE IF NOT EXISTS version (
  item TEXT NOT NULL, number INTEGER NOT NULL, sha256 TEXT NOT NULL, size INTEGER NOT NULL,
  time TEXT NOT NULL, actor TEXT NOT NULL, PRIMARY KEY (item, number));
CREATE TABLE IF NOT EXISTS rights (unit TEXT PRIMARY KEY, who TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS journal (
  number INTEGER PRIMARY KEY AUTOINCREMENT, time TEXT NOT NULL, op TEXT NOT NULL,
  action TEXT NOT NULL, actor TEXT NOT NULL, behalf TEXT NOT NULL, chat TEXT, item TEXT NOT NULL,
  unit TEXT NOT NULL, old_path TEXT, new_path TEXT, old_version INTEGER, new_version INTEGER);
CREATE INDEX IF NOT EXISTS journal_op ON journal (op);
CREATE TABLE IF NOT EXISTS text (
  item TEXT PRIMARY KEY, version INTEGER NOT NULL, unit TEXT NOT NULL, state TEXT NOT NULL,
  tries INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS text_waiting ON text (state) WHERE state = 'waiting';
CREATE TABLE IF NOT EXISTS pending (one INTEGER PRIMARY KEY CHECK (one = 1), plan TEXT NOT NULL);
INSERT OR IGNORE INTO rights VALUES ('root', 'everyone');
"""
ITEM = "INSERT INTO item (id, folder, parent, name, folded, unit, version) VALUES (?, ?, ?, ?, ?, ?, ?)"
JOURNAL = (
    "INSERT INTO journal (time, op, action, actor, behalf, chat, item, unit, old_path, new_path,"
    " old_version, new_version) "
)
# Every live file that needs a copy, with its path.
COPIED = """
WITH RECURSIVE live (id, folder, name, unit, version, path) AS (
  SELECT id, folder, name, unit, version, name FROM item WHERE parent = 'root' AND trashed IS NULL
  UNION ALL
  SELECT item.id, item.folder, item.name, item.unit, item.version, live.path || '/' || item.name
  FROM live JOIN item ON item.parent = live.id AND item.trashed IS NULL)
SELECT live.*, version.sha256, version.time, text.state, text.version AS copied FROM live
JOIN version ON version.item = live.id AND version.number = live.version
LEFT JOIN text ON text.item = live.id WHERE NOT live.folder
"""
# A folder's rows go with it.
FORGET = """
WITH RECURSIVE gone (id) AS (
  VALUES (?) UNION ALL SELECT item.id FROM gone JOIN item ON item.parent = gone.id AND item.trashed IS NULL)
DELETE FROM text WHERE item IN gone
"""
PAGE = 1000
# Replaced, not updated: the newest row is read first.
QUEUE = "REPLACE INTO text (item, version, unit, state) VALUES (?, ?, ?, ?)"
# How often one version may end its reader.
TRIES = 2
# What a list says about a copy.
SHOWN = {"waiting": "waiting", "unreadable": "unreadable", "ended": "unreadable"}
FULL = (errno.ENOSPC, errno.EDQUOT)

# `since` is the caller's activation when the request came in, `op` is one for a whole action,
# `chat` is only a note.
Caller = namedtuple("Caller", "number since op chat")


class People:
    """The controller's names file: {"12": {"name": "Anna", "state": "active", "since": "…"}}.

    `since` changes whenever a person becomes active again.
    """

    def __init__(self, folder):
        self.file = Path(folder, "names.json")
        self.lock = Path(folder, "lock")

    def read(self):
        return json.loads(self.file.read_text())

    def since(self, number):
        person = self.read().get(str(number), {})
        return person.get("since") if person.get("state") == "active" else None

    def same(self, number, since):
        """Still active, and not removed and taken back in the meantime."""
        if self.since(number) != since or since is None:
            raise Refused("who")

    @contextmanager
    def held(self, caller):
        """Remove takes this lock alone, so it returns before or after what is done in here."""
        with open(self.lock) as lock:
            fcntl.flock(lock, fcntl.LOCK_SH)
            self.same(caller.number, caller.since)
            yield


class Change:
    """What the database will say once the change is on disk."""

    def __init__(self, caller):
        self.caller = caller
        self.actor = f"person:{caller.number}"
        self.time = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
        self.rows = []
        # A saved file's rights unit, and what its copy says until it is read.
        self.marker = None

    def add(self, sql, *values):
        self.rows.append([sql, values])

    def journal(self, action, item, unit, old=(None, None), new=(None, None)):
        self.add(
            JOURNAL + "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            self.time, self.caller.op, action, self.actor, self.actor, self.caller.chat, item, unit,
            old[0], new[0], old[1], new[1],
        )


def path_of(parts):
    return "/".join(parts)


def label(item):
    """Names one version of one file: a new file under an old name gets another label."""
    return f"{item['version']}-{item['id'][:8]}"


def sync(folder):
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def is_its_own(tree):
    """Whether it is made of directories and plain files alone, without a link or a mount: no path in it leads out."""
    real = f"{tree.parent.resolve()}/{tree.name}/"
    with open(MOUNTS, encoding="utf-8", errors="surrogateescape") as mounts:
        for line in mounts:
            # A space and the like stand there as three digits.
            place = re.sub(r"\\(\d{3})", lambda sign: chr(int(sign[1], 8)), line.split(" ")[4])
            if f"{place}/".startswith(real):
                return False
    if tree.is_symlink():
        return False
    folders = [tree]
    try:
        while folders:
            with os.scandir(folders.pop()) as found:
                for one in found:
                    if one.is_dir(follow_symlinks=False):
                        folders.append(one.path)
                    elif not one.is_file(follow_symlinks=False):
                        return False
    except OSError:  # its text would name a file in the log
        return False
    return True


def is_full(error):
    if isinstance(error, sqlite3.Error):
        return getattr(error, "sqlite_errorcode", 0) & 0xFF == sqlite3.SQLITE_FULL
    return getattr(error, "errno", 0) in FULL


class Store:
    def __init__(self, root, people, limit=100 * 1024 * 1024, spare_bytes=10**9, spare_files=1000):
        root = Path(root)
        self.files, self.versions, self.incoming = root / "files", root / "versions", root / "incoming"
        self.text = root / "text"
        self.people, self.limit = people, limit
        self.spare_bytes, self.spare_files = spare_bytes, spare_files
        # The one writer: held from the check of place, rights and version to the last row, and by
        # every reader. Nothing in it waits for a caller or a network.
        self.turn = threading.RLock()
        self.coming = [0, 0]
        # Set when a file may wait for its copy.
        self.news = threading.Event()
        trees = ((self.files, 0o750), (self.text, 0o750), (self.versions, 0o700), (self.incoming, 0o700))
        # Before anything is changed: what is read, cleaned, written or closed below lies in its own tree.
        for folder, _ in trees:
            if os.path.lexists(folder) and not is_its_own(folder):
                raise NotADirectoryError(f"{folder.name} is not a tree of its own: a link, a mount or an unreadable place")
        for folder, mode in trees:
            folder.mkdir(exist_ok=True)
            folder.chmod(mode)
        self.db = sqlite3.connect(root / "journal.sqlite", isolation_level=None, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode = WAL")
        self.db.execute("PRAGMA synchronous = FULL")
        self.db.executescript(SCHEMA)
        self.settle()
        for left in self.incoming.iterdir():
            shutil.rmtree(left)
        # A document that was being read when the service ended, twice, is not tried a third time.
        self.db.execute("UPDATE text SET state = 'ended' WHERE state = 'waiting' AND tries >= ?", (TRIES,))
        for row in self.db.execute("SELECT * FROM item WHERE parent = 'root' AND folder AND trashed IS NULL"):
            tops = [top for top in (self.files / row["name"], self.text / row["name"]) if top.exists()]
            is_open = self.is_open(row["unit"])
            for top in tops:
                top.chmod(0o750 if is_open else 0o700)
            if not is_open:  # every directory: a program may already stand in one further down
                for top in tops:
                    for folder, _, _ in os.walk(top):
                        os.chmod(folder, 0o700)
        self.compare()

    @contextmanager
    def held(self, caller):
        """Whatever is selected or changed in here is for a person who is still here."""
        with self.turn, self.people.held(caller):
            yield

    # Reading

    def is_open(self, unit):
        """The root is never closed; a folder without a row is."""
        return unit == ROOT or bool(self.db.execute("SELECT 1 FROM rights WHERE unit = ?", (unit,)).fetchone())

    def walk(self, parts):
        """The items along a path, as far as they exist."""
        found, parent = [], ROOT
        for part in parts:
            item = self.db.execute(
                "SELECT * FROM item WHERE parent = ? AND folded = ? AND trashed IS NULL",
                (parent, names.folded(part)),
            ).fetchone()
            if not item:
                break
            if not self.is_open(item["unit"]):
                raise Refused("missing")
            found.append(item)
            parent = item["id"]
        return found

    def find(self, path):
        parts = unicodedata.normalize("NFC", path).split("/")
        found = self.walk(parts)
        if [item["name"] for item in found] != parts:
            raise Refused("missing")
        return found[-1]

    def saved(self, item, people):
        version = self.db.execute(
            "SELECT * FROM version WHERE item = ? AND number = ?", (item["id"], item["version"])
        ).fetchone()
        who = people.get(version["actor"].removeprefix("person:"), {}).get("name")
        return {"version": label(item), "size": version["size"], "time": version["time"], "who": who}

    def list(self, path="", after=None):
        """Up to a page of rows, folders first, and where the next page starts."""
        people = self.people.read()
        kind, _, last = (after or "0/").partition("/")
        with self.turn:
            parent = self.find(path) if path else {"id": ROOT, "folder": 1}
            if not parent["folder"]:
                raise Refused("missing")
            items = self.db.execute(
                "SELECT item.*, state FROM item LEFT JOIN text ON item = id"
                " WHERE parent = ? AND trashed IS NULL AND (1 - folder, folded) > (?, ?)"
                " ORDER BY 1 - folder, folded LIMIT ?",
                (parent["id"], int(kind == "1"), last, PAGE),
            ).fetchall()
            rows = [
                {"name": item["name"], "folder": bool(item["folder"])}
                | ({} if item["folder"] else self.saved(item, people) | {"text": SHOWN.get(item["state"])})
                for item in items
                if self.is_open(item["unit"])
            ]
        more = f"{1 - items[-1]['folder']}/{items[-1]['folded']}" if len(items) == PAGE else None
        return {"items": rows, "next": more}

    def read(self, path):
        """The present version: an open file and its label, from one moment."""
        with self.turn:
            item = self.find(path)
            if item["folder"]:
                raise Refused("missing")
            return open(self.versions / item["id"] / str(item["version"]), "rb"), label(item)

    def check(self, path, size, start=None):
        """What saving would answer, before a byte is sent."""
        parts = names.check(path)
        if size > self.limit:
            raise Refused("size")
        with self.turn:
            self.place(parts, start)
        with self.room(size, 0):
            return parts

    def place(self, parts, start=None, folder=False):
        """Which items on the path exist already and which names are new."""
        found = self.walk(parts)
        new = parts[len(found):]
        if any(item["name"] != part for item, part in zip(found, parts)):
            raise Refused("taken")
        if new and found and not found[-1]["folder"]:
            raise Refused("taken")
        if new and start:
            raise Refused("missing")
        if not new and (folder or found[-1]["folder"]):
            raise Refused("taken")
        if not new and start != label(found[-1]):
            raise Refused("exists", **self.saved(found[-1], self.people.read()))
        return found, new

    @contextmanager
    def room(self, size, files):
        """Something is kept back, so that deleting and the journal still work in a full folder.

        What is announced counts from the start, before a byte of it has come.
        """
        with self.turn:
            left = os.statvfs(self.files)
            if (
                left.f_bavail * left.f_frsize - self.coming[0] - size < self.spare_bytes
                or left.f_favail - self.coming[1] - files < self.spare_files
            ):
                raise Refused("full")
            self.coming = [self.coming[0] + size, self.coming[1] + files]
        try:
            yield
        finally:
            with self.turn:
                self.coming = [self.coming[0] - size, self.coming[1] - files]

    # Changing

    def save(self, caller, path, stream, size, start=None):
        with self.held(caller):
            parts = self.check(path, size, start)
        with self.room(size, 2 * len(parts) + 6), self.staging() as (stage, tree):
            sha256 = self.receive(stream, size, stage / "file")
            with self.change(caller) as change:
                found, new = self.place(parts, start)
                parent, unit = self.new_folders(change, parts, found, new[:-1], tree)
                if new:
                    item = {"id": secrets.token_hex(16), "version": 1}
                    change.add(ITEM, item["id"], 0, parent, parts[-1], names.folded(parts[-1]), unit, 1)
                    old = (None, None)
                else:
                    item = {"id": found[-1]["id"], "version": found[-1]["version"] + 1}
                    change.add("UPDATE item SET version = ? WHERE id = ?", item["version"], item["id"])
                    old = (path_of(parts), found[-1]["version"])
                change.add(
                    "INSERT INTO version VALUES (?, ?, ?, ?, ?, ?)",
                    item["id"], item["version"], sha256, size, change.time, change.actor,
                )
                change.journal("save", item["id"], unit, old, (path_of(parts), item["version"]))
                state = copies.first_state(parts[-1])
                if state:
                    change.add(QUEUE, item["id"], item["version"], unit, state)
                    head = copies.headline(item["id"], item["version"], sha256, change.time)
                    change.marker = unit, copies.short(head, state)
                inside = new or parts[-1:]
                os.rename(stage / "file", tree.joinpath(*inside))
                self.carry_out(change, parts, inside, stage, f"{item['id']}/{item['version']}")
        return label(item)

    def make_folder(self, caller, path):
        parts = names.check(path, True)
        with self.room(0, len(parts) + 4), self.staging() as (stage, tree), self.change(caller) as change:
            found, new = self.place(parts, folder=True)
            self.new_folders(change, parts, found, new, tree)
            self.carry_out(change, parts, new, stage)

    def delete(self, caller, path):
        with self.staging() as (stage, _), self.change(caller) as change:
            item = self.find(path)
            parts = unicodedata.normalize("NFC", path).split("/")
            # One row, also for a folder: what is in it goes with it, however much that is.
            change.journal("delete", item["id"], item["unit"], old=(path_of(parts), item["version"]))
            change.add(
                "UPDATE item SET trashed = ?, trashed_op = ? WHERE id = ?", change.time, caller.op, item["id"]
            )
            change.add(FORGET, item["id"])
            self.carry_out(change, parts, None, stage)

    @contextmanager
    def staging(self):
        stage = self.incoming / secrets.token_hex(16)
        try:
            (stage / "tree").mkdir(parents=True)
            yield stage, stage / "tree"
        except (OSError, sqlite3.Error) as error:
            if is_full(error):
                raise Refused("full") from error
            raise
        finally:
            shutil.rmtree(stage, ignore_errors=True)

    def receive(self, stream, size, target):
        sha256 = hashlib.sha256()
        with open(target, "xb") as file:
            os.fchmod(file.fileno(), 0o640)
            while size:
                piece = stream.read(min(size, 1 << 20))
                if not piece:
                    raise Refused("cut")
                sha256.update(piece)
                file.write(piece)
                size -= len(piece)
            file.flush()
            os.fsync(file.fileno())
        return sha256.hexdigest()

    @contextmanager
    def change(self, caller):
        """One change at a time, by a person who is still here, after any that was cut off."""
        with self.held(caller):
            self.settle()
            change = Change(caller)
            if self.db.execute(
                "SELECT 1 FROM journal WHERE op = ? AND actor <> ?", (caller.op, change.actor)
            ).fetchone():
                raise Refused("op")
            yield change

    def new_folders(self, change, parts, found, new, tree):
        """Folders are built aside and appear with what is in them, by one rename."""
        above = found if new or not found or found[-1]["folder"] else found[:-1]
        parent, unit = (above[-1]["id"], above[-1]["unit"]) if above else (ROOT, ROOT)
        done = len(found)
        for name in new:
            tree, done = tree / name, done + 1
            tree.mkdir()
            # A new top folder is shown closed; it opens once its rights row is written.
            tree.chmod(0o700 if parent == ROOT else 0o750)
            key = secrets.token_hex(16)
            if parent == ROOT:
                unit = key
                change.add("INSERT INTO rights VALUES (?, 'everyone')", unit)
            change.add(ITEM, key, 1, parent, name, names.folded(name), unit, None)
            change.journal("folder", key, unit, new=(path_of(parts[:done]), None))
            parent = key
        return parent, unit

    def carry_out(self, change, parts, inside, stage, version=None):
        """`inside` is the new part of the path, waiting in the stage's tree; None deletes the path.

        The copy changes before the file does, so it is never the copy of another version.
        """
        target, tree, copy = self.files.joinpath(*parts), stage / "tree", self.text.joinpath(*parts)
        plan = {
            "path": path_of(parts), "deleted": not inside, "version": version, "rows": change.rows,
            "opens": parts[0] if inside and (tree / parts[0]).is_dir() and len(inside) == len(parts) else None,
        }
        try:
            for folder, _, _ in os.walk(tree, topdown=False):
                sync(folder)
            self.db.execute("INSERT INTO pending VALUES (1, ?)", (json.dumps(plan),))
            if change.marker:
                self.put(stage, parts, *change.marker)
            elif not inside and copy.exists():
                shutil.rmtree(copy)
            if version:
                kept = self.versions / version
                kept.parent.mkdir(exist_ok=True)
                os.link(tree.joinpath(*inside), kept)
                sync(kept.parent)
                sync(self.versions)
            if inside:
                target = self.files.joinpath(*parts[: len(parts) - len(inside) + 1])
                os.rename(tree / inside[0], target)
            else:
                os.rename(target, tree / "gone")
            sync(target.parent)
            self.finish(plan)
        except (OSError, sqlite3.Error):
            if not self.settle():
                raise

    def settle(self):
        """After a cut the rename decides: visible is completed, the rest is undone, never made later."""
        row = self.db.execute("SELECT plan FROM pending").fetchone()
        if not row:
            return False
        plan = json.loads(row["plan"])
        target = self.files / plan["path"]
        kept = plan["version"] and self.versions / plan["version"]
        happened = target.exists() and (not kept or kept.exists() and target.samefile(kept))
        if happened != plan["deleted"]:
            self.finish(plan)
            return True
        if kept:
            kept.unlink(missing_ok=True)
            if kept.name == "1" and kept.parent.exists():
                kept.parent.rmdir()
        self.compare()
        self.db.execute("DELETE FROM pending")
        return False

    def finish(self, plan):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            for sql, values in plan["rows"]:
                self.db.execute(sql, values)
            self.db.execute("DELETE FROM pending")
            self.db.execute("COMMIT")
            if plan["opens"]:
                for top in (self.files / plan["opens"], self.text / plan["opens"]):
                    if top.exists():
                        os.chmod(top, 0o750)
            self.news.set()
        except sqlite3.Error:
            if self.db.in_transaction:
                self.db.execute("ROLLBACK")
            raise

    # Copies

    def put(self, stage, parts, unit, text=None):
        """Puts a copy in its place, by one rename; without `text` the one that lies in the stage.

        A folder that is there stays: a program that holds it open sees the new copy too.
        """
        new = stage / "text.txt"
        if text:
            new.write_text(text, encoding="utf-8")
        new.chmod(0o640)
        have = 0
        while have < len(parts) and self.text.joinpath(*parts[: have + 1]).is_dir():
            have += 1
        if have == len(parts):
            os.rename(new, self.text.joinpath(*parts, "text.txt"))
            return
        folder = stage / "copy"
        folder.mkdir()
        for number, name in enumerate(parts[have:], have):
            folder = folder / name
            folder.mkdir()
            # As in files/: a new top folder opens once its rights row is written.
            folder.chmod(0o750 if number or self.is_open(unit) else 0o700)
        os.rename(new, folder / "text.txt")
        os.rename(stage / "copy" / parts[have], self.text.joinpath(*parts[: have + 1]))

    def compare(self):
        """Makes the copies what the database says; what is missing or of another version is read again."""
        items = [item for item in self.db.execute(COPIED) if copies.first_state(item["name"])]
        # First out with all that is not theirs: it may stand where a copy or a folder goes.
        wanted = {f"{item['path']}/text.txt" for item in items}
        folders = {str(folder) for copy in wanted for folder in Path(copy).parents}
        for folder, inside, files in os.walk(self.text):
            here = Path(folder).relative_to(self.text)
            for name in list(inside):
                if str(here / name) not in folders:
                    shutil.rmtree(Path(folder, name))
                    inside.remove(name)
            for name in files:
                if str(here / name) not in wanted:
                    os.unlink(Path(folder, name))
        rows, wrong = [], []
        for item in items:
            state = copies.first_state(item["name"])
            parts = item["path"].split("/")
            head = copies.headline(item["id"], item["version"], item["sha256"], item["time"])
            try:
                with open(self.text.joinpath(*parts, "text.txt"), encoding="utf-8", errors="replace") as file:
                    start = file.read(500)
            except FileNotFoundError:
                start = ""
            ready = item["state"] == "ready" and start.startswith(f"{head}\n")
            if item["copied"] != item["version"] or item["state"] == "ready" and not ready:
                rows.append((item["id"], item["version"], item["unit"], state))
            else:
                state = item["state"]
            if not ready and start != copies.short(head, state):
                wrong.append((parts, item["unit"], copies.short(head, state)))
        # The rows first: a file that waits is read, whatever its copy says.
        self.db.execute("BEGIN IMMEDIATE")
        self.db.executemany(QUEUE, rows)
        self.db.execute("COMMIT")
        for parts, unit, text in wrong:
            with self.staging() as (stage, _):
                self.put(stage, parts, unit, text)
        if rows:
            self.news.set()

    def place_of(self, key):
        """Where a live item is now."""
        parts = []
        while key != ROOT:
            key, name = self.db.execute("SELECT parent, name FROM item WHERE id = ?", (key,)).fetchone()
            parts.insert(0, name)
        return path_of(parts)

    def waiting(self):
        """The newest file that waits for its copy: its row, its path and the open file; or None."""
        with self.turn:
            row = self.db.execute(
                "SELECT text.*, sha256, time FROM text"
                " JOIN version ON version.item = text.item AND number = text.version"
                " WHERE state = 'waiting' ORDER BY text.rowid DESC LIMIT 1"
            ).fetchone()
            return row and (
                row, self.place_of(row["item"]), open(self.versions / row["item"] / str(row["version"]), "rb")
            )

    def begun(self, row):
        """Counted before the answer is read: a document that ends the service with it counts too."""
        with self.turn:
            self.db.execute(
                "UPDATE text SET tries = tries + 1 WHERE item = ? AND version = ?", (row["item"], row["version"])
            )

    def again(self):
        """What ended its reader gets another try: the machine may have been in trouble."""
        with self.turn:
            self.db.execute("UPDATE text SET state = 'waiting' WHERE state = 'ended' AND tries < ?", (TRIES,))

    def publish(self, row, path, state, stage):
        """The copy in the stage goes to its place, if its file is still the one that was read, and there."""
        with open(stage / "text.txt") as file:
            os.fsync(file.fileno())
        with self.turn:
            self.settle()
            if not self.db.execute(
                "SELECT 1 FROM text WHERE item = ? AND version = ? AND state = 'waiting'", (row["item"], row["version"])
            ).fetchone() or self.place_of(row["item"]) != path:
                return
            parts = path.split("/")
            self.put(stage, parts, row["unit"])
            sync(self.text.joinpath(*parts))
            self.db.execute("UPDATE text SET state = ? WHERE item = ?", (state, row["item"]))
