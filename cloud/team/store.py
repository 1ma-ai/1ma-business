"""The company folder on disk: the tree, versions, trash and journal. One process, the only writer.

files/      what people see (as /company, read-only)
text/       the text of documents, <path of the file>/text.txt (as /company-text, read-only)
versions/   <item id>/<number>, a hard link to every version, the present one too
incoming/   changes being made; emptied at every start
"""
import ctypes
import errno
import fcntl
import hashlib
import itertools
import json
import os
import re
import secrets
import shutil
import sqlite3
import struct
import sys
import threading
import unicodedata
from collections import namedtuple
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

import copies
import names
from names import Refused

ROOT = "root"
RENAME = ctypes.CDLL(None, use_errno=True).renameat2
# Every mount the service sees, one in a line. Other systems, where only the tests run, have no such list.
MOUNTS = "/proc/self/mountinfo" if sys.platform == "linux" else os.devnull
SCHEMA = """
CREATE TABLE IF NOT EXISTS item (
  id TEXT PRIMARY KEY, folder INTEGER NOT NULL, parent TEXT NOT NULL, name TEXT NOT NULL,
  folded TEXT NOT NULL, unit TEXT NOT NULL, version INTEGER, trashed TEXT, trashed_op TEXT);
CREATE UNIQUE INDEX IF NOT EXISTS one_name ON item (parent, folded) WHERE trashed IS NULL;
CREATE INDEX IF NOT EXISTS item_parent ON item (parent);
CREATE INDEX IF NOT EXISTS item_trashed ON item (trashed, id) WHERE trashed IS NOT NULL;
CREATE TABLE IF NOT EXISTS version (
  item TEXT NOT NULL, number INTEGER NOT NULL, sha256 TEXT NOT NULL, size INTEGER NOT NULL,
  time TEXT NOT NULL, actor TEXT NOT NULL, PRIMARY KEY (item, number));
CREATE INDEX IF NOT EXISTS version_content ON version (sha256);
CREATE TABLE IF NOT EXISTS cited (item TEXT NOT NULL, number INTEGER NOT NULL, PRIMARY KEY (item, number));
CREATE TABLE IF NOT EXISTS gone (item TEXT NOT NULL, number INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS applied (unit TEXT PRIMARY KEY, who TEXT, old INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS rights (unit TEXT PRIMARY KEY, who TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS journal (
  number INTEGER PRIMARY KEY AUTOINCREMENT, time TEXT NOT NULL, op TEXT NOT NULL,
  action TEXT NOT NULL, actor TEXT NOT NULL, behalf TEXT NOT NULL, chat TEXT, item TEXT NOT NULL,
  unit TEXT NOT NULL, old_path TEXT, new_path TEXT, old_version INTEGER, new_version INTEGER,
  old_parent TEXT, old_item TEXT);
CREATE INDEX IF NOT EXISTS journal_op ON journal (op);
CREATE INDEX IF NOT EXISTS journal_actor ON journal (actor, time);
CREATE INDEX IF NOT EXISTS journal_item ON journal (item, number);
CREATE INDEX IF NOT EXISTS journal_old ON journal (old_item) WHERE old_item IS NOT NULL;
CREATE TABLE IF NOT EXISTS text (
  item TEXT PRIMARY KEY, version INTEGER NOT NULL, unit TEXT NOT NULL, state TEXT NOT NULL,
  tries INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS text_waiting ON text (state) WHERE state = 'waiting';
CREATE TABLE IF NOT EXISTS undo (
  id INTEGER PRIMARY KEY AUTOINCREMENT, actor TEXT NOT NULL, since TEXT, takes TEXT UNIQUE, bound INTEGER NOT NULL,
  time TEXT NOT NULL, op TEXT NOT NULL, finished TEXT, UNIQUE (actor, since));
CREATE TABLE IF NOT EXISTS undo_item (
  run INTEGER NOT NULL, item TEXT NOT NULL, first INTEGER NOT NULL, was TEXT NOT NULL, parent TEXT,
  version INTEGER, path TEXT NOT NULL, result TEXT, PRIMARY KEY (run, item));
CREATE TABLE IF NOT EXISTS pending (one INTEGER PRIMARY KEY CHECK (one = 1), plan TEXT NOT NULL);
INSERT OR IGNORE INTO rights VALUES ('root', 'everyone');
"""
ITEM = "INSERT INTO item (id, folder, parent, name, folded, unit, version) VALUES (?, ?, ?, ?, ?, ?, ?)"
JOURNAL = (
    "INSERT INTO journal (time, op, action, actor, behalf, chat, item, unit, old_path, new_path,"
    " old_version, new_version, old_parent, old_item) "
)
# What starts as {} says, and all that is in it and not in the trash by itself; folders come before their contents.
TREE = """
WITH RECURSIVE live (id, folder, name, unit, version, path) AS (
  SELECT id, folder, name, unit, version, {}
  UNION ALL
  SELECT item.id, item.folder, item.name, item.unit, item.version, live.path || '/' || item.name
  FROM live JOIN item ON item.parent = live.id AND item.trashed IS NULL)
SELECT live.*, version.sha256, version.time, text.state, text.version AS copied FROM live
LEFT JOIN version ON version.item = live.id AND version.number = live.version
LEFT JOIN text ON text.item = live.id
"""
# Every live file, with its path.
LIVE = TREE.format("name FROM item WHERE parent = 'root' AND trashed IS NULL")
COPIED = LIVE + "WHERE NOT live.folder"
# One item, with paths that start behind its own name.
WHOLE = TREE.format("'' FROM item WHERE id = ?")
# An item and all that is in it, also what is in the trash there.
INSIDE = """
WITH RECURSIVE inside (id) AS (
  VALUES (?) UNION ALL SELECT item.id FROM inside JOIN item ON item.parent = inside.id)
"""
# What a run takes back: the rows of the run it names, or this person's up to its bound.
MINE = "CASE WHEN takes IS NULL THEN journal.actor = undo.actor AND number <= bound ELSE journal.op = takes END"
# Rows on an item after its first one that are neither that nor the run's own.
OTHERS = (
    "SELECT 1 FROM journal JOIN undo ON undo.id = ? WHERE number > ? AND journal.op <> undo.op"
    f" AND NOT ({MINE}) AND item "
)
# New files go first, their names get free. Then what was there, folders before what is in them. New folders last.
# Of two that had one name only one can get it. In each pass a folder is tried before a file.
TARGETS = """
SELECT undo_item.*, item.folder FROM undo_item LEFT JOIN item ON item.id = undo_item.item
WHERE run = ? AND (result IS NULL OR ?)
ORDER BY CASE WHEN was = 'live' THEN 2 - folder ELSE 3 * folder END,
  folder * CASE WHEN was = 'live' THEN length(path) ELSE -length(path) END, first DESC
"""
RESULT = "UPDATE undo_item SET result = ? WHERE run = ? AND item = ?"
PAGE = 1000
# How long the trash is kept, and how far back an undo goes.
DAYS = 30
# An undo ends its call after so many changes, once the file it is at is back: a request has one minute.
STRETCH = 200
# What undoing must leave of the reserve that saving leaves whole. Deleting may use the rest.
HALF = 0.5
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

    def __init__(self, folder, first_uid=20000):
        self.first_uid = first_uid
        self.rights = Path(folder, "rights.json")
        self.file = Path(folder, "names.json")
        self.lock = Path(folder, "lock")

    def read(self):
        return json.loads(self.file.read_text())

    def since(self, number):
        person = self.read().get(str(number), {})
        return person.get("since") if person.get("state") == "active" else None

    def same(self, number, since):
        """Still active, and not removed and taken back in the meantime."""
        people = self.read()
        person = people.get(str(number), {})
        if person.get("state") != "active" or since is None or person.get("since") != since:
            raise Refused("who")
        return people

    @contextmanager
    def held(self, caller):
        """Remove takes this lock alone, so it returns before or after what is done in here."""
        with open(self.lock) as lock:
            fcntl.flock(lock, fcntl.LOCK_SH)
            yield self.same(caller.number, caller.since) if caller else self.read()


class Change:
    """What the database will say once the change is on disk."""

    def __init__(self, caller):
        self.caller = caller
        self.actor = f"person:{caller.number}"
        self.time = moment(datetime.now(timezone.utc))
        self.rows = []
        # The rights unit of the copies that appear, and what the one copy says until its file is read.
        # Without words: the copies that lie in the stage. None: no copy appears.
        self.copies = None
        # A new top folder, shown to nobody until its rights row is written.
        self.opens = None

    def add(self, sql, *values):
        self.rows.append([sql, values])

    def journal(self, action, item, unit, old=(None, None, None), new=(None, None), old_item=None):
        """`old` is path, version and parent: the path alone is wrong once a folder above is renamed."""
        self.add(
            JOURNAL + "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            self.time, self.caller.op, action, self.actor, self.actor, self.caller.chat, item, unit,
            old[0], new[0], old[1], new[1], old[2], old_item,
        )


def moment(time):
    return time.astimezone(timezone.utc).isoformat(timespec="milliseconds")


def days_ago(days):
    return moment(datetime.now(timezone.utc) - timedelta(days=days))


def just_after(time):
    return moment(datetime.fromisoformat(time) + timedelta(milliseconds=1))


def path_of(parts):
    return "/".join(parts)


def nearest(folders, name):
    """Where something of this name goes from the trash: to the lowest of its folders that is still there."""
    there = itertools.takewhile(lambda folder: not folder["trashed"], folders)
    return path_of([*(folder["name"] for folder in there), name])


def label(item):
    """Names one version of one file, or one folder: a new one under an old name gets another label."""
    suffix = f"-{item['sha256'][:8]}" if item["version"] else ""
    return f"{item['version'] or 0}-{item['id'][:8]}{suffix}"


def places(parts):
    """The most directories and files that one change of one file makes, its stage and its copy too."""
    return 2 * len(parts) + 6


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
        # Set when a file may wait for its copy, and when something found no room.
        self.news, self.tight = threading.Event(), threading.Event()
        trees = ((self.files, 0o750), (self.text, 0o750), (self.versions, 0o700), (self.incoming, 0o700))
        # Before anything is changed: what is read, cleaned, written or closed below lies in its own tree.
        for folder, _ in trees:
            if os.path.lexists(folder) and not is_its_own(folder):
                raise NotADirectoryError(f"{folder.name} is not a tree of its own: a link, a mount or an unreadable place")
        for folder, mode in trees:
            folder.mkdir(exist_ok=True)
            folder.chmod(mode)
        self.file = root / "journal.sqlite"
        self.copying = root / "copying"
        self.copying.touch(mode=0o600, exist_ok=True)
        mark = root / "restoring"
        restoring = mark.exists()
        source = self.file.absolute().as_uri() + "?mode=rw" if restoring else self.file
        self.db = sqlite3.connect(source, uri=restoring, isolation_level=None, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        if restoring:
            missing = changed = 0
            for row in self.db.execute("SELECT * FROM version"):
                try:
                    with open(self.versions / row["item"] / str(row["number"]), "rb") as file:
                        if (os.fstat(file.fileno()).st_size != row["size"]
                                or hashlib.file_digest(file, "sha256").hexdigest() != row["sha256"]):
                            changed += 1
                except FileNotFoundError:
                    missing += 1
            if missing or changed:
                raise SystemExit(f"versions missing: {missing}, changed: {changed}")
            for folder in self.versions.iterdir():
                for file in folder.iterdir():
                    if not self.db.execute("SELECT 1 FROM version WHERE item = ? AND number = ?",
                                           (folder.name, file.name)).fetchone():
                        file.unlink()
                if not any(folder.iterdir()):
                    folder.rmdir()
            self.erase(restoring=True)
            for tree in (self.files, self.text):
                for entry in tree.iterdir():
                    if entry.is_dir():
                        shutil.rmtree(entry)
                    else:
                        entry.unlink()
            self.db.execute("DELETE FROM applied")
            self.db.execute("DELETE FROM text")
        self.db.execute("PRAGMA journal_mode = WAL")
        self.db.execute("PRAGMA synchronous = FULL")
        self.db.executescript(SCHEMA)
        self.grants, self.shut, self.names = None, set(), None
        with self.held():
            if not restoring:
                self.erase()
            with self.copy_lock() as free:
                if free:
                    self.sweep()
            for left in self.incoming.iterdir():
                shutil.rmtree(left)
            # A document that was being read when the service ended, twice, is not tried a third time.
            self.db.execute("UPDATE text SET state = 'ended' WHERE state = 'waiting' AND tries >= ?", (TRIES,))
            if restoring:
                for item in self.db.execute(LIVE):
                    path = self.files / item["path"]
                    if item["folder"]:
                        path.mkdir()
                        self.directory(path, self.grant(item["unit"]))
                    else:
                        os.link(self.versions / item["id"] / str(item["version"]), path)
            self.compare()
            if restoring:
                mark.unlink()
                sync(root)

    @contextmanager
    def copy_lock(self, shared=False):
        with open(self.copying) as lock:
            try:
                fcntl.flock(lock, (fcntl.LOCK_SH if shared else fcntl.LOCK_EX) | fcntl.LOCK_NB)
            except BlockingIOError:
                yield False
            else:
                yield True

    def copy(self):
        with self.copy_lock(shared=True) as free:
            if not free:
                raise Refused("busy")
            dump = self.file.with_name("dump")
            dump.unlink(missing_ok=True)
            with self.beside() as view:
                with self.held():
                    self.settle()
                    view.execute("BEGIN")
                    # BEGIN alone leaves the snapshot undecided until the first read.
                    view.execute("SELECT 1 FROM journal LIMIT 1").fetchone()
                with closing(sqlite3.connect(dump)) as target:
                    view.backup(target, pages=256)
        return {}

    @contextmanager
    def held(self, caller=None):
        """Whatever is selected or changed in here is for a person who is still here."""
        with self.turn, self.people.held(caller) as people:
            decisions = json.loads(self.people.rights.read_text())
            grants = {}
            for unit, entry in decisions.items():
                if entry == "everyone":
                    grants[unit] = None
                else:
                    who = entry["who"]
                    if not isinstance(who, list) or any(type(n) is not int for n in who):
                        raise ValueError("rights")
                    grants[unit] = [n for n in who if people.get(str(n), {}).get("state") == "active"]
            if grants != self.grants:
                self.grants = grants
                try:
                    self.settle()
                    self.apply()
                except BaseException:
                    self.grants = None
                    raise
            previous, self.names = self.names, people
            if caller:
                self.shut = {u for u, ids in grants.items() if ids is not None and caller.number not in ids}
            try:
                yield
            finally:
                self.names = previous

    def grant(self, unit):
        if unit == ROOT:
            return None
        if unit in self.grants:
            return self.grants[unit]
        if not self.db.execute("SELECT 1 FROM rights WHERE unit = ?", (unit,)).fetchone():
            return []

    def is_open(self, unit):
        return unit not in self.shut and self.grant(unit) != []

    def directory(self, path, who):
        # Linux access ACL v2. The group entry is empty for named readers, even with a read/search mask.
        entries = [(1, 7, -1)]
        if who:
            entries.extend((2, 5, self.people.first_uid + n) for n in sorted(set(who)))
        entries.append((4, 5 if who is None else 0, -1))
        if who:
            entries.append((16, 5, -1))
        entries.append((32, 0, -1))
        os.setxattr(path, "system.posix_acl_access", struct.pack("<I", 2) +
                    b"".join(struct.pack("<HHi", *entry) for entry in entries))

    def apply(self):
        def failed(error):
            raise error  # never exchange a partial walk

        for row in self.db.execute("SELECT name, unit FROM item WHERE parent = 'root' AND folder AND trashed IS NULL"):
            unit = row["unit"]
            wanted = self.grant(unit)
            state = self.db.execute("SELECT who, old FROM applied WHERE unit = ?", (unit,)).fetchone()
            prior, old = state or ("null", 0)
            tops = [p for p in (self.files / row["name"], self.text / row["name"]) if p.exists()]
            if prior != json.dumps(wanted):
                before = prior and json.loads(prior)
                if prior is None or wanted is not None and (before is None or set(before) - set(wanted)):
                    old = 1
                self.db.execute("REPLACE INTO applied VALUES (?, NULL, ?)", (unit, old))
                for top in tops:
                    self.directory(top, wanted)
                for top in tops:
                    for folder, dirs, _ in os.walk(top, onerror=failed):
                        for name in dirs:
                            self.directory(Path(folder, name), wanted)
                self.db.execute("UPDATE applied SET who = ? WHERE unit = ?", (json.dumps(wanted), unit))
            elif not state:
                for top in tops:
                    self.directory(top, wanted)
            if old:
                try:
                    for top in tops:
                        with self.staging() as (stage, tree):
                            for folder, _, files in os.walk(top, onerror=failed):
                                new = tree / Path(folder).relative_to(top)
                                new.mkdir(exist_ok=True)
                                self.directory(new, wanted)
                                for name in files:
                                    os.link(Path(folder, name), new / name)
                                sync(new)
                            if RENAME(-100, bytes(tree), -100, bytes(top), 2):  # RENAME_EXCHANGE
                                raise OSError(ctypes.get_errno(), "renameat2")
                            sync(top.parent)
                except Refused as error:
                    if error.code == "full":
                        continue
                    raise
                self.db.execute("UPDATE applied SET old = 0 WHERE unit = ?", (unit,))

    def rights(self, unit=None):
        with self.held():
            tops = [dict(row) for row in self.db.execute(
                "SELECT name, unit FROM item WHERE parent = 'root' AND folder AND trashed IS NULL")]
            if unit is None:
                return {"items": tops}
            if not any(row["unit"] == unit for row in tops):
                raise Refused("missing")
            self.apply()
            return {}

    def new_name(self, unit, name, key=None):
        if self.db.execute("SELECT 1 FROM applied WHERE unit = ? AND old", (unit,)).fetchone():
            raise Refused("full")
        if unit == ROOT:
            for top in self.db.execute("SELECT unit FROM item WHERE parent = 'root' AND folder"):
                other = top["unit"]
                if key != other and self.grant(other) is not None:
                    for paths in self.db.execute("SELECT old_path, new_path FROM journal WHERE item = ?", (other,)):
                        if any(p and "/" not in p and names.folded(p) == names.folded(name) for p in paths):
                            raise Refused("taken")

    # Reading

    def walk(self, parts):
        """The items along a path, as far as they exist."""
        found, parent = [], ROOT
        for part in parts:
            item = self.db.execute(
                "SELECT item.*, sha256 FROM item LEFT JOIN version ON version.item = id AND number = item.version"
                " WHERE parent = ? AND folded = ? AND trashed IS NULL",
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

    def above(self, item):
        """The folders an item is in, from the top, also those in the trash."""
        found = []
        while item := self.db.execute("SELECT * FROM item WHERE id = ?", (item["parent"],)).fetchone():
            found.insert(0, item)
        return found

    def place_of(self, item):
        """The path of an item, or the one it had when it went to the trash."""
        return path_of([one["name"] for one in (*self.above(item), item)])

    def is_live(self, item):
        return not any(one["trashed"] for one in (*self.above(item), item))

    def item(self, key):
        return self.db.execute("SELECT * FROM item WHERE id = ?", (key,)).fetchone()

    def version(self, item, number):
        return self.db.execute("SELECT * FROM version WHERE item = ? AND number = ?", (item["id"], number)).fetchone()

    def saved(self, item, people):
        if item["folder"]:
            return {"version": label(item)}
        return self.told(self.version(item, item["version"]), people)

    def told(self, version, people):
        who = people.get(version["actor"].removeprefix("person:"), {}).get("name")
        return {
            "version": label({"id": version["item"], "version": version["number"], "sha256": version["sha256"]}),
            "size": version["size"], "time": version["time"], "who": who,
        }

    def list(self, path="", after=None):
        """Up to a page of rows, folders first, and where the next page starts."""
        people = self.names or self.people.read()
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
            rows = []
            for item in items:
                row = {"name": item["name"], "folder": bool(item["folder"])}
                if not path and item["folder"] and self.grant(item["unit"]) is not None:
                    row.update(locked=True, canOpen=self.is_open(item["unit"]))
                if self.is_open(item["unit"]):
                    row.update(self.saved(item, people))
                    if not item["folder"]:
                        row["text"] = SHOWN.get(item["state"])
                rows.append(row)
            who = self.grant(parent["unit"]) if path else None
        more = f"{1 - items[-1]['folder']}/{items[-1]['folded']}" if len(items) == PAGE else None
        return {"items": rows, "next": more} | (
            {"people": [people[str(n)]["name"] for n in who]} if who else {})

    def read(self, path):
        """The present version: an open file and its label, from one moment."""
        with self.turn:
            item = self.find(path)
            if item["folder"]:
                raise Refused("missing")
            return open(self.versions / item["id"] / str(item["version"]), "rb"), label(item)

    def versions_of(self, path):
        """Every version of a file, the newest first."""
        people = self.names or self.people.read()
        with self.turn:
            item = self.find(path)
            if item["folder"]:
                raise Refused("missing")
            rows = self.db.execute("SELECT * FROM version WHERE item = ? ORDER BY number DESC", (item["id"],))
            return {"versions": [self.told(row, people) for row in rows]}

    def trash(self, after=None):
        """Up to a page of what was deleted, the newest first. A deleted folder is one row."""
        people = self.names or self.people.read()
        time, _, last = (after or "~/").partition("/")
        with self.turn:
            items = self.db.execute(
                "SELECT item.*, j.actor, j.old_path FROM item JOIN journal j ON j.number ="
                " (SELECT number FROM journal WHERE item = item.id AND action = 'delete' ORDER BY number DESC LIMIT 1)"
                " WHERE item.unit NOT IN (SELECT value FROM json_each(?))"
                " AND (item.unit = 'root' OR item.unit IN (SELECT unit FROM rights) OR item.unit IN (SELECT key FROM json_each(?)))"
                " AND trashed >= ? AND (trashed, id) < (?, ?) ORDER BY trashed DESC, id DESC LIMIT ?",
                (json.dumps(list(self.shut)), json.dumps(self.grants), days_ago(DAYS), time, last, PAGE),
            ).fetchall()
            rows = [
                {
                    "item": item["id"], "name": item["name"], "folder": bool(item["folder"]),
                    "time": item["trashed"], "path": item["old_path"],
                    "who": people.get(item["actor"].removeprefix("person:"), {}).get("name"),
                }
                for item in items
                if self.is_open(item["unit"])
            ]
        return {"items": rows, "next": f"{items[-1]['trashed']}/{items[-1]['id']}" if len(items) == PAGE else None}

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
        if new:
            self.new_name(found[-1]["unit"] if found else ROOT, parts[0])
        if new and start:
            raise Refused("missing")
        if not new and (folder or found[-1]["folder"]):
            raise Refused("taken")
        if not new and start != label(found[-1]):
            raise Refused("exists", **self.saved(found[-1], self.names or self.people.read()))
        return found, new

    @contextmanager
    def room(self, size, files, share=1):
        """Something is kept back, so that undoing and deleting still work in a full folder.

        `share` is how much of the reserve must be left. What is announced counts from the start,
        before a byte of it has come. A directory or a short copy takes a block, too.
        """
        size += files << 12
        with self.turn:
            left = os.statvfs(self.files)
            if (
                left.f_bavail * left.f_frsize - self.coming[0] - size < self.spare_bytes * share
                or left.f_favail - self.coming[1] - files < self.spare_files * share
            ):
                self.tight.set()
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
        with self.room(size, places(parts)), self.staging() as (stage, tree):
            sha256 = self.receive(stream, size, stage / "file")
            with self.change(caller) as change:
                found, new = self.place(parts, start)
                parent, unit = self.new_folders(change, parts, found, new[:-1], tree)
                if new:
                    item = {"id": secrets.token_hex(16), "version": None, "parent": parent, "unit": unit}
                    change.add(ITEM, item["id"], 0, parent, parts[-1], names.folded(parts[-1]), unit, None)
                else:
                    item = found[-1]
                inside = new or parts[-1:]
                os.rename(stage / "file", tree.joinpath(*inside))
                return self.next_version(change, stage, "save", item, parts, inside, sha256, size)

    def restore(self, caller, path, version, start):
        """The old content becomes the next version; the one it replaces stays between them."""
        with self.staging() as (stage, tree), self.change(caller) as change:
            item = self.find(path)
            if item["folder"]:
                raise Refused("missing")
            if start != label(item):
                raise Refused("exists", **self.saved(item, self.names))
            old = self.db.execute(
                "SELECT * FROM version WHERE item = ? AND number || '-' || substr(item, 1, 8) || '-' || substr(sha256, 1, 8) = ?",
                (item["id"], version),
            ).fetchone()
            if not old:
                raise Refused("missing")
            return self.bring_back(change, stage, tree, item, old)

    def bring_back(self, change, stage, tree, item, old):
        if old["sha256"] == self.version(item, item["version"])["sha256"]:
            return label(item)
        parts = self.place_of(item).split("/")
        with self.room(0, places(parts), HALF):
            os.link(self.versions / item["id"] / str(old["number"]), tree / parts[-1])
            return self.next_version(change, stage, "restore", item, parts, parts[-1:], old["sha256"], old["size"])

    def next_version(self, change, stage, action, item, parts, inside, sha256, size, old_item=None):
        """What lies in the stage's tree becomes the present version of the file."""
        key, number, path = item["id"], (item["version"] or 0) + 1, path_of(parts)
        old = (path, item["version"], item["parent"]) if item["version"] else (None, None, None)
        change.add("UPDATE item SET version = ? WHERE id = ?", number, key)
        change.add(
            "INSERT INTO version VALUES (?, ?, ?, ?, ?, ?)", key, number, sha256, size, change.time, change.actor
        )
        change.journal(action, key, item["unit"], old, (path, number), old_item)
        words = self.queue(change, key, number, item["unit"], parts[-1], sha256, change.time)
        change.copies = words and (item["unit"], words)
        self.carry_out(change, stage, new=parts, inside=inside, version=f"{key}/{number}", made=True)
        return label({"id": key, "version": number, "sha256": sha256})

    def queue(self, change, key, number, unit, name, sha256, time):
        """A document waits to be read; what its copy says until then. None for a file that needs no copy."""
        state = copies.first_state(name)
        if state:
            change.add(QUEUE, key, number, unit, state)
            return copies.short(copies.headline(key, number, sha256, time), state)

    def make_folder(self, caller, path, share=1):
        parts = names.check(path, True)
        with self.room(0, places(parts), share), self.staging() as (stage, tree), self.change(caller) as change:
            found, new = self.place(parts, folder=True)
            self.new_folders(change, parts, found, new, tree)
            self.carry_out(change, stage, new=parts, inside=new)

    def delete(self, caller, path):
        with self.staging() as (stage, _), self.change(caller) as change:
            item = self.find(path)
            self.discard(change, stage, item)
            return item["id"]

    def discard(self, change, stage, item):
        """One row, also for a folder: what is in it goes with it, however much that is."""
        path = self.place_of(item)
        change.journal("delete", item["id"], item["unit"], old=(path, item["version"], item["parent"]))
        change.add("UPDATE item SET trashed = ?, trashed_op = ? WHERE id = ?", change.time, change.caller.op, item["id"])
        change.add(INSIDE + "DELETE FROM text WHERE item IN inside", item["id"])
        self.carry_out(change, stage, old=path.split("/"))
        if self.db.execute("SELECT 1 FROM applied WHERE old").fetchone():
            self.apply()

    def apart(self, source, unit):
        return source != unit and (self.grant(source) is not None or self.grant(unit) is not None)

    def move(self, caller, path, to, start=None):
        """Another name or place. `start` is the label the person saw there."""
        with self.held(caller):
            self.settle()
            item = self.find(path)
            parts = names.check(to, bool(item["folder"]))
            found = self.walk(parts)
            cross = not item["folder"] and self.apart(item["unit"], found[-1]["unit"] if found else ROOT)
            if (start or cross) and start != label(item):
                raise Refused("exists", **self.saved(item, self.names))
            if path_of(parts) == self.place_of(item):
                return
            if cross:
                found, new = self.place(parts, folder=True)
                version = self.version(item, item["version"])
                with self.room(0, places(parts), HALF), self.staging() as (stage, tree), self.change(caller) as change:
                    parent, unit = self.new_folders(change, parts, found, new[:-1], tree)
                    key = secrets.token_hex(16)
                    change.add(ITEM, key, 0, parent, parts[-1], names.folded(parts[-1]), unit, None)
                    os.link(self.versions / item["id"] / str(item["version"]), tree.joinpath(*new))
                    self.next_version(change, stage, "save", {"id": key, "version": None, "unit": unit},
                                      parts, new, version["sha256"], version["size"], item["id"])
                self.delete(caller, path)
                return
            if len(self.free(item, parts, "apart")) < len(parts) - 1:
                with self.room(0, 2 * places(parts), HALF):
                    pass  # for both, before the first is made
                self.make_folder(caller, path_of(parts[:-1]), HALF)
            with self.staging() as (stage, tree), self.change(caller) as change:
                self.relocate(change, stage, tree, item, parts)

    def untrash(self, caller, key):
        """Back to its folder; if that is gone, to the nearest one above that is there. Says where it is now."""
        with self.staging() as (stage, tree), self.change(caller) as change:
            item = self.db.execute("SELECT * FROM item WHERE id = ? AND trashed >= ?", (key, days_ago(DAYS))).fetchone()
            if not item or not self.is_open(item["unit"]):
                raise Refused("missing")
            path = nearest(self.above(item), item["name"])
            self.relocate(change, stage, tree, item, names.check(path, bool(item["folder"])))
            return path

    def free(self, item, parts, refusal="missing"):
        """The folders on the path that exist. Refused when the item cannot stand at its end."""
        found = self.walk(parts)
        if len(found) == len(parts) and found[-1]["id"] == item["id"]:
            found.pop()  # its own name in other letters
        if item["id"] in (one["id"] for one in found):
            raise Refused("name")
        if (
            len(found) == len(parts)
            or any(one["name"] != part for one, part in zip(found, parts))
            or found and not found[-1]["folder"]
        ):
            raise Refused("taken")
        unit = found[-1]["unit"] if found else ROOT
        source = item["unit"]
        if item["folder"] and len(parts) == 1:
            if item["parent"] == ROOT:
                unit = source
            elif self.grants.get(item["id"]) is not None:
                raise Refused(refusal)
        if self.apart(source, unit):
            raise Refused(refusal)
        self.new_name(unit if found else ROOT, parts[0], item["id"])
        longest = max(len(one["path"]) for one in self.db.execute(WHOLE, (item["id"],)))
        if len(path_of(parts)) + longest >= names.LONGEST:
            raise Refused("name")
        return found

    def relocate(self, change, stage, tree, item, parts):
        """The item stands at this path, whose folders exist: moved there, or built again if it is in the trash.

        Its id and versions stay. The rights unit of everything in it follows, also of what is in the trash there.
        """
        key = item["id"]
        above = self.free(item, parts)
        was = self.place_of(item)
        old = was if self.is_live(item) else None
        inside = [] if old else self.db.execute(WHOLE, (key,)).fetchall()
        with self.room(0, places(parts) + 2 * len(inside), HALF):
            unit = self.stand(change, item, above[-1] if above else None, parts[-1])
            change.journal(
                "move" if old else "untrash", key, unit,
                (was, item["version"], item["parent"]), (path_of(parts), item["version"]),
            )
            change.copies = unit, None
            if not old:
                who = self.grant(item["unit"])
                self.build(change, stage, tree, inside, parts[-1], unit, who)
                if unit == key:
                    change.add("INSERT INTO applied VALUES (?, ?, 0) ON CONFLICT DO UPDATE SET who = excluded.who",
                               unit, json.dumps(who))
            elif not item["folder"] and copies.ending(item["name"]) != copies.ending(parts[-1]):
                change.add("DELETE FROM text WHERE item = ?", key)
                version = self.version(item, item["version"])
                words = self.queue(change, key, item["version"], unit, parts[-1], version["sha256"], version["time"])
                change.copies = words and (unit, words)
            self.carry_out(
                change, stage, old=old and old.split("/"), new=parts, inside=parts[-1:],
                version=None if item["folder"] else f"{key}/{item['version']}",
            )

    def stand(self, change, item, folder, name):
        """The rows of an item that gets this folder, None for the root, and this name. Says its rights unit."""
        key, was = item["id"], item["unit"]
        parent, unit = (folder["id"], folder["unit"]) if folder else (ROOT, key if item["folder"] else ROOT)
        change.add(
            "UPDATE item SET parent = ?, name = ?, folded = ?, trashed = NULL, trashed_op = NULL WHERE id = ?",
            parent, name, names.folded(name), key,
        )
        if unit != was:
            if unit == key:  # a new top folder is open to whom the one it leaves is open
                change.add("INSERT INTO rights SELECT ?, who FROM rights WHERE unit = ?", unit, was)
            elif was == key:
                change.add("DELETE FROM rights WHERE unit = ?", was)
            change.add(INSIDE + "UPDATE item SET unit = ? WHERE id IN inside", key, unit)
            change.add(INSIDE + "UPDATE text SET unit = ? WHERE item IN inside", key, unit)
        return unit

    def build(self, change, stage, tree, inside, name, unit, who):
        """A tree from the trash: links to its versions, and copies that wait to be read."""
        for one in inside:
            path = name + one["path"]
            if one["folder"]:
                (tree / path).mkdir()
                self.directory(tree / path, who)
                continue
            os.link(self.versions / one["id"] / str(one["version"]), tree / path)
            words = self.queue(
                change, one["id"], one["version"], unit, path.rpartition("/")[2], one["sha256"], one["time"]
            )
            if words:
                copy = Path(f"{stage}/copies{one['path']}")
                copy.mkdir(parents=True)
                (copy / "text.txt").write_text(words, encoding="utf-8")
        for folder, _, files in os.walk(stage / "copies"):
            self.directory(folder, who)
            for file in files:
                os.chmod(Path(folder, file), 0o640)

    @contextmanager
    def staging(self):
        stage = self.incoming / secrets.token_hex(16)
        try:
            (stage / "tree").mkdir(parents=True)
            yield stage, stage / "tree"
        except (OSError, sqlite3.Error) as error:
            if is_full(error):
                self.tight.set()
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
            self.directory(tree, [] if parent == ROOT else self.grant(unit) if above else None)
            key = secrets.token_hex(16)
            if parent == ROOT:
                unit, change.opens = key, name
                change.add("INSERT INTO rights VALUES (?, 'everyone')", unit)
            change.add(ITEM, key, 1, parent, name, names.folded(name), unit, None)
            change.journal("folder", key, unit, new=(path_of(parts[:done]), None))
            parent = key
        return parent, unit

    def carry_out(self, change, stage, old=None, new=None, inside=None, version=None, made=False):
        """What is at `old` leaves, and something appears at `new`: the same thing, or from the stage's tree.

        `inside` is the part of the new path that waits in the tree. `version` is the file's entry in
        versions/, `made` that this change makes it. A copy never stands beside a file of another version:
        the old one leaves before the file does, and what appears by a move gets its copy after it.
        """
        tree, copy = stage / "tree", old and self.text.joinpath(*old)
        plan = {
            "from": old and path_of(old), "to": new and path_of(new), "version": version, "made": made,
            "rows": change.rows, "opens": change.opens,
        }
        try:
            for folder, _, _ in os.walk(tree, topdown=False):
                sync(folder)
            self.db.execute("INSERT INTO pending VALUES (1, ?)", (json.dumps(plan),))
            if old and copy.exists():
                if change.copies and not change.copies[1]:
                    os.rename(copy, stage / "copies")
                else:
                    shutil.rmtree(copy)
            if change.copies and not old:
                self.put(stage, new, *change.copies, opening=change.opens)
            if made:
                kept = self.versions / version
                kept.parent.mkdir(exist_ok=True)
                os.link(tree.joinpath(*inside), kept)
                sync(kept.parent)
                sync(self.versions)
            start = self.files.joinpath(*old) if old else tree / inside[0]
            end = self.files.joinpath(*new[: len(new) - len(inside) + 1]) if new else tree / "gone"
            os.rename(start, end)
            for folder in {start.parent, end.parent} - {tree}:
                sync(folder)
            if change.copies and old:
                self.put(stage, new, *change.copies)
            self.finish(plan)
        except (OSError, sqlite3.Error):
            if not self.settle():
                raise

    def settle(self):
        """After a cut the disk decides: what has happened is completed, the rest is undone, never made later."""
        row = self.db.execute("SELECT plan FROM pending").fetchone()
        if not row:
            return False
        plan = json.loads(row["plan"])
        kept = plan["version"] and self.versions / plan["version"]
        if plan["to"]:
            target = self.files / plan["to"]
            happened = target.exists() and (not kept or kept.exists() and target.samefile(kept))
        else:
            happened = not (self.files / plan["from"]).exists()
        if happened:
            self.finish(plan)
            if plan["from"] and plan["to"]:
                self.compare()  # its copy may still be on the way
            return True
        if plan["made"]:
            kept.unlink(missing_ok=True)
            if kept.name == "1" and kept.parent.exists():
                kept.parent.rmdir()
        self.compare()
        self.db.execute("DELETE FROM pending")
        return False

    @contextmanager
    def together(self):
        """All rows or none."""
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
            self.db.execute("COMMIT")
        except BaseException:
            if self.db.in_transaction:
                self.db.execute("ROLLBACK")
            raise

    @contextmanager
    def alone(self):
        """The database for the clean-up, after any change that was cut off."""
        with self.held():
            self.settle()
            with self.together():
                yield self.db

    @contextmanager
    def beside(self):
        """The database as it is now, for a long look that keeps nobody waiting."""
        with closing(sqlite3.connect(self.file)) as db:
            yield db

    def linked(self, key):
        return {row[0] for row in self.db.execute("""
            WITH RECURSIVE chain(id) AS (VALUES (?)
              UNION SELECT old_item FROM journal JOIN chain ON item = id WHERE old_item IS NOT NULL
              UNION SELECT item FROM journal JOIN chain ON old_item = id)
            SELECT id FROM chain""", (key,))}

    def preview(self, key, refusal="missing"):
        item = self.item(key)
        if not item or item["folder"]:
            raise Refused(refusal)
        def where(row):
            return dict(item=row["id"], path=self.place_of(row), trash=not self.is_live(row))
        versions = "SELECT number, time, size FROM version WHERE item = ? ORDER BY number"
        result = dict(where(item), versions=[dict(r) for r in self.db.execute(versions, (key,))])
        equal = {k: [] for k in self.linked(key) if k != key and self.item(k)}
        for other, a, b in self.db.execute("""
                SELECT b.item, a.number, b.number FROM version a JOIN version b USING (sha256)
                WHERE a.item = ? AND b.item <> a.item ORDER BY 1, 2, 3""", (key,)):
            equal.setdefault(other, []).append((a, b))
        result["others"] = [dict(where(self.item(k)), equal=equal[k]) for k in sorted(equal)]
        result["token"] = hashlib.sha256(json.dumps(result, sort_keys=True).encode()).hexdigest()
        return result

    def erase(self, order=None, restoring=False):
        file = self.file.with_name("erased.json")
        erased = json.loads(file.read_text()) if restoring or order is not None or file.exists() else {}
        if order is None:
            present = "SELECT 1 FROM journal WHERE item=?1 UNION ALL SELECT 1 FROM gone WHERE item=?1"
            order = {k: None for k in erased if self.item(k) or self.db.execute(present, (k,)).fetchone()}
            if not order and file.exists():
                return
        with self.copy_lock() as free:
            if not free:
                raise Refused("busy")
            self.settle()
            if any(k not in erased and token != self.preview(k, "changed")["token"] for k, token in order.items()):
                raise Refused("changed")
            ids = set(order) | {k for key in order for k in self.linked(key) if not self.item(k)}
            new = file.with_suffix(".new")
            new.write_text(json.dumps(dict.fromkeys(ids, days_ago(0)) | erased))
            with new.open() as out:
                os.fsync(out.fileno())
            new.replace(file)
            sync(file.parent)
            with self.together():
                for k in ids:
                    if not restoring and (item := self.item(k)) and self.is_live(item):
                        path = self.place_of(item)
                        (self.files / path).unlink(missing_ok=True)
                        sync((self.files / path).parent)
                        if (text := self.text / path).exists():
                            shutil.rmtree(text)
                            sync(text.parent)
                    self.db.execute("INSERT INTO gone SELECT item, number FROM version WHERE item=?", (k,))
                    self.db.execute("INSERT INTO gone VALUES (?, 0)", (k,))
                    for table in ("text", "cited", "version", "undo_item", "journal"):
                        self.db.execute(f"DELETE FROM {table} WHERE item=?", (k,))
                    self.db.execute("DELETE FROM item WHERE id=?", (k,))
            self.sweep(erase=True)
        return {}

    def sweep(self, erase=False):
        """Unlinks the versions whose rows the clean-up took out. After a cut the next start does it."""
        with self.turn:
            files = [self.versions / row["item"] / str(row["number"]) for row in self.db.execute("SELECT * FROM gone")]
        if not files:
            return
        for file in files:
            file.unlink(missing_ok=True)
        for folder in {file.parent for file in files if file.parent.exists()}:
            if any(folder.iterdir()):
                sync(folder)
            else:
                folder.rmdir()
        sync(self.versions)
        with self.turn:
            if erase:
                self.file.with_name("dump").unlink(missing_ok=True)
                sync(self.file.parent)
                self.db.execute("VACUUM")
                if self.db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0]:
                    raise sqlite3.OperationalError
            self.db.execute("DELETE FROM gone")

    def finish(self, plan):
        with self.together():
            for sql, values in plan["rows"]:
                self.db.execute(sql, values)
            self.db.execute("DELETE FROM pending")
        if plan["opens"]:
            for top in (self.files / plan["opens"], self.text / plan["opens"]):
                if top.exists():
                    self.directory(top, None)
        self.news.set()

    # Undoing many changes of one person

    def undo(self, caller, since=None, number=None):
        """Takes back what this person changed since a moment, or what one earlier run changed, and nothing else.

        The first call fixes what that is. Each call makes a stretch of the changes; the same call again
        goes on, and says the same once all is done.
        """
        with self.change(caller) as change:
            run = self.run(change, since, number)
        caller, done, every = caller._replace(op=run["op"]), 0, False
        while not run["finished"] and done < STRETCH:
            with self.turn:
                before = self.newest(run["op"])
                targets = self.db.execute(TARGETS, (run["id"], every)).fetchall()
            reached, blocked, stopped = [], [], None
            for target in targets:
                try:
                    with self.held(caller):
                        if self.fresh(run)["finished"]:
                            break  # by the same call, sent twice
                        while self.step(caller, run, target, every):
                            done += 1
                    reached.append(("", run["id"], target["item"]))
                except Refused as refused:
                    if refused.code in ("full", "who"):
                        stopped = refused
                        break
                    blocked.append((refused.code, run["id"], target["item"]))
                if done >= STRETCH:
                    break
            with self.turn:
                still = not stopped and self.newest(run["op"]) == before
                if not self.fresh(run)["finished"]:
                    with self.together():
                        self.db.executemany(RESULT, reached + (blocked if still and every else []))
                        if still and every:
                            last = self.db.execute("SELECT time FROM journal ORDER BY number DESC").fetchone()
                            end = max(run["time"], just_after(last["time"])) if last else run["time"]
                            self.db.execute("UPDATE undo SET finished = ? WHERE id = ?", (end, run["id"]))
                run = self.fresh(run)
            if stopped:
                result = self.result(run)
                if stopped.code == "full" and result["finished"]:
                    return result  # by the same call, sent twice
                raise Refused(stopped.code, left=result["left"])
            # The last round looks at every target again: what was at its state may have left it, as when
            # a folder came back from the trash with a new file in it.
            every = still
        return self.result(run)

    def undone(self, caller, number):
        """How far this person's run with that number is."""
        find = "SELECT * FROM undo WHERE id = ? AND actor = ?"
        run = self.db.execute(find, (number, f"person:{caller.number}")).fetchone()
        if not run:
            raise Refused("run")
        return self.result(run)

    def newest(self, op):
        return self.db.execute("SELECT max(number) FROM journal WHERE op = ?", (op,)).fetchone()[0]

    def fresh(self, run):
        return self.db.execute("SELECT * FROM undo WHERE id = ?", (run["id"],)).fetchone()

    def run(self, change, since, number):
        """The run of this person and this moment, or the one that takes back an earlier one; new or begun before.

        Everything after its bound is not part of it. One that finds nothing to take back is kept, too: sent
        again, it must not find what was changed in the meantime.
        """
        takes = None
        if number:
            taken = self.db.execute(
                "SELECT * FROM undo WHERE id = ? AND actor = ? AND finished IS NOT NULL", (number, change.actor)
            ).fetchone()
            if not taken:
                raise Refused("run")
            start, takes, since = taken["time"], taken["op"], None
        else:
            try:
                start = datetime.fromisoformat(since)
                if not start.tzinfo:
                    raise ValueError
                start = since = moment(start)
            except (ValueError, OverflowError):
                raise Refused("time") from None
        find = "SELECT * FROM undo WHERE actor = ? AND since = ? OR takes = ?"
        run = self.db.execute(find, (change.actor, since, takes)).fetchone()
        if run:
            return run
        if start < days_ago(DAYS) or since and since > change.time:
            raise Refused("run" if takes else "time")
        what, values = ("op = ?", (takes,)) if takes else ("actor = ? AND time >= ?", (change.actor, since))
        with self.room(0, 0, HALF), self.together():
            key = self.db.execute(
                "INSERT INTO undo (actor, since, takes, bound, time, op)"
                " VALUES (?, ?, ?, (SELECT coalesce(max(number), 0) FROM journal), ?, ?)",
                (change.actor, since, takes, change.time, secrets.token_hex(16)),
            ).lastrowid
            # The state before is what the first of these rows says was there.
            self.db.execute(
                "INSERT INTO undo_item (run, item, first, was, parent, version, path)"
                " SELECT ?, item, number, CASE WHEN action = 'untrash' THEN 'trash'"
                " WHEN old_path IS NOT NULL THEN 'live' ELSE 'none' END,"
                " old_parent, old_version, coalesce(old_path, new_path) FROM journal WHERE number IN"
                f" (SELECT min(number) FROM journal WHERE {what} GROUP BY item)",
                (key, *values),
            )
        return self.db.execute(find, (change.actor, since, takes)).fetchone()

    def result(self, run):
        with self.turn:
            run = self.fresh(run)
            rows = self.db.execute(
                "SELECT undo_item.*, old_item FROM undo_item JOIN journal ON number = first WHERE run = ? ORDER BY path",
                (run["id"],),
            ).fetchall()
        paired = {row["old_item"] for row in rows if row["result"]}
        return {
            "run": run["id"], "finished": run["finished"],
            "left": sum(row["result"] is None for row in rows),
            "undone": sum(row["result"] == "" for row in rows),
            "skipped": [{"path": row["path"], "code": row["result"]} for row in rows
                        if row["result"] and row["item"] not in paired],
        }

    def deleted(self, run, first, folders):
        """How each of these that is in the trash went there: before that row, by the run, by what it takes back."""
        return [
            self.db.execute(
                f"SELECT number < ? AS before, journal.op = undo.op AS again, {MINE} AS mine"
                " FROM journal JOIN undo ON undo.id = ? WHERE item = ? AND action = 'delete' ORDER BY number DESC",
                (first, run["id"], one["id"]),
            ).fetchone()
            for one in folders
            if one["trashed"]
        ]

    def step(self, caller, run, target, last):
        """One whole change towards the state before. False when it is reached; refused when something is in the way."""
        self.settle()
        item, was, first = self.item(target["item"]), target["was"], target["first"]
        if not item or not self.is_open(item["unit"]):
            raise Refused("missing")
        name, live, lay = target["path"].rpartition("/")[2], self.is_live(item), was == "trash"
        old = None if item["folder"] or not target["version"] else self.version(item, target["version"])
        same = not old or old["sha256"] == self.version(item, item["version"])["sha256"]
        parent = self.item(target["parent"])
        folders = [*self.above(parent), parent] if parent else []
        above = self.deleted(run, first, folders)
        # What lay in the trash goes back to its place there, unless that lies in the trash itself: then where it is.
        placed = (item["parent"], item["name"]) == (target["parent"], name) or lay and bool(above)
        if self.db.execute(OTHERS + "= ?", (run["id"], first, item["id"])).fetchone():
            raise Refused("changed")
        if was == "none":
            # Follow every move back to the original, even through copies already in the trash.
            original = self.db.execute(
                "SELECT undo_item.* FROM undo_item JOIN journal ON old_item = undo_item.item"
                " WHERE number = ? AND run = ?", (first, run["id"]),
            ).fetchone()
            if original and self.step(caller, run, original, last):
                return True
            if not live:
                return False
        elif placed and same and bool(item["trashed"]) == lay and (lay or all(row["again"] for row in above)):
            return False
        if item["folder"] and not (was == "live" and placed) and self.db.execute(
            INSIDE + OTHERS + "IN inside", (item["id"], run["id"], first)
        ).fetchone():
            raise Refused("changed")
        if was == "none" and self.db.execute(
            "SELECT 1 FROM item WHERE parent = ? AND trashed IS NULL", (item["id"],)
        ).fetchone():
            raise Refused("filled")
        # What this person put into it and what cannot leave yet would go to the trash with it. It also waits for
        # what has to return into it, until a round changes nothing.
        if lay and self.db.execute(
            INSIDE + "SELECT 1 FROM undo_item WHERE run = ? AND item <> ? AND was = 'live' AND result IS NULL"
            " AND (item IN inside OR NOT ? AND parent IN inside)",
            (item["id"], run["id"], item["id"], last),
        ).fetchone():
            raise Refused("filled")
        if was != "none" and target["parent"] != ROOT and not parent:
            raise Refused("gone")
        with self.staging() as (stage, tree), self.change(caller) as change:
            # Also what goes back to the trash is changed outside it, where a person would get it back.
            if was != "none" and (not live or not placed):
                around = self.deleted(run, first, self.above(item))
                if above and not lay or not all(row["before"] or row["mine"] or row["again"] for row in around):
                    raise Refused("gone")
                self.relocate(change, stage, tree, item, names.check(nearest(folders, name), bool(item["folder"])))
            elif not same:
                self.bring_back(change, stage, tree, item, old)
            else:
                with self.room(0, 2, HALF):
                    self.discard(change, stage, item)
        return True

    # Copies

    def put(self, stage, parts, unit, text=None, opening=None):
        """Puts copies in their place, by one rename: this text, or what lies in the stage.

        That is one text, or a folder with all its copies. A folder that is there stays: a program that
        holds it open sees the new copy too.
        """
        new, whole = stage / "text.txt", stage / "copies"
        if text:
            new.write_text(text, encoding="utf-8")
        elif not new.exists() and not whole.exists():
            return  # nothing in it needs a copy
        have = 0
        while have < len(parts) and self.text.joinpath(*parts[: have + 1]).is_dir():
            have += 1
        # As in files/: a new top folder opens once its rights row is written.
        who = None if opening else self.grant(unit)
        if new.exists():
            new.chmod(0o640)
            if have == len(parts):
                os.rename(new, self.text.joinpath(*parts, "text.txt"))
                return
            whole.mkdir()
            self.directory(whole, who)
            os.rename(new, whole / "text.txt")
        folder = stage / "copy"
        folder.mkdir()
        for number, name in enumerate(parts[have:-1], have):
            folder = folder / name
            folder.mkdir()
            self.directory(folder, [] if opening and not number else who)
        os.rename(whole, folder / parts[-1])
        os.rename(stage / "copy" / parts[have], self.text.joinpath(*parts[: have + 1]))

    def compare(self):
        """Makes the copies what the database says; what is missing or of another version is read again."""
        # First out with all that is not theirs: it may stand where a copy or a folder goes.
        wanted = {f"{item['path']}/text.txt" for item in self.db.execute(COPIED) if copies.first_state(item["name"])}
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
        del wanted, folders
        rows, wrong = [], []
        for item in self.db.execute(COPIED):
            state = copies.first_state(item["name"])
            if not state:
                continue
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
                wrong.append((item["path"], item["unit"], copies.short(head, state)))
        # The rows first: a file that waits is read, whatever its copy says.
        with self.together():
            self.db.executemany(QUEUE, rows)
        for path, unit, text in wrong:
            with self.staging() as (stage, _):
                self.put(stage, path.split("/"), unit, text)
        if rows:
            self.news.set()

    def waiting(self):
        """The newest file that waits for its copy: its row, its path and the open file; or None."""
        with self.turn:
            row = self.db.execute(
                "SELECT text.*, sha256, time FROM text"
                " JOIN version ON version.item = text.item AND number = text.version"
                " WHERE state = 'waiting' ORDER BY text.rowid DESC LIMIT 1"
            ).fetchone()
            return row and (
                row, self.place_of(self.item(row["item"])),
                open(self.versions / row["item"] / str(row["version"]), "rb"),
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
        with self.held():
            self.settle()
            if not self.db.execute(
                "SELECT 1 FROM text WHERE item = ? AND version = ? AND state = 'waiting'", (row["item"], row["version"])
            ).fetchone() or self.place_of(self.item(row["item"])) != path:
                return
            parts = path.split("/")
            self.put(stage, parts, self.item(row["item"])["unit"])
            sync(self.text.joinpath(*parts))
            self.db.execute("UPDATE text SET state = ? WHERE item = ?", (state, row["item"]))
