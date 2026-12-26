"""The folder on disk: saves, versions, trash, journal, rights, removal and a kill at every step."""
import fcntl
import hashlib
import io
import itertools
import json
import os
import random
import re
import shutil
import sqlite3
import sys
import subprocess
import tempfile
import threading
import time
import unittest
from contextlib import contextmanager, suppress
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import clean
import copies
import store as module
from names import Refused
from store import Caller, People, Store

ANNA, MAX = Caller(1, "a1", "op-anna", "thr_a"), Caller(2, "m1", "op-max", None)
STEPS = ("chmod", "fchmod", "fsync", "link", "mkdir", "rename", "rmdir", "unlink", "setxattr")
WRITES = re.compile("INSERT|UPDATE|DELETE|REPLACE|VACUUM|wal_checkpoint")


def write_people(folder, **anna):
    people = {
        "1": {"name": "Anna", "state": "active", "since": "a1"} | anna,
        "2": {"name": "Max", "state": "active", "since": "m1"},
    }
    new = Path(folder, "names.new")
    new.write_text(json.dumps(people))
    new.replace(Path(folder, "names.json"))


def on_disk(store):
    """What a person sees: every path with its contents."""
    return {
        str(path.relative_to(store.files)): None if path.is_dir() else path.read_bytes()
        for path in store.files.rglob("*")
    }


def in_database(store, parent="root", above=""):
    found = {}
    for item in store.db.execute("SELECT * FROM item WHERE parent = ? AND trashed IS NULL", (parent,)):
        path = above + item["name"]
        if item["folder"]:
            found |= {path: None, **in_database(store, item["id"], path + "/")}
        else:
            found[path] = (store.versions / item["id"] / str(item["version"])).read_bytes()
    return found


def journal(store):
    return [dict(row) for row in store.db.execute("SELECT * FROM journal ORDER BY number")]


class Base(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix="1ma-team-"))
        self.addCleanup(shutil.rmtree, self.folder)

    def make(self, name="company", **limits):
        root, people = self.folder / name, self.folder / "people"
        root.mkdir(exist_ok=True)
        people.mkdir(exist_ok=True)
        (people / "lock").touch()
        if not (people / "names.json").exists():
            write_people(people)
        if not (people / "rights.json").exists():
            (people / "rights.json").write_text("{}")
        store = Store(root, People(people), **{"spare_bytes": 0, "spare_files": 0} | limits)
        self.addCleanup(store.db.close)
        return store

    def save(self, store, path, data=b"one", start=None, caller=ANNA):
        return store.save(caller, path, io.BytesIO(data), len(data), start)

    def fill(self, store):
        """Reads every file that waits, as copies.one does. The text is the file's own bytes."""
        while job := store.waiting():
            row, path, document = job
            head = copies.headline(row["item"], row["version"], row["sha256"], row["time"])
            with document, store.staging() as (stage, _):
                (stage / "text.txt").write_text(f"{head}\n{document.read().decode()}\n")
                store.publish(row, path, "ready", stage)

    def refused(self, code, call, *args, **more):
        with self.assertRaises(Refused) as caught:
            call(*args, **more)
        self.assertEqual(caught.exception.code, code)
        return caught.exception.facts

    def agree(self, store):
        """The tree, the versions on disk and the database say the same, and nothing is left over."""
        self.assertEqual(on_disk(store), in_database(store))
        kept = {}
        for path in store.versions.glob("*/*"):
            data = path.read_bytes()
            kept[path.parent.name, int(path.name)] = (hashlib.sha256(data).hexdigest(), len(data))
        rows = store.db.execute("SELECT * FROM version").fetchall()
        self.assertEqual(kept, {(r["item"], r["number"]): (r["sha256"], r["size"]) for r in rows})
        self.assertEqual([p.name for p in store.versions.iterdir() if not any(p.iterdir())], [])
        self.assertEqual(list(store.incoming.iterdir()), [])
        self.assertIsNone(store.db.execute("SELECT 1 FROM pending").fetchone())
        # Every document has a row and a copy that says what the row says; nothing else has.
        want = [item for item in store.db.execute(module.COPIED) if copies.first_state(item["name"])]
        self.assertEqual({r["item"] for r in store.db.execute("SELECT item FROM text")}, {i["id"] for i in want})
        places = {store.text}
        for item in want:
            head = copies.headline(item["id"], item["version"], item["sha256"], item["time"])
            data = (store.versions / item["id"] / str(item["version"])).read_bytes().decode()
            text = f"{head}\n{data}\n" if item["state"] == "ready" else copies.short(head, item["state"])
            copy = store.text / item["path"] / "text.txt"
            self.assertEqual((copy.read_text(), item["copied"]), (text, item["version"]), item["path"])
            places |= {copy, *copy.parents[: len(item["path"].split("/"))]}
        there = {store.text, *store.text.rglob("*")}
        self.assertLessEqual(places, there)
        # A folder whose last document left may still have its own here, empty.
        self.assertLessEqual({str(p.relative_to(store.text)) for p in there - places}, {k for k, v in on_disk(store).items() if v is None})

    def now(self):
        time.sleep(0.002)
        return module.moment(module.datetime.now(module.timezone.utc))

    def dies(self, step, work):
        """Runs `work` in a child that stops at `step`, counted from `arm()`. True when it died, False when it got through."""
        child = os.fork()
        if not child:
            code = 1
            try:
                left, armed = [step], []

                def count():
                    if armed:
                        left[0] -= 1
                        if not left[0]:
                            os._exit(9)

                def counted(real):
                    def call(*args, **more):
                        count()
                        return real(*args, **more)
                    return call

                class Counting(sqlite3.Connection):
                    def execute(self, sql, *args):
                        if sql == "COMMIT" or WRITES.search(sql) and not self.in_transaction:
                            count()
                        return super().execute(sql, *args)

                    def executemany(self, *args):
                        if not self.in_transaction:
                            count()
                        return super().executemany(*args)

                for name in STEPS:
                    setattr(os, name, counted(getattr(os, name)))
                module.RENAME = counted(module.RENAME)
                connect = sqlite3.connect
                module.sqlite3.connect = lambda *a, **m: connect(*a, factory=Counting, **m)
                work(lambda: armed.append(1))
                code = 0
            finally:
                os._exit(code)
        code = os.waitstatus_to_exitcode(os.waitpid(child, 0)[1])
        self.assertIn(code, (0, 9))
        return code == 9


class Snapshot(Base):
    def test_erase(self):
        store = self.make("start")
        self.save(store, "keep.pdf", b"unchanged")
        version = self.save(store, "forget.pdf", b"secret")
        keep, key = [store.find(name)["id"] for name in ("keep.pdf", "forget.pdf")]
        order = {k: store.preview(k)["token"] for k in (keep, key)}
        self.save(store, "forget.pdf", b"second", version)
        self.refused("changed", store.erase, order)
        self.assertEqual(len(on_disk(store)), 2)
        self.fill(store)
        order = {key: store.preview(key)["token"]}
        store.db.execute("INSERT INTO cited VALUES (?,1)", (key,))
        store.copy()
        store.db.close()

        for step in itertools.count(1):
            name = str(step)
            root = shutil.copytree(store.file.parent, self.folder / name)
            died = self.dies(step, lambda arm: (arm(), self.make(name).erase(order)))
            back = self.make(name)
            if key not in json.loads((root / "erased.json").read_text()):
                back.erase(order)
            for _ in range(2):
                self.agree(back)
                self.assertEqual(on_disk(back), {"keep.pdf": b"unchanged"})
                for p in root.rglob("*"):
                    self.assertNotRegex(bytes(p) + (p.read_bytes() if p.is_file() else b""), b"forget|secret|second")
                back.erase(order)
            back.db.close()
            if not died:
                break

    def test_one_moment(self):
        store = self.make()
        start = self.save(store, "file.txt")
        key = store.find("file.txt")["id"]
        with open(store.file.with_name("copying")) as lock:
            fcntl.flock(lock, fcntl.LOCK_SH)
            class Reader(sqlite3.Connection):
                def backup(reader, target, **kwargs):
                    fcntl.flock(lock, fcntl.LOCK_UN)
                    with self.assertRaises(BlockingIOError):
                        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    self.refused("busy", store.erase, {key: store.preview(key)["token"]})
                    self.save(store, "file.txt", b"after", start)
                    super().backup(target, **kwargs)

            with Reader(store.file) as view, patch.object(store, "beside", return_value=view):
                store.copy()
            view.close()
        with sqlite3.connect(store.file.with_name("dump")) as dump:
            self.assertEqual(dump.execute("SELECT number FROM version").fetchall(), [(1,)])
        dump.close()
        order = {key: store.preview(key)["token"]}
        store.db.execute("PRAGMA busy_timeout=1")
        with store.beside() as view, self.assertRaises(sqlite3.OperationalError):
            view.execute("BEGIN")
            view.execute("SELECT * FROM item").fetchone()
            store.erase(order)
        store.sweep()
        store.erase(order)
        self.assertFalse(store.file.with_name("dump").exists())
        for file in store.file.parent.glob("journal.sqlite*"):
            self.assertNotIn(b"file.txt", file.read_bytes())

    def test_bad_copy(self):
        for fault in ("missing journal", "empty journal", "missing version", "changed version"):
            with self.subTest(fault):
                store = self.make(fault)
                for name in ("one", "two"):
                    self.save(store, name)
                file = store.versions / store.find("one")["id"] / "1"
                store.db.close()
                mark = store.file.with_name("restoring")
                mark.touch()
                bad = store.file if "journal" in fault else file
                if "missing" in fault:
                    bad.unlink()
                else:
                    bad.write_bytes(b"" if bad == store.file else b"two")
                before = list(store.versions.glob("*/*"))
                with self.assertRaises((sqlite3.Error, SystemExit)):
                    self.make(fault)
                self.assertEqual(list(store.versions.glob("*/*")), before)
                self.assertTrue(mark.exists())
                self.assertEqual(bad.exists(), "missing" not in fault)

    def test_rebuild_at_every_step(self):
        store = self.make("start")
        self.save(store, "A/one.pdf")
        store.make_folder(ANNA, "A/empty")
        first = self.save(store, "two.txt")
        store.copy()
        stale = self.save(store, "two.txt", b"new", first)
        store.delete(ANNA, "A")
        store.db.close()
        store.file.with_name("dump").replace(store.file)
        store.file.with_name("restoring").touch()
        for step in itertools.count(1):
            name = str(step)
            subprocess.run(["cp", "-a", store.file.parent, self.folder / name], check=True)
            died = self.dies(step, lambda arm: (arm(), self.make(name)))
            back = self.make(name)
            self.agree(back)
            self.assertFalse(back.file.with_name("restoring").exists())
            self.assertTrue((back.files / "A/empty").is_dir())
            current = self.save(back, "two.txt", b"other", first)
            self.refused("exists", self.save, back, "two.txt", b"last", stale)
            self.refused("missing", back.restore, ANNA, "two.txt", stale, current)
            back.db.close()
            if not died:
                break


class Saves(Base):
    def test_a_colleague_sees_who_saved_it(self):
        store = self.make()
        first = self.save(store, "Price.xlsx")
        self.save(store, "Price.xlsx", b"three", first, MAX)
        [row] = store.list()["items"]
        self.assertEqual((row["name"], row["size"], row["who"]), ("Price.xlsx", 5, "Max"))
        self.assertRegex(row["time"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}\+00:00$")
        file, label = store.read("Price.xlsx")
        with file:
            self.assertEqual((file.read(), label), (b"three", row["version"]))
        self.agree(store)

    def test_an_old_version_is_refused(self):
        store = self.make()
        first = self.save(store, "a.txt")
        second = self.save(store, "a.txt", b"two", first, MAX)
        for start in (None, first, "9-zz"):
            facts = self.refused("exists", self.save, store, "a.txt", b"lost", start)
            self.assertEqual((facts["version"], facts["who"]), (second, "Max"))
        store.delete(ANNA, "a.txt")
        self.refused("missing", self.save, store, "a.txt", b"x", second)
        self.assertEqual(on_disk(store), {})
        again = self.save(store, "a.txt", b"new")
        self.assertNotEqual(again, first)
        self.refused("exists", self.save, store, "a.txt", b"x", first)
        self.agree(store)

    def test_saved_in_between(self):
        """The version is compared again after the bytes have arrived."""
        store = self.make()
        first = self.save(store, "a.txt")

        class Slow(io.BytesIO):
            def read(stream, size=-1):
                if not stream.tell():
                    self.save(store, "a.txt", b"max", first, MAX)
                return super().read(size)

        self.refused("exists", store.save, ANNA, "a.txt", Slow(b"anna"), 4, first)
        self.assertEqual(on_disk(store), {"a.txt": b"max"})
        self.agree(store)

    def test_two_at_once_from_one_version(self):
        """The second is let go while the first is being published, and is refused, not lost."""
        store = self.make()
        first, second = self.save(store, "a.txt"), []
        real = os.link

        def other():
            try:
                second.append(self.save(store, "a.txt", b"max", first, MAX))
            except Exception as error:
                second.append(getattr(error, "code", error))

        def link(*args):
            thread = threading.Thread(target=other)
            thread.start()
            thread.join(1)
            running.append(thread)
            return real(*args)

        running = []
        with patch.object(module.os, "link", link):
            self.save(store, "a.txt", b"anna", first)
        for thread in running:
            thread.join()
        self.assertEqual((second, on_disk(store)), (["exists"], {"a.txt": b"anna"}))
        self.agree(store)

    def test_a_read_during_a_publication(self):
        store = self.make()
        first, seen = self.save(store, "a.txt"), []

        def read():
            file, version = store.read("a.txt")
            with file:
                seen.append((version, file.read()))

        def rename(*args):
            thread = threading.Thread(target=read)
            thread.start()
            thread.join(0.2)
            running.append(thread)
            return real(*args)

        running, real = [], os.rename
        with patch.object(module.os, "rename", rename):
            second = self.save(store, "a.txt", b"two", first)
        for thread in running:
            thread.join()
        self.assertEqual(len(seen), 2)
        self.assertLessEqual(set(seen), {(first, b"one"), (second, b"two")})

    def test_long_lists_come_in_pages(self):
        store = self.make()
        for name in ("b.txt", "a.txt", "Z/x.txt", "Y/x.txt", "c.txt"):
            self.save(store, name)
        with patch.object(module, "PAGE", 2):
            found, after = [], None
            while True:
                page = store.list("", after)
                self.assertLessEqual(len(page["items"]), 2)
                found += [item["name"] for item in page["items"]]
                after = page["next"]
                if not after:
                    break
        self.assertEqual(found, ["Y", "Z", "a.txt", "b.txt", "c.txt"])

    def test_names_taken(self):
        store = self.make()
        self.save(store, "Contracts/Farm.docx")
        for path in ("contracts/new.docx", "Contracts/FARM.docx", "Contracts/Farm.docx/x.txt", "Contracts"):
            self.refused("taken", self.save, store, path)
        for path in ("Contracts", "CONTRACTS", "Contracts/farm.docx"):
            self.refused("taken", store.make_folder, ANNA, path)
        self.refused("missing", store.read, "contracts/farm.docx")
        self.agree(store)

    def test_sizes(self):
        store = self.make(limit=5)
        self.save(store, "a.txt", b"12345")
        self.refused("size", self.save, store, "b.txt", b"123456")
        self.refused("cut", store.save, ANNA, "c.txt", io.BytesIO(b"12"), 4)
        self.assertEqual(list(on_disk(store)), ["a.txt"])
        self.agree(store)

    def test_modes(self):
        store = self.make()
        self.save(store, "A/B/c.docx")
        self.save(store, "A/B/c.txt")
        self.fill(store)
        for top, dirs in ((store.files, 3), (store.text, 4)):
            modes = [oct(p.stat().st_mode & 0o777) for p in [top, *top.rglob("*")]]
            self.assertEqual(sorted(modes), ["0o640"] * (len(modes) - dirs) + ["0o750"] * dirs)
        self.assertEqual(oct(store.versions.stat().st_mode & 0o777), "0o700")

    def test_full(self):
        store = self.make()
        first = self.save(store, "a.txt")
        self.save(store, "Other/b.txt")
        store.spare_bytes = 1 << 62
        self.refused("full", self.save, store, "a.txt", b"two", first)
        self.refused("full", store.make_folder, ANNA, "New")
        store.delete(MAX, "Other")
        store.spare_bytes, store.spare_files = 0, 1 << 62
        self.refused("full", self.save, store, "b.txt")
        self.assertEqual(on_disk(store), {"a.txt": b"one"})
        store.delete(ANNA, "a.txt")
        self.assertEqual(store.db.execute("SELECT count(*) FROM version").fetchone()[0], 2)
        self.agree(store)

    def test_uploads_on_their_way_count(self):
        store, codes = self.make(), []
        left = os.statvfs(store.files)

        class Slow(io.BytesIO):
            def read(stream, size=-1):
                try:
                    self.save(store, "second.txt", b"x" * 600)
                except Refused as refused:
                    codes.append(refused.code)
                return super().read(size)

        # Room for one of the two; the tests around this one may use the disk too.
        fixed = os.statvfs_result((*left[:3], 10**6, 10**6, *left[5:]))
        with patch.object(module.os, "statvfs", return_value=fixed):
            store.spare_bytes = fixed.f_bavail * fixed.f_frsize - (module.places(["a"]) << 12) - 1000
            store.save(ANNA, "first.txt", Slow(b"x" * 600), 600)
            self.assertEqual((codes, store.coming), (["full"], [0, 0]))
            self.save(store, "second.txt", b"x" * 600)

    def test_the_disk_fills_up_on_the_way(self):
        for step in ("link", "rename", "fsync"):
            store = self.make(step)
            first = self.save(store, "a.docx")
            self.fill(store)
            with patch.object(module.os, step, side_effect=OSError(28, "full")):
                self.refused("full", self.save, store, "a.docx", b"two", first)
            self.assertTrue(store.tight.is_set())
            self.assertEqual(on_disk(store), {"a.docx": b"one"})
            self.agree(store)

    def test_an_undo_that_fails_is_done_again(self):
        store = self.make()
        first = self.save(store, "a.docx")
        self.fill(store)
        full = OSError(28, "full")
        with patch.object(module.os, "link", side_effect=full), patch.object(store, "compare", side_effect=full):
            self.refused("full", self.save, store, "a.docx", b"two", first)
        store.make_folder(MAX, "New")
        self.assertEqual(on_disk(store), {"a.docx": b"one", "New": None})
        self.agree(store)

    def test_a_copy_that_fails_behind_its_file(self):
        """The file is at its new place, so the move counts, and its copy follows."""
        store = self.make()
        self.save(store, "a.docx")
        self.fill(store)
        put, times = store.put, itertools.count()

        def fails_once(*args):
            if not next(times):
                raise OSError(28, "full")
            put(*args)

        with patch.object(store, "put", fails_once):
            store.move(ANNA, "a.docx", "b.docx")
        self.assertEqual(on_disk(store), {"b.docx": b"one"})
        self.agree(store)


class Back(Base):
    """One thing at a time: an earlier version, another place, back from the trash."""

    def test_an_earlier_version(self):
        store = self.make()
        first = self.save(store, "A/a.docx")
        second = self.save(store, "A/a.docx", b"three", first, MAX)
        self.fill(store)
        rows = store.versions_of("A/a.docx")["versions"]
        self.assertEqual([(r["version"], r["size"], r["who"]) for r in rows], [(second, 5, "Max"), (first, 3, "Anna")])
        for start in (None, first):
            facts = self.refused("exists", store.restore, ANNA, "A/a.docx", first, start)
            self.assertEqual((facts["version"], facts["who"]), (second, "Max"))
        other = self.save(store, "b.docx")
        for path, version, start in (("A/a.docx", other, second), ("A/a.docx", "", second), ("A", first, None), ("c", first, None)):
            self.refused("missing", store.restore, ANNA, path, version, start)
        third = store.restore(ANNA, "A/a.docx", first, second)
        self.assertEqual(on_disk(store)["A/a.docx"], b"one")
        self.assertEqual([r["version"] for r in store.versions_of("A/a.docx")["versions"]], [third, second, first])
        row = journal(store)[-1]
        self.assertEqual((row["action"], row["old_version"], row["new_version"], row["new_path"]), ("restore", 2, 3, "A/a.docx"))
        self.agree(store)
        # The same content is no change.
        self.assertEqual(store.restore(ANNA, "A/a.docx", first, third), third)
        self.assertEqual(len(journal(store)), row["number"])

    def test_another_name_or_place(self):
        store = self.make()
        first = self.save(store, "A/a.docx")
        second = self.save(store, "A/a.docx", b"two", first)
        self.save(store, "A/B/c.docx")
        self.save(store, "C/c.docx", b"other")
        self.fill(store)
        ids = {i["name"]: i["id"] for i in store.db.execute("SELECT * FROM item WHERE name IN ('a.docx', 'B')")}
        store.move(ANNA, "A/a.docx", "New/er/b.docx", second)
        self.assertEqual([r["version"] for r in store.versions_of("New/er/b.docx")["versions"]], [second, first])
        store.move(ANNA, "A/B", "C/D")
        self.assertEqual(on_disk(store), {"A": None, "C": None, "C/D": None, "C/D/c.docx": b"one", "C/c.docx": b"other",
                                          "New": None, "New/er": None, "New/er/b.docx": b"two"})
        self.assertEqual(self.ids(store, "New/er/b.docx", "C/D"), [ids["a.docx"], ids["B"]])
        # Nothing is read again.
        self.assertIsNone(store.waiting())
        self.agree(store)
        rows = [(r["action"], r["item"], r["old_path"], r["new_path"], r["old_parent"]) for r in journal(store)[-2:]]
        [top] = self.ids(store, "A")
        self.assertEqual(rows, [("move", ids["a.docx"], "A/a.docx", "New/er/b.docx", top), ("move", ids["B"], "A/B", "C/D", top)])

    def ids(self, store, *paths):
        return [store.find(path)["id"] for path in paths]

    def test_where_nothing_can_go(self):
        store = self.make()
        for path in ("A/B/c.txt", "A/d.txt", "e.txt"):
            self.save(store, path)
        before, rows = on_disk(store), len(journal(store))
        for path, to, code in (
            ("A", "A/B/A", "name"), ("A", "A/x", "name"), ("A/B", "a", "taken"), ("e.txt", "A/d.txt", "taken"),
            ("e.txt", "A/D.TXT", "taken"), ("e.txt", "a/x.txt", "taken"), ("e.txt", "A/d.txt/x.txt", "taken"),
            ("e.txt", "e.exe", "type"), ("e.txt", "e.zip", "archive"), ("e.txt", "A/~$e.docx", "skipped"), ("A", "Knowledge", "name"),
            ("e.txt", "x" * 121, "name"), ("none.txt", "x.txt", "missing"), ("a", "B", "missing"),
            ("e.txt", "New/x\n/e.txt", "name"),
        ):
            with self.subTest(f"{path} to {to}"):
                self.refused(code, store.move, ANNA, path, to)
        self.assertEqual((on_disk(store), len(journal(store))), (before, rows))
        # A path inside would be too long.
        deep = "/".join(["x" * 100] * 3)
        store.make_folder(ANNA, deep)
        self.save(store, "A/B/" + "y" * 100 + ".txt")
        self.refused("name", store.move, ANNA, "A/B", f"{deep}/B")
        store.move(ANNA, "A/d.txt", f"{deep}/d.txt")
        # Where it is already.
        rows = len(journal(store))
        store.move(ANNA, "A/B", "A/B")
        self.assertEqual(len(journal(store)), rows)
        self.agree(store)

    def test_what_the_person_saw_is_moved(self):
        store = self.make()
        first = self.save(store, "A/a.txt")
        folder = store.list()["items"][0]["version"]
        second = self.save(store, "A/a.txt", b"two", first, MAX)
        facts = self.refused("exists", store.move, ANNA, "A/a.txt", "b.txt", first)
        self.assertEqual((facts["version"], facts["who"]), (second, "Max"))
        store.delete(MAX, "A")
        store.make_folder(MAX, "A")
        self.assertEqual(self.refused("exists", store.move, ANNA, "A", "B", folder), {"version": store.list()["items"][0]["version"]})
        store.move(ANNA, "A", "B", store.list()["items"][0]["version"])
        self.assertEqual(on_disk(store), {"B": None})

    def test_only_other_letters(self):
        store = self.make()
        self.save(store, "Offers/plan.docx")
        self.fill(store)
        store.move(ANNA, "Offers/plan.docx", "Offers/Plan.docx")
        store.move(ANNA, "Offers", "OFFERS")
        self.assertEqual(on_disk(store), {"OFFERS": None, "OFFERS/Plan.docx": b"one"})
        self.agree(store)

    def test_a_folder_into_the_one_that_was_in_it(self):
        store = self.make()
        self.save(store, "A/B/c.docx")
        store.move(ANNA, "A/B", "B")
        store.move(ANNA, "A", "B/A")
        self.assertEqual(on_disk(store), {"B": None, "B/A": None, "B/c.docx": b"one"})
        self.agree(store)

    def test_to_the_top_and_back(self):
        """A new top folder is open to whom the one it leaves is open, with all that is in it."""
        store = self.make()
        self.save(store, "A/B/C/c.docx")
        self.save(store, "A/B/old.docx")
        store.delete(MAX, "A/B/old.docx")
        self.fill(store)
        [a, b] = self.ids(store, "A", "A/B")

        def units():
            inside = module.INSIDE + "SELECT DISTINCT unit FROM item WHERE id IN inside"
            return (
                [r[0] for r in store.db.execute(inside, (b,))], [r[0] for r in store.db.execute("SELECT DISTINCT unit FROM text")],
                {r["unit"]: r["who"] for r in store.db.execute("SELECT * FROM rights")},
            )

        for to, unit, rows in (("B", b, {"root", a, b}), ("A/B", a, {"root", a})):
            store.move(ANNA, "B" if to == "A/B" else "A/B", to)
            self.assertEqual(units(), ([unit], [unit], dict.fromkeys(rows, "everyone")))
            self.assertEqual(oct((store.files / to).stat().st_mode & 0o777), "0o750")
            self.assertEqual(self.save(store, f"{to}/{unit}.txt")[:2], "1-")
            self.agree(store)
        # A file at the top belongs to nobody's folder.
        store.move(ANNA, "A/B/C/c.docx", "c.docx")
        self.assertEqual(store.find("c.docx")["unit"], "root")
        # What leaves a closed folder stays closed. In 3a nobody can close one; a lost row does.
        key = store.db.execute("SELECT id FROM item WHERE name = 'old.docx'").fetchone()[0]
        store.db.execute("DELETE FROM rights WHERE unit = ?", (a,))
        self.refused("missing", store.move, ANNA, "A/B", "B")
        self.refused("missing", store.untrash, ANNA, key)
        self.assertEqual(store.trash()["items"], [])
        # Also when the folder itself is in the trash, and the way back would end at the top.
        store.db.execute("INSERT INTO rights VALUES (?, 'everyone')", (a,))
        store.delete(ANNA, "A")
        store.db.execute("DELETE FROM rights WHERE unit = ?", (a,))
        self.refused("missing", store.untrash, ANNA, key)
        self.refused("missing", store.untrash, ANNA, a)

    def test_last_deletion(self):
        store = self.make()
        self.save(store, "A/x.txt")
        key = store.delete(ANNA, "A/x.txt")
        self.assertEqual(store.untrash(MAX, key), "A/x.txt")
        store.move(MAX, "A", "B")
        self.assertEqual(store.delete(MAX, "B/x.txt"), key)
        store.move(ANNA, "B", "C")
        [row] = store.trash()["items"]
        self.assertEqual((row["item"], row["path"], row["who"]), (key, "B/x.txt", "Max"))

    def test_from_the_trash(self):
        store = self.make()
        first = self.save(store, "A/B/c.docx")
        second = self.save(store, "A/B/c.docx", b"two", first, MAX)
        self.save(store, "A/B/note.txt")
        self.save(store, "A/B/gone.txt")
        store.make_folder(ANNA, "A/B/Empty")
        self.fill(store)
        before = on_disk(store)
        del before["A/B/gone.txt"]
        store.delete(MAX, "A/B/gone.txt")
        store.delete(ANNA, "A/B")
        rows = store.trash()["items"]
        self.assertEqual([(r["name"], r["folder"], r["who"]) for r in rows], [("B", True, "Anna"), ("gone.txt", False, "Max")])
        with patch.object(module, "PAGE", 1):
            page = store.trash()
            self.assertEqual((page["items"], store.trash(page["next"])["items"]), (rows[:1], rows[1:]))
        self.assertEqual(store.untrash(ANNA, rows[0]["item"]), "A/B")
        self.assertEqual(on_disk(store), before)
        self.assertEqual([r["version"] for r in store.versions_of("A/B/c.docx")["versions"]], [second, first])
        self.assertEqual([r["name"] for r in store.trash()["items"]], ["gone.txt"])
        self.agree(store)
        self.refused("missing", store.untrash, ANNA, rows[0]["item"])
        # Its folder is gone: the nearest one above that is there.
        store.delete(MAX, "A/B")
        self.assertEqual(store.untrash(ANNA, rows[1]["item"]), "A/gone.txt")
        store.delete(MAX, "A/gone.txt")
        store.delete(MAX, "A")
        self.assertEqual(store.untrash(ANNA, rows[1]["item"]), "gone.txt")
        self.assertEqual(store.untrash(ANNA, rows[0]["item"]), "B")
        self.assertEqual(store.untrash(ANNA, self.trashed(store, "A")), "A")
        self.assertEqual(oct((store.files / "B").stat().st_mode & 0o777), "0o750")
        self.assertIn(rows[0]["item"], [r[0] for r in store.db.execute("SELECT unit FROM rights")])
        self.agree(store)

    def trashed(self, store, name):
        return next(row["item"] for row in store.trash()["items"] if row["name"] == name)

    def test_what_does_not_come_back(self):
        store = self.make()
        self.save(store, "a.txt")
        store.delete(ANNA, "a.txt")
        self.save(store, "A.txt", b"new")
        key = self.trashed(store, "a.txt")
        self.refused("taken", store.untrash, ANNA, key)
        store.delete(ANNA, "A.txt")
        for days, code in ((31, "missing"), (29, None)):
            store.db.execute("UPDATE item SET trashed = ? WHERE id = ?", (module.days_ago(days), key))
            self.assertEqual(key in [row["item"] for row in store.trash()["items"]], not code)
            if code:
                self.refused(code, store.untrash, ANNA, key)
            else:
                store.untrash(ANNA, key)
        self.refused("missing", store.untrash, ANNA, "no such id")
        self.assertEqual(on_disk(store), {"a.txt": b"one"})
        self.agree(store)


class Undo(Base):
    """What one person changed since a moment, and nothing of anybody else."""

    OTHER = ANNA._replace(op="op-anna-2", chat="thr_b")
    # Always the same histories, so what one of them finds comes back.
    SEEDS = range(550, 600)

    def undo(self, store, since=None, number=None):
        """As the command does it. One that never ends fails here."""
        steps, step, end = itertools.count(1), Store.step, time.monotonic() + 20
        store.db.set_progress_handler(lambda: time.monotonic() > end, 1 << 20)

        def bounded(*args):
            self.assertLess(next(steps), 5000)
            return step(*args)

        with patch.object(Store, "step", bounded):
            for _ in range(20):
                if (result := store.undo(ANNA, since, number))["finished"]:
                    break
        self.assertIsNotNone(result["finished"])
        self.agree(store)
        self.assertEqual(result["left"], 0)
        return result

    def goes_on(self, store):
        """A colleague can save, and the service can start."""
        self.save(store, "after.txt", b"after", caller=MAX)
        self.agree(store)
        store.db.close()
        self.agree(self.make(store.files.parent.name))

    def skipped(self, result):
        return {one["path"]: one["code"] for one in result["skipped"]}

    def replace(self, store, path, data, caller=ANNA):
        return self.save(store, path, data, module.label(store.find(path)), caller)

    def test_three_hundred_files(self):
        store = self.make()
        for number in range(300):
            self.save(store, f"In/{number}.txt", b"%d" % number, caller=MAX)
        self.save(store, "x.txt", b"x")
        self.save(store, "y.txt", b"y")
        before, since = on_disk(store), self.now()
        for number in range(300):
            store.move(ANNA, f"In/{number}.txt", f"Out/{number % 7}/{number}.txt")
            if number % 3 == 0:
                self.replace(store, f"Out/{number % 7}/{number}.txt", b"new")
        for path, to in (("x.txt", "z.txt"), ("y.txt", "x.txt"), ("z.txt", "y.txt")):
            store.move(ANNA, path, to)
        self.replace(store, "Out/5/5.txt", b"max", MAX)
        self.save(store, "In/6.txt", b"another", caller=MAX)
        rows = len(journal(store))
        first = store.undo(ANNA, since)
        # One more when the last file takes two; the order of files in one folder is that of their random ids.
        self.assertIsNone(first["finished"])
        self.assertIn(len(journal(store)) - rows, (module.STRETCH, module.STRETCH + 1))
        self.assertGreater(first["left"], 0)
        result = self.undo(store, since)
        self.assertEqual(self.skipped(result), {
            "In/5.txt": "changed", "In/6.txt": "taken", "x.txt": "taken", "y.txt": "taken",
            "Out": "changed", "Out/5": "changed", "Out/6": "filled",
        })
        want = before | {"x.txt": b"y", "y.txt": b"x", "In/6.txt": b"another", "Out": None, "Out/5": None, "Out/6": None,
                         "Out/5/5.txt": b"max", "Out/6/6.txt": b"new"}
        del want["In/5.txt"]
        self.assertEqual(on_disk(store), want)
        self.assertEqual(result["undone"], 298 + 5)
        # The same again changes nothing and says the same.
        rows = len(journal(store))
        self.assertEqual((self.undo(store, since), len(journal(store))), (result, rows))
        self.assertEqual({r["action"] for r in journal(store)[-300:]} & {"save", "folder"}, set())

    def test_a_call_ends_behind_a_whole_file(self):
        """Each of these takes two changes to go back. None is left half way when a call ends."""
        store = self.make()
        for name in "abcd":
            self.save(store, f"{name}.txt", b"old")
        before, since = on_disk(store), self.now()
        for name in "abcd":
            store.move(ANNA, f"{name}.txt", f"{name}-2.txt")
            self.replace(store, f"{name}-2.txt", b"new")
        after, rows = on_disk(store), len(journal(store))
        with patch.object(module, "STRETCH", 3):
            self.assertEqual(store.undo(ANNA, since)["left"], 2)
        self.assertEqual(len(journal(store)) - rows, 4)
        self.assertEqual([len(on_disk(store).items() & then.items()) for then in (before, after)], [2, 2])
        self.assertEqual(self.undo(store, since)["undone"], 4)
        self.assertEqual(on_disk(store), before)

    def test_back_and_back_again(self):
        """Every way a file or folder can have changed; then the undo itself is taken back."""
        store = self.make()
        for path in ("moved.txt", "both.docx", "Folder/in.docx", "gone.txt", "Gone/in.txt", "written.docx", "again.txt"):
            self.save(store, path, path.encode())
        store.delete(ANNA, "again.txt")
        third = store.restore(ANNA, "written.docx", self.first(store, "written.docx"), self.replace(store, "written.docx", b"2"))
        self.assertEqual(third[:2], "3-")
        before, since, versions = on_disk(store), self.now(), self.versions(store)
        store.move(ANNA, "moved.txt", "Folder/moved.txt")
        store.move(ANNA, "both.docx", "New/deep/both.pdf")
        self.replace(store, "New/deep/both.pdf", b"new")
        store.move(ANNA, "Folder", "New/Folder")
        self.replace(store, "New/Folder/in.docx", b"new")
        self.replace(store, "gone.txt", b"new")
        store.delete(ANNA, "gone.txt")
        self.replace(store, "Gone/in.txt", b"new")
        store.delete(ANNA, "Gone")
        for number in range(5):
            self.replace(store, "written.docx", b"%d" % number)
        key = store.trash()["items"][-1]["item"]
        self.assertEqual(store.untrash(ANNA, key), "again.txt")
        self.replace(store, "again.txt", b"new")
        store.make_folder(ANNA, "New/empty")
        after = on_disk(store)
        result = self.undo(store, since)
        self.assertEqual((result["skipped"], on_disk(store)), ([], before))
        self.assertEqual({k: v for k, v in self.versions(store).items() if k in versions}, versions)
        self.assertEqual(store.versions_of("written.docx")["versions"][0]["version"][:2], "9-")
        # What was in the trash is there again, as it was.
        self.assertEqual(store.untrash(MAX, key), "again.txt")
        self.assertEqual(on_disk(store)["again.txt"], b"again.txt")
        store.delete(MAX, "again.txt")
        self.fill(store)
        again = self.undo(store, number=result["run"])
        self.assertEqual((self.skipped(again), on_disk(store)), ({"again.txt": "changed"}, {k: v for k, v in after.items() if k != "again.txt"}))
        self.fill(store)
        self.agree(store)

    def first(self, store, path):
        return store.versions_of(path)["versions"][-1]["version"]

    def versions(self, store):
        return {str(p.relative_to(store.versions)): p.read_bytes() for p in store.versions.glob("*/*")}

    def test_only_what_is_missing_is_done(self):
        """Compared by content: a file whose version 1 is there as version 3 is not written again."""
        store = self.make()
        first = self.save(store, "a.txt")
        self.save(store, "b.txt")
        since = self.now()
        store.restore(ANNA, "a.txt", first, self.replace(store, "a.txt", b"two"))
        store.move(ANNA, "b.txt", "c.txt")
        store.move(ANNA, "c.txt", "b.txt")
        rows = len(journal(store))
        self.assertEqual((self.undo(store, since)["undone"], len(journal(store))), (2, rows))
        since = self.now()
        self.now()
        self.assertEqual(self.undo(store, since)["undone"], 0)
        # Nothing was found, and that stays so: what was changed since is another undo, by the time this one gave.
        result, rows = self.undo(store, since), len(journal(store))
        self.replace(store, "a.txt", b"three")
        self.assertEqual((self.undo(store, since), on_disk(store)["a.txt"], len(journal(store))), (result, b"three", rows + 1))
        self.assertEqual((self.undo(store, result["finished"])["undone"], on_disk(store)["a.txt"]), (1, b"one"))

    def test_moved_into_a_new_folder_that_was_deleted(self):
        store = self.make()
        self.save(store, "A/x.docx")
        self.save(store, "A/y.docx", b"y")
        before, since = on_disk(store), self.now()
        store.move(ANNA, "A/x.docx", "New/x.docx")
        store.move(ANNA, "A/y.docx", "New/y.docx")
        self.replace(store, "New/y.docx", b"new")
        store.delete(ANNA, "New")
        result = self.undo(store, since)
        self.assertEqual((result["skipped"], on_disk(store)), ([], before))
        self.assertEqual([r["name"] for r in store.trash()["items"]], ["New"])
        self.fill(store)
        self.agree(store)
        # Taken back, they lie in the trash again, each by itself where it stood last.
        again = self.undo(store, number=result["run"])
        self.assertEqual((again["skipped"], on_disk(store)), ([], {"A": None}))
        third = self.undo(store, number=again["run"])
        self.assertEqual((third["skipped"], on_disk(store)), ([], before))
        self.assertEqual((self.undo(store, number=third["run"])["skipped"], on_disk(store)), ([], {"A": None}))
        for row in sorted(store.trash()["items"], key=lambda row: row["name"]):
            store.untrash(ANNA, row["item"])
        self.assertEqual(on_disk(store), {"A": None, "New": None, "A/x.docx": b"one", "A/y.docx": b"new"})
        self.fill(store)
        self.agree(store)
        store = self.make("another")
        self.save(store, "A/x.docx")
        # Deleted by another task of the same person after the bound: not part of it, so both are named.
        since = self.now()
        store.move(ANNA, "A/x.docx", "New/x.docx")
        with patch.object(module, "STRETCH", 0):
            store.undo(ANNA, since)
        store.delete(self.OTHER, "New")
        self.assertEqual(self.skipped(self.undo(store, since)), {"A/x.docx": "gone", "New": "changed"})

    def test_new_things_in_a_folder_that_comes_back(self):
        """A folder returns with all that was in it; what is new in it goes again."""
        for way in ("nothing", "move", "delete"):
            with self.subTest(way):
                store = self.make(way)
                self.save(store, "D/price.xlsx", b"old")
                before, since = on_disk(store), self.now()
                if way == "move":
                    store.move(ANNA, "D/price.xlsx", "old.xlsx")
                elif way == "delete":
                    store.delete(ANNA, "D/price.xlsx")
                self.save(store, "D/new.xlsx" if way == "nothing" else "D/price.xlsx", b"new")
                store.delete(ANNA, "D")
                self.assertEqual((self.undo(store, since)["skipped"], on_disk(store)), ([], before))

    def test_a_new_folder_on_the_old_place(self):
        store = self.make()
        self.save(store, "Plans/a.txt")
        before, since = on_disk(store), self.now()
        store.move(ANNA, "Plans", "Old plans")
        self.save(store, "Plans/deep/b.txt")
        self.assertEqual((self.undo(store, since)["skipped"], on_disk(store)), ([], before))

    def stand(self, store):
        """Where every item stands, whether it is in the trash by itself, and its bytes."""
        return {
            item["id"]: (store.place_of(item), bool(item["trashed"]), item["version"] and store.version(item, item["version"])["sha256"])
            for item in store.db.execute("SELECT * FROM item").fetchall()
        }

    def test_what_the_undo_itself_put_into_the_trash(self):
        """It is in nobody's way: what was in it comes out, and what was in the trash waits for what returns into it."""
        def key(store, name):
            return next(row["item"] for row in store.trash()["items"] if row["name"] == name)

        def renamed(folder, new):
            def act(store):
                store.move(ANNA, "Projects", f"{folder}/Projects")
                store.delete(ANNA, f"{folder}/Projects")
                new(store)
            return act

        def a_file(store):
            store.move(ANNA, "Projects/m.txt", "Projects/z.txt")
            store.move(ANNA, "Projects/a.txt", "New/a.txt")
            store.delete(ANNA, "New/a.txt")
            store.move(ANNA, "Projects/z.txt", "Projects/a.txt")

        def from_the_trash(store):
            back = key(store, "b.txt")
            store.move(ANNA, "A", "C/D")
            store.untrash(ANNA, back)
            store.delete(ANNA, "C/D")

        def out_of_a_folder(store):
            store.move(ANNA, "Projects/a.txt", "Projects/z.txt")
            store.untrash(ANNA, key(store, "P"))
            store.move(ANNA, "P/x.txt", "New/x.txt")
            store.move(ANNA, "Projects/z.txt", "P/x.txt")

        ways = {
            "a new file under its name": renamed("Archive", lambda store: self.save(store, "Projects/new.txt")),
            "a new folder under its name": renamed("Archive", lambda store: store.make_folder(ANNA, "Projects")),
            "one level deeper": renamed("Archive/2026", lambda store: store.make_folder(ANNA, "Projects")),
            "a file": a_file,
            "a file from the trash": from_the_trash,
            "a file out of a folder from the trash": out_of_a_folder,
        }
        for way, act in ways.items():
            with self.subTest(way):
                store = self.make(way.replace(" ", "-"))
                for path in ("Projects/a.txt", "A/b.txt", "P/x.txt"):
                    self.save(store, path, path.encode())
                self.save(store, "Projects/m.txt", b"max", caller=MAX)
                store.delete(ANNA, "A/b.txt")
                store.delete(ANNA, "P")
                before, since = self.stand(store), self.now()
                act(store)
                self.assertEqual(self.undo(store, since)["skipped"], [])
                now = self.stand(store)
                self.assertEqual({item: now[item] for item in before}, before)
                self.goes_on(store)

    def test_a_folder_and_a_file_that_had_one_name(self):
        """One gets it, the other is named and stays where it is."""
        ways = {
            "nothing on it": {"Plan": None, "Plan/a.txt": b"one", "y.txt": b"file"},
            "a third on it": {"Plan": b"file", "Old": None, "Old/a.txt": b"one"},
        }
        for way, stands in ways.items():
            with self.subTest(way):
                store = self.make(way.replace(" ", "-"))
                self.save(store, "Plan/a.txt")
                self.save(store, "x.txt", b"file")
                self.save(store, "z.txt", b"third")
                since = self.now()
                store.move(ANNA, "Plan", "Old")
                store.move(MAX, "x.txt", "Plan")
                store.move(ANNA, "Plan", "y.txt")
                if way == "a third on it":
                    store.move(ANNA, "z.txt", "Plan")
                self.assertEqual(self.undo(store, since)["skipped"], [{"path": "Plan", "code": "taken"}])
                self.assertEqual(on_disk(store), stands | {"z.txt": b"third"})
                self.goes_on(store)

    def test_a_folder_that_was_in_the_trash(self):
        store = self.make()
        self.save(store, "F/a.txt")
        self.save(store, "x.txt")
        self.save(store, "z.txt")
        store.delete(ANNA, "F")
        key, since = store.trash()["items"][0]["item"], self.now()
        store.untrash(ANNA, key)
        self.replace(store, "F/a.txt", b"new")
        store.move(ANNA, "x.txt", "F/x.txt")
        store.move(ANNA, "z.txt", "F/z.txt")
        self.save(store, "z.txt", b"max", caller=MAX)
        # A file whose place is taken stays where it is, and so does the folder.
        self.assertEqual(self.skipped(self.undo(store, since)), {"F": "filled", "z.txt": "taken"})
        self.assertEqual(on_disk(store), {"F": None, "F/a.txt": b"one", "F/z.txt": b"one", "x.txt": b"one", "z.txt": b"max"})
        store.move(ANNA, "F/z.txt", "zz.txt")
        store.delete(ANNA, "F")
        since = self.now()
        store.untrash(ANNA, key)
        self.replace(store, "F/a.txt", b"new")
        self.assertEqual((self.undo(store, since)["skipped"], "F" in on_disk(store)), ([], False))
        store.untrash(ANNA, key)
        self.assertEqual(on_disk(store)["F/a.txt"], b"one")
        store.delete(ANNA, "F")
        # What a colleague changed elsewhere does not return into it. The folder goes back without it.
        since = self.now()
        store.untrash(ANNA, key)
        store.move(ANNA, "F/a.txt", "a.txt")
        self.replace(store, "a.txt", b"max", MAX)
        self.assertEqual(self.skipped(self.undo(store, since)), {"F/a.txt": "changed"})
        self.assertEqual((on_disk(store)["a.txt"], "F" in on_disk(store)), (b"max", False))

    def test_colleagues_work_in_folders(self):
        store = self.make()
        for path in ("Again/a.txt", "Back/a.txt", "Edited/a.txt", "Trashed/a.txt", "Deep/er/a.txt", "Named/er/a.txt", "Plain/a.txt", "b.txt"):
            self.save(store, path)
        store.delete(ANNA, "Back")
        since = self.now()
        store.untrash(ANNA, store.trash()["items"][0]["item"])
        self.save(store, "Back/max.txt", b"max", caller=MAX)
        store.move(ANNA, "Again", "Again 2")
        self.save(store, "Again 2/max.txt", b"max", caller=MAX)
        store.move(ANNA, "Again 2", "Again")
        store.delete(ANNA, "Again")
        store.move(ANNA, "Edited", "Edited 2")
        self.replace(store, "Edited 2/a.txt", b"max", MAX)
        store.move(ANNA, "Trashed", "Trashed 2")
        store.delete(MAX, "Trashed 2/a.txt")
        self.replace(store, "Deep/er/a.txt", b"new")
        store.delete(MAX, "Deep")
        self.replace(store, "Named/er/a.txt", b"new")
        store.move(MAX, "Named", "Renamed")
        store.make_folder(ANNA, "New")
        self.save(store, "New/max.txt", b"max", caller=MAX)
        store.move(ANNA, "Plain/a.txt", "a.txt")
        store.delete(MAX, "Plain")
        store.move(ANNA, "b.txt", "c.txt")
        self.replace(store, "c.txt", b"max", MAX)
        before = on_disk(store)
        self.assertEqual(self.skipped(self.undo(store, since)), {
            "Back": "changed", "Edited": "changed", "Trashed": "changed", "Deep/er/a.txt": "gone", "New": "changed",
            "Plain/a.txt": "gone", "b.txt": "changed",
        })
        self.assertEqual(on_disk(store), before | {
            "Renamed/er/a.txt": b"one", "Again": None, "Again/a.txt": b"one", "Again/max.txt": b"max",
        })

    def test_what_happens_between_two_calls(self):
        """Another task of the same person and a colleague go on working; what is taken back was fixed at the start."""
        store = self.make()
        for number in range(6):
            self.save(store, f"{number}.txt")
        since = self.now()
        for number in range(6):
            self.replace(store, f"{number}.txt", b"new")
        with patch.object(module, "STRETCH", 2):
            self.assertEqual(store.undo(ANNA, since)["left"], 4)
            self.replace(store, "1.txt", b"other", self.OTHER)
            self.save(store, "other.txt", b"other", caller=self.OTHER)
            self.replace(store, "0.txt", b"max", MAX)
            days = module.days_ago
            with patch.object(module, "days_ago", lambda count: days(count - 60)):
                result = self.undo(store, since)
                self.refused("time", store.undo, ANNA, self.now())
        # Half of the answer may be lost: the next one is complete.
        self.assertEqual(self.skipped(store.undo(ANNA, since)), {"0.txt": "changed", "1.txt": "changed"})
        rest = {"0.txt": b"max", "1.txt": b"other", "other.txt": b"other"}
        self.assertEqual(on_disk(store), rest | {f"{number}.txt": b"one" for number in range(2, 6)})
        # The time it gives for later changes.
        time.sleep(0.002)
        self.replace(store, "2.txt", b"later")
        self.assertEqual(self.undo(store, result["finished"])["undone"], 1)
        self.assertEqual((on_disk(store)["2.txt"], on_disk(store)["1.txt"]), (b"one", b"other"))
        # Its number takes back the undo alone: not what the other task did meanwhile, nor what came after.
        self.replace(store, "3.txt", b"after")
        self.save(store, "after.txt", b"after")
        again = self.undo(store, number=result["run"])
        self.assertEqual((again["undone"], self.skipped(again)), (2, {"2.txt": "changed", "3.txt": "changed"}))
        now = on_disk(store)
        self.assertEqual(now, rest | {"2.txt": b"one", "3.txt": b"after", "after.txt": b"after", "4.txt": b"new", "5.txt": b"new"})
        self.replace(store, "4.txt", b"later")
        self.assertEqual((self.undo(store, number=result["run"]), on_disk(store)), (again, now | {"4.txt": b"later"}))

    def test_a_call_that_was_late(self):
        """The command is sent again while its first call still works. It ends for both, and nothing is done after that."""
        held, turns = Store.held, 1
        while True:
            store = self.make(f"late {turns}")
            for name in "abc":
                self.save(store, f"{name}.txt")
            since, count, inside, ends = self.now(), itertools.count(1), [], []
            for name in "cba":  # an undo comes to c last
                store.move(ANNA, f"{name}.txt", f"{name}-2.txt")
            self.save(store, "c.txt", b"max", caller=MAX)

            @contextmanager
            def pausing(store, caller):
                inside.append(caller)
                try:
                    with held(store, caller):
                        yield
                finally:
                    inside.pop()
                if not inside and not ends and caller.op != ANNA.op and next(count) == turns:
                    ends.append(None)
                    ends[:] = [self.undo(store, since)]
                    store.move(ANNA, "a.txt", "mine.txt")
                    store.move(MAX, "c.txt", "max.txt")  # the name that was in the way is free now

            with patch.object(Store, "held", pausing):
                late = store.undo(ANNA, since)
            if not ends:
                break
            rows = [row for row in journal(store) if row["op"] not in (ANNA.op, MAX.op)]
            there = {"mine.txt": b"one", "b.txt": b"one", "c-2.txt": b"one", "max.txt": b"max"}
            self.assertEqual((late, len(rows), on_disk(store)), (ends[0], 2, there), turns)
            self.assertEqual(late["skipped"], [{"path": "c.txt", "code": "taken"}])
            turns += 1
        self.assertGreater(turns, 4)

    def test_a_late_call_that_is_refused(self):
        """While it is, the same call ends the undo. For want of room is no answer then; to be removed still is."""
        held = Store.held
        for code in ("full", "who"):
            store, inside, ends = self.make(code), [], []
            self.save(store, "a.txt")
            since = self.now()
            store.move(ANNA, "a.txt", "b.txt")
            with patch.object(module, "STRETCH", 0):
                store.undo(ANNA, since)

            def possible(yes):
                store.spare_files = 0 if yes or code == "who" else 1 << 62
                write_people(self.folder / "people", state="active" if yes or code == "full" else "removed")

            @contextmanager
            def pausing(store, caller):
                inside.append(caller)
                try:
                    with held(store, caller):
                        yield
                finally:
                    inside.pop()
                    if not inside and not ends:
                        if caller.op == ANNA.op:  # it has read the run
                            possible(False)
                        else:
                            possible(True)
                            ends.append(None)
                            ends[:] = [self.undo(store, since)]
                            possible(code == "full")

            with self.subTest(code), patch.object(Store, "held", pausing):
                if code == "full":
                    self.assertEqual(store.undo(ANNA, since), ends[0])
                else:
                    self.assertEqual(self.refused(code, store.undo, ANNA, since), {"left": 0})
            possible(True)
            self.assertEqual((ends[0]["left"], on_disk(store)), (0, {"a.txt": b"one"}))

    def test_ended_just_before_the_answer(self):
        """The same call ends the undo while this one is about to answer: both say so."""
        for full in (False, True):
            store, real, ends = self.make(f"full {full}"), Store.result, []
            for name in "ab":
                self.save(store, f"{name}.txt")
            since = self.now()
            for name in "ab":
                store.move(ANNA, f"{name}.txt", f"{name}-2.txt")
            with patch.object(module, "STRETCH", 1):
                store.undo(ANNA, since)
            store.spare_files = 1 << 62 if full else 0

            def result(store, run):
                if not ends:
                    ends.append(None)
                    store.spare_files = 0
                    with patch.object(module, "STRETCH", 200):
                        ends[:] = [self.undo(store, since)]
                return real(store, run)

            with self.subTest(full=full), patch.object(Store, "result", result), patch.object(module, "STRETCH", 200 if full else 1):
                self.assertEqual(store.undo(ANNA, since), ends[0])

    def test_what_lay_in_the_trash(self):
        """It lies there again as it was: the bytes and the place, unless that went to the trash itself."""
        ways = {
            "deleted again": lambda store: store.delete(ANNA, "A/y.docx"),
            "moved": lambda store: store.move(ANNA, "A/y.docx", "B/y.docx"),
            "moved and deleted": lambda store: (store.move(ANNA, "A/y.docx", "B/z.docx"), store.delete(ANNA, "B/z.docx")),
            "moved and deleted with its folder": lambda store: (
                store.move(ANNA, "A/y.docx", "New/y.docx"), store.delete(ANNA, "New")),
            "deleted with its folder": lambda store: store.delete(ANNA, "A"),
        }
        for (way, act), data in itertools.product(ways.items(), (None, b"new")):
            with self.subTest(f"{way}, {data}"):
                store = self.make(f"{way} {data}")
                self.save(store, "A/y.docx")
                self.save(store, "B/b.docx")
                store.delete(ANNA, "A/y.docx")
                [row] = store.trash()["items"]
                before, since = on_disk(store), self.now()
                store.untrash(ANNA, row["item"])
                if data:
                    self.replace(store, "A/y.docx", data)
                act(store)
                after, place = on_disk(store), store.place_of(store.item(row["item"]))
                if place == "New/y.docx":  # then where it stood last
                    place = "y.docx" if data else "A/y.docx"
                result = self.undo(store, since)
                self.assertEqual((result["skipped"], on_disk(store)), ([], before))
                self.fill(store)
                back = self.undo(store, number=result["run"])
                self.assertEqual((back["skipped"], on_disk(store)), ([], after))
                self.assertEqual(store.place_of(store.item(row["item"])), place)
                self.assertEqual((self.undo(store, number=back["run"])["skipped"], on_disk(store)), ([], before))
                self.assertEqual(store.untrash(MAX, row["item"]), "A/y.docx")
                self.assertEqual(on_disk(store), before | {"A/y.docx": b"one"})
                self.fill(store)
                self.agree(store)

    def test_a_colleague_took_the_old_place_in_the_trash(self):
        """What lay there before is named and stays where it is, whoever has its name now."""
        def by_hand(store, key):
            since = self.now()
            store.untrash(ANNA, key)
            store.move(ANNA, "A/x.txt", "B/y.txt")
            with patch.object(module, "STRETCH", 0):
                store.undo(ANNA, since)
            return since, None

        def by_an_undo(store, key):
            store.untrash(MAX, key)
            store.move(MAX, "A/x.txt", "B/y.txt")
            since = self.now()
            store.move(ANNA, "B/y.txt", "A/x.txt")
            store.delete(ANNA, "A/x.txt")
            return None, self.undo(store, since)["run"]

        for way, act, caller in (("a", by_hand, MAX), ("b", by_hand, self.OTHER), ("c", by_an_undo, MAX)):
            with self.subTest(way):
                store = self.make(way)
                self.save(store, "A/x.txt")
                self.save(store, "B/b.txt")
                store.delete(ANNA, "A/x.txt")
                which = act(store, store.trash()["items"][0]["item"])
                self.save(store, "A/x.txt", b"new", caller=caller)
                before = on_disk(store)
                self.assertEqual(before["B/y.txt"], b"one")
                self.assertEqual((self.skipped(self.undo(store, *which)), on_disk(store)), ({"A/x.txt": "taken"}, before))
                self.goes_on(store)

    def test_the_old_place_in_the_trash_is_closed(self):
        store = self.make()
        self.save(store, "A/x.txt")
        self.save(store, "B/b.txt")
        store.delete(ANNA, "A/x.txt")
        [row] = store.trash()["items"]
        since = self.now()
        store.untrash(ANNA, row["item"])
        store.move(ANNA, "A/x.txt", "B/y.txt")
        store.db.execute("DELETE FROM rights WHERE unit = (SELECT id FROM item WHERE name = 'A')")
        before, rows = on_disk(store), len(journal(store))
        result = self.undo(store, since)
        self.assertEqual((self.skipped(result), on_disk(store), len(journal(store))), ({"A/x.txt": "missing"}, before, rows))
        self.goes_on(store)

    def test_a_folder_in_the_one_that_was_in_it(self):
        """Both lay in the trash. Neither gets into itself, and both lie there again."""
        store = self.make()
        self.save(store, "P/D/d.txt", caller=MAX)
        store.delete(MAX, "P/D")
        store.delete(MAX, "P")
        gone = {row["name"]: row["item"] for row in store.trash()["items"]}
        since = self.now()
        self.assertEqual((store.untrash(ANNA, gone["D"]), store.untrash(ANNA, gone["P"])), ("D", "P"))
        store.move(ANNA, "P", "D/P")
        self.assertEqual((self.undo(store, since)["skipped"], on_disk(store)), ([], {}))
        self.assertEqual({row["name"] for row in store.trash()["items"]}, {"D", "P"})
        self.goes_on(store)

    def test_a_deleted_folder_came_back_without_it(self):
        """What the undo took out of the folder lay in the trash before, and lies there again."""
        store = self.make()
        self.save(store, "A/x.docx")
        since = self.now()
        store.move(ANNA, "A/x.docx", "New/x.docx")
        store.delete(ANNA, "New")
        run = self.undo(store, since)["run"]
        store.untrash(MAX, next(row["item"] for row in store.trash()["items"] if row["name"] == "New"))
        self.assertEqual((self.undo(store, number=run)["skipped"], on_disk(store)), ([], {"A": None, "New": None}))
        [row] = store.trash()["items"]
        self.assertEqual(store.untrash(ANNA, row["item"]), "New/x.docx")
        self.goes_on(store)

    def test_short_histories(self):
        """Whatever came before it, an undo ends, and then a colleague can save and the service can start."""
        places = ("A/x", "B/x", "A/B", "B/A", "B")
        for seed in self.SEEDS:
            chance = random.Random(seed)
            store, moments, runs = self.make(str(seed)), [self.now()], []
            path = lambda: chance.choice(places)
            there = lambda: chance.choice(sorted(on_disk(store)) or places)
            gone = lambda: chance.choice([row["item"] for row in store.trash()["items"]] or [""])

            def undo(caller):
                number = chance.choice(runs) if runs and chance.random() < 0.5 else None
                since = None if number else chance.choice(moments)
                for _ in range(20):
                    result = store.undo(caller, since, number)
                    if result["finished"]:
                        return runs.append(result["run"])
                self.fail("does not end")

            acts = 2 * [
                lambda caller: self.save(store, path(), b"%d" % chance.randrange(9), caller=caller),
                lambda caller: store.move(caller, there(), path()),
                lambda caller: store.delete(caller, there()),
                lambda caller: store.untrash(caller, gone()),
            ] + [undo]
            with self.subTest(seed=seed):
                store.db.set_progress_handler(lambda end=time.monotonic() + 20: time.monotonic() > end, 1 << 20)
                for act in [chance.choice(acts) for _ in range(20)] + [undo, undo]:
                    with suppress(Refused):
                        act(chance.choice((ANNA, ANNA, ANNA, MAX)))
                    moments.append(self.now())
                self.agree(store)
                self.goes_on(store)

    def test_a_folder_that_no_longer_exists(self):
        """What was in it is named and stays where it is, not at the top."""
        store = self.make()
        self.save(store, "A/a.txt")
        since = self.now()
        store.move(ANNA, "A/a.txt", "B/a.txt")
        store.delete(MAX, "A")
        store.db.execute("DELETE FROM item WHERE name = 'A'")
        result = self.undo(store, since)
        self.assertIn({"path": "A/a.txt", "code": "gone"}, result["skipped"])
        self.assertEqual(on_disk(store), {"B": None, "B/a.txt": b"one"})

    def test_a_colleague_deleted_its_folder(self):
        """Then it is named, also when it is as it was in there."""
        store = self.make()
        self.save(store, "A/a.txt")
        since = self.now()
        for data in (b"new", b"one"):
            self.replace(store, "A/a.txt", data)
        store.delete(MAX, "A")
        self.assertEqual((self.skipped(self.undo(store, since)), on_disk(store)), ({"A/a.txt": "gone"}, {}))

    def test_its_folder_could_not_come_back(self):
        """The person deleted it, a colleague has its name now: the file in it is as it was, but not back."""
        store = self.make()
        self.save(store, "A/a.txt")
        since = self.now()
        for data in (b"new", b"one"):
            self.replace(store, "A/a.txt", data)
        store.delete(ANNA, "A")
        store.make_folder(MAX, "A")
        result = self.undo(store, since)
        self.assertEqual((result["undone"], self.skipped(result)), (0, {"A": "taken", "A/a.txt": "gone"}))

    def test_a_colleague_was_faster(self):
        """What somebody else changed later is named, also when that made it as it was."""
        ways = {
            "came back from the trash": (
                lambda store: store.delete(ANNA, "a.txt"),
                lambda store: store.untrash(MAX, store.trash()["items"][0]["item"])),
            "the old bytes saved again": (
                lambda store: self.replace(store, "a.txt", b"new"),
                lambda store: self.replace(store, "a.txt", b"one", MAX)),
        }
        for way, (by_anna, by_max) in ways.items():
            with self.subTest(way):
                store = self.make(way)
                self.save(store, "a.txt")
                since = self.now()
                by_anna(store)
                by_max(store)
                rows, before = len(journal(store)), on_disk(store)
                self.assertEqual(before, {"a.txt": b"one"})
                self.assertEqual(self.skipped(self.undo(store, since)), {"a.txt": "changed"})
                self.assertEqual((len(journal(store)), on_disk(store)), (rows, before))

    def test_two_that_had_one_name(self):
        """An undo goes backwards: the one that left the name last gets it."""
        for ids in (("1", "2"), ("2", "1")):
            store, real = self.make(ids[0]), module.secrets.token_hex
            for number, caller, name in zip(ids, (ANNA, MAX), ("b.txt", "c.txt")):
                with patch.object(module.secrets, "token_hex", lambda size: number + real(size)):
                    self.save(store, "a.txt", name.encode(), caller=caller)
                if caller is ANNA:
                    since = self.now()
                store.move(ANNA, "a.txt", name)
            rows = list(store.db.execute("SELECT name FROM item ORDER BY id"))
            self.assertEqual([row["name"] for row in rows], ["b.txt", "c.txt"][:: 1 if ids[0] == "1" else -1])
            result = self.undo(store, since)
            self.assertEqual([tuple(one.values()) for one in result["skipped"]], [("a.txt", "taken")])
            self.assertEqual(on_disk(store), {"a.txt": b"c.txt", "b.txt": b"b.txt"})

    def test_the_clock(self):
        """The order is the journal's: times that are equal or run backwards change nothing."""
        for step in (0, -5000):
            store = self.make(str(step))
            self.save(store, "a.txt")
            self.save(store, "b.txt")
            start = datetime.now(timezone.utc) + timedelta(seconds=10)
            ticks = itertools.count(1)

            class Clock(datetime):
                @classmethod
                def now(cls, zone=None):
                    return start + timedelta(milliseconds=step * next(ticks) if step else 0) + timedelta(hours=1)

            since = module.moment(start)
            with patch.object(module, "datetime", Clock):
                self.replace(store, "a.txt", b"2")
                self.replace(store, "a.txt", b"3")
                store.move(ANNA, "a.txt", "c.txt")
                self.save(store, "a.txt", b"new")
                result = self.undo(store, since)
                self.assertEqual((result["skipped"], on_disk(store)), ([], {"a.txt": b"one", "b.txt": b"one"}))
                again = self.undo(store, number=result["run"])
                self.assertEqual((again["skipped"], on_disk(store)), ([], {"a.txt": b"new", "b.txt": b"one", "c.txt": b"3"}))

    def test_when(self):
        store = self.make()
        self.save(store, "a.txt")
        for since in ("", "yesterday", "2026-12-24", "2026-12-24T10:00:00", "0001-01-01T00:00:00+14:00", module.days_ago(31)):
            self.refused("time", store.undo, ANNA, since)
        # Also one that is still to come: what is saved until then would be missed.
        self.refused("time", store.undo, ANNA, module.days_ago(-1))
        since = datetime.fromisoformat(module.days_ago(29)).astimezone(timezone(timedelta(hours=3))).isoformat()
        with patch.object(module, "STRETCH", 0):
            run = store.undo(ANNA, since)["run"]
        for number in (run, run + 1, "", "x", -1):
            self.refused("run" if number else "time", store.undo, ANNA, "", number)
        self.assertEqual((self.undo(store, since)["undone"], on_disk(store)), (1, {}))
        self.refused("run", store.undo, MAX, None, run)
        store.db.execute("UPDATE undo SET time = ?", (module.days_ago(31),))
        self.refused("run", store.undo, ANNA, None, run)
        store.db.execute("UPDATE undo SET time = ?", (module.days_ago(29),))
        self.assertEqual((self.undo(store, None, str(run))["undone"], on_disk(store)), (1, {"a.txt": b"one"}))

    def test_a_closed_folder(self):
        store = self.make()
        self.save(store, "A/a.txt")
        since = self.now()
        self.replace(store, "A/a.txt", b"new")
        store.move(ANNA, "A/a.txt", "a.txt")
        self.save(store, "A/b.txt")
        store.db.execute("DELETE FROM rights WHERE unit <> 'root'")
        before = on_disk(store)
        self.assertEqual((self.skipped(self.undo(store, since)), on_disk(store)), ({"A/a.txt": "missing", "A/b.txt": "missing"}, before))

    def test_no_room_and_removed(self):
        store = self.make()
        for number in range(4):
            self.save(store, f"{number}.txt")
        since = self.now()
        for number in range(4):
            self.replace(store, f"{number}.txt", b"new")
        with patch.object(module, "STRETCH", 2):
            store.undo(ANNA, since)
        store.spare_files = 1 << 62
        self.assertEqual(self.refused("full", store.undo, ANNA, since), {"left": 2})
        store.spare_files = 0
        write_people(self.folder / "people", state="removed")
        self.refused("who", store.undo, ANNA, since)
        write_people(self.folder / "people")
        self.assertEqual((self.undo(store, since)["undone"], set(on_disk(store).values())), (4, {b"one"}))
        # Half of one file is done when the room ends.
        since = self.now()
        store.move(ANNA, "0.txt", "z.txt")
        self.replace(store, "z.txt", b"new")
        with patch.object(Store, "bring_back", side_effect=Refused("full")):
            self.assertEqual(self.refused("full", store.undo, ANNA, since), {"left": 1})
        self.assertEqual(on_disk(store)["0.txt"], b"new")
        self.assertEqual((self.undo(store, since)["undone"], on_disk(store)["0.txt"]), (1, b"one"))


class Room(Base):
    def test_to_the_last_one(self):
        """Saving stops at the whole reserve, each way back at half of it, and a delete works after all of them."""
        for limit in ("files", "bytes"):
            with self.subTest(limit):
                store = self.make(limit)
                # Its log stays as long as the longest change, not up to 1,000 pages: it counts here, too.
                store.db.execute("PRAGMA wal_autocheckpoint = 1")
                first = self.save(store, "a.docx")
                self.save(store, "a.docx", b"two", first)
                for number in range(60):
                    self.save(store, f"T{number}/deep/er/x.docx")
                since = Undo.now(self)
                for number in range(60):
                    store.delete((ANNA, MAX)[number % 2], f"T{number}")
                gone = [row["item"] for row in store.trash()["items"] if row["who"] == "Max"]
                # What it takes back is fixed before the folder is full.
                with patch.object(module, "STRETCH", 0):
                    self.assertEqual(store.undo(ANNA, since)["left"], 30)
                root, real = store.files.parent, os.statvfs(store.files)

                def used():
                    trees = [(root / top).rglob("*") for top in ("files", "text", "versions", "incoming")]
                    kept = {p.lstat().st_ino: p.lstat() for p in itertools.chain(*trees, root.glob("journal.sqlite*"))}
                    return len(kept), sum(1 + one.st_size // 4096 for one in kept.values())

                most = [10**9, 10**9]
                most[limit == "bytes"] = used()[limit == "bytes"] + 400

                def left(*_):
                    files, blocks = (whole - now for whole, now in zip(most, used()))
                    return os.statvfs_result((4096, 4096, most[1], blocks, blocks, most[0], files, files, *real[8:]))

                def repeat(action, reserve):
                    with self.assertRaises(Refused) as caught:
                        for number in range(400):
                            action(number)
                    self.assertEqual(caught.exception.code, "full")
                    free = left().f_favail if limit == "files" else left().f_bavail
                    self.assertTrue(reserve - 10 <= free < reserve + 40, free)
                    return number

                def move(number):
                    store.move(ANNA, places[number], places[number + 1])

                def restore(_):
                    most[limit == "bytes"] -= 1  # it is a link: somebody else has to use the room up
                    now, last = (row["version"] for row in store.versions_of("a.docx")["versions"][:2])
                    store.restore(ANNA, "a.docx", last, now)

                store.spare_files, store.spare_bytes = (200, 0) if limit == "files" else (0, 200 << 12)
                with patch.object(module.os, "statvfs", left):
                    new = repeat(lambda number: self.save(store, f"New {number}/b.docx"), 200)
                    self.refused("full", store.make_folder, ANNA, "One/more/deep")
                    self.assertGreater(repeat(restore, 100), 5)
                    store.delete(ANNA, "New 0")
                    places = ["New 1/b.docx"] + [f"{number}/x/y/b.docx" for number in range(400)]
                    for number, action in enumerate((move, lambda _: store.untrash(ANNA, gone.pop()), lambda _: store.undo(ANNA, since)), 1):
                        most[limit == "bytes"] += 100
                        last = repeat(action, 100)
                        if action is move:
                            self.assertNotIn(str(last), [row["name"] for row in store.list()["items"]])
                        store.delete(ANNA, f"New {number + 1}")
                    self.assertGreater(new, number + 1)
                    # A part of what this one brings back is there, whole, and the rest is still in the trash.
                    back = [name for name in on_disk(store) if name.endswith("/x.docx") and int(name[1:].split("/")[0]) % 2 == 0]
                    self.assertTrue(5 < len(back) < 30, back)
                    self.assertGreater(len(gone), 0)
                    for row in store.list()["items"]:
                        store.delete(ANNA, row["name"])
                self.assertEqual(on_disk(store), {})
                self.agree(store)

    def test_an_undo_that_only_deletes(self):
        """Its rows take room, too: with less than half of the reserve no undo begins, and a delete by hand still works."""
        store = self.make(spare_files=200)
        sinces = []
        for name in "ab":
            sinces.append(Undo.now(self))
            for number in range(5):
                self.save(store, f"{name}{number}.txt")
        with patch.object(module, "STRETCH", 0):
            store.undo(ANNA, sinces[1])
        real, rows = os.statvfs(store.files), len(journal(store))
        with patch.object(module.os, "statvfs", lambda _: os.statvfs_result((*real[:6], 99, 99, *real[8:]))):
            self.assertEqual(self.refused("full", store.undo, ANNA, sinces[1]), {"left": 5})
            for since in (sinces[0], Undo.now(self)):  # the second would find nothing
                self.assertEqual(self.refused("full", store.undo, ANNA, since), {})
            self.assertEqual([len(journal(store)), *self.runs(store)], [rows, 1, 5])
            store.delete(ANNA, "b0.txt")
        self.assertEqual((Undo.undo(self, store, sinces[0])["skipped"], on_disk(store)), ([], {}))

    def runs(self, store):
        return [store.db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] for table in ("undo", "undo_item")]

    def test_the_rows_of_an_undo(self):
        """At half of the reserve one may still begin, whatever it writes, and the next one may not."""
        store = self.make("bytes")
        store.spare_files, store.spare_bytes = 0, 200 << 12
        folder = "/".join(["я" * 80] * 4)
        since = self.save(store, f"{folder}/0.txt") and store.versions_of(f"{folder}/0.txt")["versions"][0]["time"]
        for number in range(1, 100):
            self.save(store, f"{folder}/{number}.txt")
        store.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        real = os.statvfs(store.files)

        def used():
            return sum(one.stat().st_size for one in store.files.parent.glob("journal.sqlite*")) >> 12

        def left(*_):
            free = 101 + start - used()
            return os.statvfs_result((4096, 4096, 10**9, free, free, *real[5:]))

        start = used()
        with patch.object(module.os, "statvfs", left), patch.object(module, "STRETCH", 0):
            self.assertEqual(store.undo(ANNA, since)["left"], 104)
            self.assertLess(left().f_bavail, 100)
            self.refused("full", store.undo, ANNA, Undo.now(self))
            self.assertEqual(self.runs(store), [1, 104])
            store.delete(ANNA, folder)


class Journal(Base):
    def test_every_column_of_every_action(self):
        store = self.make()
        first = self.save(store, "Contracts/2026/Farm.docx")
        self.save(store, "Contracts/2026/Farm.docx", b"two", first, MAX)
        store.make_folder(MAX, "Empty")
        store.delete(ANNA, "Contracts")
        ids = {r["name"]: r["id"] for r in store.db.execute("SELECT * FROM item")}
        rows = journal(store)
        for row in rows:
            self.assertRegex(row["time"], r"^\d{4}-\d\d-\d\dT.*\+00:00$")
            self.assertEqual(row["behalf"], row["actor"])
        anna, max_ = ("op-anna", "person:1", "thr_a"), ("op-max", "person:2", None)
        top, year, file = ids["Contracts"], ids["2026"], ids["Farm.docx"]
        self.assertEqual(
            [tuple(r[k] for k in ("action", "op", "actor", "chat", "item", "unit", "old_path", "new_path",
                                  "old_version", "new_version")) for r in rows],
            [
                ("folder", *anna, top, top, None, "Contracts", None, None),
                ("folder", *anna, year, top, None, "Contracts/2026", None, None),
                ("save", *anna, file, top, None, "Contracts/2026/Farm.docx", None, 1),
                ("save", *max_, file, top, "Contracts/2026/Farm.docx", "Contracts/2026/Farm.docx", 1, 2),
                ("folder", *max_, ids["Empty"], ids["Empty"], None, "Empty", None, None),
                ("delete", *anna, top, top, "Contracts", None, None, None),
            ],
        )
        versions = [tuple(r)[:4] + (r["actor"],) for r in store.db.execute("SELECT * FROM version")]
        self.assertEqual(versions, [
            (file, 1, hashlib.sha256(b"one").hexdigest(), 3, "person:1"),
            (file, 2, hashlib.sha256(b"two").hexdigest(), 3, "person:2"),
        ])
        trashed = store.db.execute("SELECT * FROM item WHERE trashed IS NOT NULL").fetchall()
        self.assertEqual([(r["name"], r["trashed_op"]) for r in trashed], [("Contracts", "op-anna")])
        self.agree(store)

    def test_another_persons_operation(self):
        store = self.make()
        self.save(store, "a.txt")
        self.refused("op", self.save, store, "b.txt", caller=MAX._replace(op="op-anna"))
        self.agree(store)


class Rights(Base):
    def test_chain(self):
        store = self.make()
        version = self.save(store, "A/start")
        a = store.find("A/start")["id"]
        store.copy()
        old = self.folder / "back"
        shutil.copytree(store.versions, old / "versions")
        store.file.with_name("dump").rename(old / "journal.sqlite")
        self.choose(**{store.find("A")["unit"]: {"who": [1]}})
        store.move(ANNA, "A/start", "middle", version)
        b = store.find("middle")["id"]
        version = self.save(store, "middle", b"edit", module.label(store.find("middle")))
        store.move(ANNA, "middle", "A/end", version)
        c = store.find("A/end")["id"]
        statements = []
        store.db.set_trace_callback(statements.append)
        preview = store.preview(c)
        store.db.set_trace_callback(None)
        plan = "\n".join(row[3] for sql in statements for row in store.db.execute("EXPLAIN QUERY PLAN " + sql))
        self.assertIn("journal_old", plan)
        self.assertIn("version_content", plan)
        self.assertNotIn("AUTOMATIC", plan)
        self.assertEqual({r["item"]: r["equal"] for r in preview["others"]}, {a: [], b: [(1, 2)]})
        store.db.execute("UPDATE item SET trashed=? WHERE id=?", (module.days_ago(31), a))
        clean.once(store)
        store.erase({c: store.preview(c)["token"]})
        self.assertTrue(store.item(b))
        (old / "restoring").touch()
        with self.assertRaises(FileNotFoundError):
            self.make("back")
        shutil.copy(store.file.with_name("erased.json"), old)
        self.assertIsNone(self.make("back").item(a))

    def choose(self, **grants):
        (self.folder / "people/rights.json").write_text(json.dumps(grants))

    def test_reserved_names(self):
        store = self.make()
        self.save(store, "Before/x.txt")
        unit = store.find("Before")["unit"]
        store.move(ANNA, "Before", "Payroll")
        self.save(store, "Before")
        other = store.delete(ANNA, "Before")
        self.save(store, "other")
        self.choose(**{unit: {"who": [1]}})
        store.move(ANNA, "Payroll", "Costs")
        for call, args in [(self.save, (store, "Payroll/file")), (store.make_folder, (ANNA, "payroll")),
                           (store.move, (ANNA, "other", "Payroll")), (store.untrash, (ANNA, other))]:
            self.refused("taken", call, *args)
        store.delete(ANNA, "Costs")
        self.refused("taken", self.save, store, "Payroll")
        store.untrash(ANNA, unit)
        self.choose(**{unit: "everyone"})
        self.save(store, "Payroll")

    def test_no_longer_at_the_top(self):
        store = self.make()
        self.save(store, "A/x.txt")
        unit = store.find("A")["unit"]
        store.move(ANNA, "A", "B/A")
        self.choose(**{unit: {"who": [1]}})
        self.refused("missing", store.rights, unit)
        with store.held(MAX):
            self.assertEqual(store.list("B/A")["items"][0]["name"], "x.txt")

    def test_boundaries(self):
        store = self.make()
        self.save(store, "A/Sub/a.docx")
        self.save(store, "B/b.txt")
        a, b = [store.find(name)["unit"] for name in ("A", "B")]
        since = self.now()
        store.move(ANNA, "B/b.txt", "A/b.txt")
        self.choose(**{key: {"who": [1]} for key in (a, b)})
        result = store.undo(ANNA, since)
        self.assertEqual(result["skipped"], [{"path": "B/b.txt", "code": "missing"}])
        for path, dest in [("A", "B/A"), ("A/Sub", "Sub"), ("A/Sub", "B/Sub")]:
            self.refused("apart", store.move, ANNA, path, dest)
        self.refused("exists", store.move, ANNA, "A/b.txt", "New/b.txt")
        self.assertFalse((store.files / "New").exists())
        store.move(ANNA, "A/Sub", "A/Inside")
        keys = [store.delete(ANNA, name) for name in ("A/b.txt", "A/Inside", "A")]
        for key in keys[:2]:
            self.refused("missing", store.untrash, ANNA, key)
        store.untrash(ANNA, a)
        for key in keys[:2]:
            store.untrash(ANNA, key)
        self.agree(store)

    def test_crossing(self):
        for source, dest in (("A/x.docx", "New/y.docx"), ("x.docx", "A/Sub/y.docx")):
            with self.subTest(source=source):
                store = self.make(source[0])
                store.make_folder(ANNA, "A")
                first = self.save(store, source)
                second = self.save(store, source, b"two", first, MAX)
                old = store.find(source)["id"]
                self.choose(**{store.find("A")["unit"]: {"who": [1]}})
                self.fill(store)
                before, rows = on_disk(store), journal(store)
                for start in (first, None):
                    facts = self.refused("exists", store.move, ANNA, source, dest, start)
                    self.assertEqual(facts, store.versions_of(source)["versions"][0])
                self.assertEqual((on_disk(store), journal(store)), (before, rows))
                store.move(ANNA, source, dest, second)
                new = store.find(dest)["id"]
                self.assertNotEqual(old, new)
                self.assertTrue((store.versions / old / "2").samefile(store.versions / new / "1"))
                [version] = store.versions_of(dest)["versions"]
                self.assertEqual((version["version"], version["who"]), ("1-" + new[:8] + "-3fc4ccfe", "Anna"))
                self.refused("missing", store.restore, ANNA, dest, first, version["version"])
                self.assertEqual(store.trash()["items"][0]["item"], old)
                self.assertEqual((store.versions / old / "1").read_bytes(), b"one")
                saved, deleted = journal(store)[-2:]
                self.assertEqual((saved["old_item"], saved["op"], deleted["op"]), (old, ANNA.op, ANNA.op))
                row, path, file = store.waiting()
                with file:
                    self.assertEqual((row["item"], path, file.read()), (new, dest, b"two"))
                self.agree(store)

    def test_crossing_requires_both_places(self):
        store = self.make()
        x = self.save(store, "A/x.txt")
        y = self.save(store, "y.txt")
        self.choose(**{store.find("A")["unit"]: {"who": [1]}})
        before = on_disk(store), journal(store)
        for source, dest, version in (("A/x.txt", "out.txt", x), ("y.txt", "A/new.txt", y)):
            with self.subTest(source=source):
                for start in ("old", version):
                    self.assertEqual(self.refused("missing", store.move, MAX, source, dest, start), {})
        self.assertEqual((on_disk(store), journal(store)), before)

    def test_undo_crossings(self):
        for reason in ("taken", "gone", "missing"):
            with self.subTest(reason=reason):
                store = self.make(reason)
                a = self.save(store, "A/a.txt")
                b = self.save(store, "b.txt")
                store.make_folder(ANNA, "B")
                first, second = [store.find(name)["unit"] for name in ("A", "B")]
                self.choose(**{first: {"who": [1, 2]}, second: {"who": [1, 2]}})
                since = self.now()
                store.move(ANNA, "A/a.txt", "out.txt", a)
                store.move(ANNA, "b.txt", "B/in.txt", b)
                if reason == "taken":
                    self.save(store, "A/a.txt", b"other", caller=MAX)
                elif reason == "gone":
                    store.delete(MAX, "A")
                else:
                    self.choose(**{first: {"who": [2]}, second: {"who": [1, 2]}})
                result = store.undo(ANNA, since)
                self.assertEqual(result["skipped"], [{"path": "out.txt", "code": reason}])
                self.assertEqual((result["left"], result["undone"]), (0, 2))
                self.assertEqual(module.label(store.find("b.txt")), b)
                self.assertFalse((store.files / "B/in.txt").exists())
                self.assertEqual((store.files / "out.txt").read_bytes(), b"one")
                with store.held(MAX):
                    self.assertIn("A/a.txt", [r["path"] for r in store.trash()["items"]])
                self.agree(store)

    def test_undo_two_crossings_of_one_file(self):
        for taken in (True, False):
            with self.subTest(taken=taken):
                store = self.make(str(taken))
                version = self.save(store, "A/a.txt")
                store.make_folder(ANNA, "B")
                self.choose(**{store.find(name)["unit"]: {"who": [1, 2]} for name in ("A", "B")})
                since = self.now()
                store.move(ANNA, "A/a.txt", "out.txt", version)
                store.move(ANNA, "out.txt", "B/in.txt", module.label(store.find("out.txt")))
                if taken:
                    self.save(store, "A/a.txt", b"other", caller=MAX)
                result = store.undo(ANNA, since)
                self.assertEqual((result["left"], result["undone"]), (0, 0 if taken else 3))
                self.assertEqual(result["skipped"], [{"path": "B/in.txt", "code": "taken"}] if taken else [])
                files = {"A/a.txt": b"other", "B/in.txt": b"one"} if taken else {"A/a.txt": b"one"}
                self.assertEqual(on_disk(store), {"A": None, "B": None} | files)
                self.agree(store)

    def test_cut_between_save_and_delete(self):
        for n in itertools.count(1):
            name = str(n)
            store = self.make(name)
            version = self.save(store, "A/x.txt")
            self.choose(**{store.find("A")["unit"]: {"who": [1]}})
            store.db.close()

            def work(arm):
                opened = self.make(name)
                arm()
                opened.move(ANNA, "A/x.txt", "out.txt", version)

            self.assertTrue(self.dies(n, work))
            db = sqlite3.connect(self.folder / name / "journal.sqlite")
            saved = db.execute("SELECT 1 FROM journal WHERE old_item IS NOT NULL").fetchone()
            db.close()
            store = self.make(name)
            self.agree(store)
            if saved:
                for path in ("A/x.txt", "out.txt"):
                    with store.read(path)[0] as file:
                        self.assertEqual(file.read(), b"one")
                break
            store.db.close()

    def test_list_changed_while_in_trash(self):
        store = self.make()
        self.save(store, "A/B/x.docx")
        unit = store.find("A")["unit"]
        self.choose(**{unit: {"who": [1, 2]}})
        store.delete(MAX, "A")
        write_people(self.folder / "people", state="removed")
        store.untrash(MAX, unit)
        write_people(self.folder / "people", since="a2")
        with store.held(MAX):
            for root in (store.files, store.text):
                acl = os.getxattr(root / "A/B", "system.posix_acl_access")
                self.assertEqual(int.from_bytes(acl[16:20], "little"), 20001)

    def test_room_after_restart(self):
        store = self.make()
        self.save(store, "A/Sub/x.docx")
        self.save(store, "outside")
        unit = store.find("A")["unit"]
        self.choose(**{unit: {"who": [1]}})
        with patch.object(os, "link", side_effect=OSError(28, "full")):
            self.refused("full", store.make_folder, ANNA, "A/new")
            store.db.close()
            store = self.make()
            people = self.folder / "people/names.json"
            people.write_text(json.dumps(store.people.read() | {"3": {"state": "active", "name": "Carol", "since": "c1"}}))
            self.choose(**{unit: {"who": [1, 3]}})
            self.refused("full", store.make_folder, ANNA, "A/Sub/new")
            self.refused("missing", store.make_folder, MAX, "A/Sub/new")
        self.refused("full", self.save, store, "A/new")
        store.delete(MAX, "outside")
        store.make_folder(ANNA, "A/Sub/new")
        self.agree(store)

    def test_apply_at_every_step(self):
        for before, after in (("everyone", {"who": [1, 2]}), ({"who": [1, 2]}, {"who": [1]}),
                              ({"who": [1]}, "everyone")):
            for n in itertools.count(1):
                name = str(n)
                store = self.make(name)
                self.save(store, "A/B/x.docx")
                unit = store.find("A")["unit"]
                self.choose(**{unit: before})
                self.fill(store)
                with store.held(ANNA):
                    pass
                held = {root / "A/B": os.open(root / "A/B", os.O_DIRECTORY) for root in (store.files, store.text)}
                store.db.close()
                self.choose(**{unit: after})
                cut = self.dies(n, lambda arm: (arm(), self.make(name)))
                store = self.make(name)
                self.agree(store)
                for path, fd in held.items():
                    if after != "everyone":
                        self.assertFalse(os.path.samefile(path, fd))
                    os.close(fd)
                for root in (store.files, store.text):
                    for directory, _, _ in os.walk(root / "A"):
                        if after == "everyone":
                            self.assertEqual(os.stat(directory).st_mode & 0o777, 0o750)
                            self.assertNotIn("system.posix_acl_access", os.listxattr(directory))
                        else:
                            acl = os.getxattr(directory, "system.posix_acl_access")
                            self.assertEqual([int.from_bytes(acl[i:i+4], "little") for i in range(16, len(acl)-24, 8)],
                                             [20000 + number for number in after["who"]])
                store.db.close()
                shutil.rmtree(self.folder / name)
                if not cut:
                    break

    def test_a_folder_without_a_row_is_closed(self):
        store = self.make()
        self.save(store, "Open/a.txt")
        self.save(store, "Closed/b.txt")
        self.save(store, "Closed/Deep/er/c.docx")
        self.save(store, "Open/Deep/d.docx")
        self.save(store, "root.txt")
        rows = dict(store.db.execute("SELECT unit, who FROM rights").fetchall())
        ids = {r["name"]: r["id"] for r in store.db.execute("SELECT * FROM item WHERE parent = 'root'")}
        self.assertEqual({r["unit"] for r in journal(store)}, {"root", ids["Open"], ids["Closed"]})
        self.assertEqual(rows, {"root": "everyone", ids["Open"]: "everyone", ids["Closed"]: "everyone"})
        store.db.execute("DELETE FROM rights WHERE unit IN ('root', ?)", (ids["Closed"],))
        closed, *visible = store.list()["items"]
        self.assertEqual(closed, {"name": "Closed", "folder": True, "locked": True, "canOpen": False})
        self.assertEqual([r["name"] for r in visible], ["Open", "root.txt"])
        for call in (store.list, store.read, lambda p: store.delete(ANNA, p), lambda p: self.save(store, p)):
            self.refused("missing", call, "Closed/b.txt")
        self.refused("missing", store.list, "Closed")
        store.db.close()
        again = self.make()
        for top in (again.files, again.text):
            modes = {name: oct((top / name).stat().st_mode & 0o777) for name in
                     ("Closed", "Closed/Deep", "Closed/Deep/er", "Open", "Open/Deep")}
            self.assertEqual(modes, {"Closed": "0o700", "Closed/Deep": "0o700", "Closed/Deep/er": "0o700",
                                     "Open": "0o750", "Open/Deep": "0o750"})


class Removal(Base):
    def test_only_active_people_change_anything(self):
        store = self.make()
        self.save(store, "a.txt")
        for state in ("adding", "resetting", "removed", "erasing", "erased"):
            write_people(self.folder / "people", state=state)
            self.refused("who", self.save, store, "b.txt")
            self.refused("who", store.make_folder, ANNA, "B")
            self.refused("who", store.delete, ANNA, "a.txt")
        self.refused("who", self.save, store, "b.txt", caller=ANNA._replace(number=3))
        self.assertEqual(on_disk(store), {"a.txt": b"one"})
        self.agree(store)

    def test_removed_while_the_bytes_arrive(self):
        store, people = self.make(), self.folder / "people"

        class Slow(io.BytesIO):
            def read(stream, size=-1):
                with open(people / "lock") as lock:
                    fcntl.flock(lock, fcntl.LOCK_EX)
                    write_people(people, state="removed")
                return super().read(size)

        self.refused("who", store.save, ANNA, "a.txt", Slow(b"late"), 4)
        self.assertEqual(on_disk(store), {})
        self.agree(store)

    def test_removed_and_taken_back_while_the_bytes_arrive(self):
        store, people = self.make(), self.folder / "people"

        class Slow(io.BytesIO):
            def read(stream, size=-1):
                write_people(people, state="removed")
                write_people(people, since="a2")
                return super().read(size)

        self.refused("who", store.save, ANNA, "a.txt", Slow(b"late"), 4)
        self.assertEqual(on_disk(store), {})
        store.save(ANNA._replace(since="a2"), "a.txt", io.BytesIO(b"new"), 3)
        self.agree(store)

    def test_remove_waits_for_the_change_being_made(self):
        store, seen = self.make(), []
        real = os.link

        def link(*args):
            with open(self.folder / "people" / "lock") as lock:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    seen.append("waits")
            return real(*args)

        with patch.object(module.os, "link", link):
            self.save(store, "a.txt")
        self.assertEqual(seen, ["waits"])
        with open(self.folder / "people" / "lock") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def test_an_erased_person_has_no_name(self):
        store = self.make()
        self.save(store, "a.txt")
        (self.folder / "people" / "names.json").write_text('{"2": {"name": "Max"}}')
        self.assertIsNone(store.list()["items"][0]["who"])


class Together(Base):
    def test_many_at_once(self):
        store = self.make()
        first, won = self.save(store, "a.txt"), []

        def work(n):
            self.save(store, f"New/{n}.txt", b"%d" % n)
            try:
                won.append(self.save(store, "a.txt", b"%d" % n, first))
            except Refused as refused:
                self.assertEqual(refused.code, "exists")

        threads = [threading.Thread(target=work, args=(n,)) for n in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual((len(won), len(store.list("New")["items"])), (1, 8))
        self.agree(store)


class Kill(Base):
    """A child process dies before its 1st, 2nd … nth call that changes the disk or the database.

    Reads are no steps, and of a transaction only its end is one: a death before any other statement
    leaves the same as a death before the next step.
    """

    # What is done, and the whole changes that it makes before the last one.
    SAVES = {
        "new file": [lambda t, s: t.save(s, "b.docx", b"two")],
        "new file in new folders": [lambda t, s: t.save(s, "X/Y/b.docx", b"two")],
        "replace": [lambda t, s: t.save(s, "A/a.docx", b"two", s.list("A")["items"][1]["version"], MAX)],
        "new folder": [lambda t, s: s.make_folder(ANNA, "N")],
        "delete a file": [lambda t, s: s.delete(ANNA, "A/a.docx")],
        "delete a folder": [lambda t, s: s.delete(ANNA, "A")],
        "delete an empty folder": [lambda t, s: s.delete(ANNA, "Empty")],
        "restore": [lambda t, s: s.restore(ANNA, "A/a.docx", *[s.versions_of("A/a.docx")["versions"][n]["version"] for n in (1, 0)])],
    }
    MOVES = {
        "move a file": [lambda t, s: s.move(ANNA, "A/a.docx", "Empty/b.docx")],
        "move into new folders": [
            lambda t, s: s.move(ANNA, "A/a.docx", "X/Y/a.docx"), lambda t, s: s.make_folder(ANNA, "X/Y"),
        ],
        "another ending": [lambda t, s: s.move(ANNA, "A/a.docx", "A/a.pdf")],
        "other letters": [lambda t, s: s.move(ANNA, "A/a.docx", "A/A.docx")],
        "move a folder": [lambda t, s: s.move(ANNA, "A/B", "A/D")],
        "move a folder to the top": [lambda t, s: s.move(ANNA, "A/B", "B")],
        "move a top folder into another": [lambda t, s: s.move(ANNA, "A", "Empty/A")],
    }
    RETURNS = {
        "a file from the trash": [lambda t, s: t.untrash(s, "t.docx")],
        "a folder from the trash": [lambda t, s: t.untrash(s, "T")],
        "a folder from the trash to the top": [lambda t, s: t.untrash(s, "In")],
    }

    def untrash(self, store, name):
        return store.untrash(ANNA, next(row["item"] for row in store.trash()["items"] if row["name"] == name))

    def start(self):
        """One store that every kill gets a copy of, with the hard links between its files and versions."""
        store = self.make("start")
        self.save(store, "A/a.docx", b"one", self.save(store, "A/a.docx", b"zero"))
        self.save(store, "A/B/c.docx")
        store.make_folder(ANNA, "Empty")
        for path in ("A/t.docx", "A/T/deep/in.docx", "A/T/on.docx", "Out/In/deep/in.docx"):
            self.save(store, path, path.encode())
        self.fill(store)
        for path in ("A/t.docx", "A/T", "Out/In", "Out"):
            store.delete(ANNA, path)
        self.known = {row["id"]: row["name"] for row in store.db.execute("SELECT * FROM item")}
        store.db.close()

    def act(self, act, name):
        """Dying while the store opens is a test of its own; so the steps are those of the change."""
        def work(arm):
            store = self.make(name)
            arm()
            act(self, store)
        return work

    def reopen(self, name):
        """The start after a kill, from where it looks at what was cut off."""
        def work(arm):
            settle = Store.settle
            with patch.object(Store, "settle", lambda store: (arm(), settle(store))[1]):
                self.make(name)
        return work

    def again(self, name):
        subprocess.run(["cp", "-a", self.folder / "start", self.folder / name], check=True)

    def seen(self, name):
        """All of it: the tree, every version ever, the trash and the journal. No top folder stayed closed."""
        store = self.make(name)
        self.agree(store)
        for row in store.list()["items"]:
            for top in (store.files / row["name"], store.text / row["name"]):
                if row["folder"] and top.exists():
                    self.assertEqual(top.stat().st_mode & 0o777, 0o750, top)
        versions = {
            (path.parent.name if path.parent.name in self.known else "new", path.name): path.read_bytes()
            for path in store.versions.glob("*/*")
        }
        rows = tuple(
            (row["action"], row["actor"], self.known.get(row["item"], "new"), self.known.get(row["old_parent"], "new"),
             row["old_path"], row["new_path"], row["old_version"], row["new_version"])
            for row in journal(store)
        )
        trash = [(row["name"], store.place_of(store.item(row["item"]))) for row in store.trash()["items"]]
        state = on_disk(store), rows, versions, trash
        store.db.close()
        return state

    def starts(self, name, state):
        """The start after a kill dies as well, at each of its steps, each time from what the kill left. How many."""
        step, cut = 1, True
        while cut:
            again = f"{name}, start {step}"
            subprocess.run(["cp", "-a", self.folder / name, self.folder / again], check=True)
            cut = self.dies(step, self.reopen(again))
            self.assertEqual(self.seen(again), state, again)
            shutil.rmtree(self.folder / again)
            step += cut
        return step - 1

    def none_open_without_a_row(self, name):
        db = sqlite3.connect(self.folder / name / "journal.sqlite")
        rows = db.execute("SELECT name FROM item JOIN rights USING (unit) WHERE parent = 'root'").fetchall()
        db.close()
        for tree in ("files", "text"):
            for top in (self.folder / name / tree).iterdir():
                # A copy at the top belongs to a file there, not to a folder. What was open before may stay open.
                if top.is_dir() and not (top / "text.txt").is_file() and top.stat().st_mode & 0o050:
                    if top.name not in self.known.values():
                        self.assertIn((top.name,), rows, tree)

    def copies_fit(self, name, visible, held, all_there):
        """What an agent finds beside the files at this moment, also one that stands in a copy's folder."""
        root, found = self.folder / name / "text", {}
        for copy in root.rglob("text.txt"):
            found[str(copy.parent.relative_to(root))] = said = copy.read_text().split("\n")[1]
            if said != copies.WAITING:
                self.assertEqual(said.encode(), visible.get(str(copy.parent.relative_to(root)), b"no such file"), copy)
        try:
            with open(os.open("text.txt", os.O_RDONLY, dir_fd=held)) as file:
                said = file.read().split("\n")[1]
            if said != copies.WAITING:  # the folder may have moved with its file
                self.assertIn(said.encode(), visible.values())
        except FileNotFoundError:
            pass
        if all_there:
            self.assertLessEqual({path for path, data in visible.items() if data is not None}, set(found))

    def test_saves_and_deletes_at_every_step(self):
        self.at_every_step(self.SAVES)

    def test_moves_at_every_step(self):
        self.at_every_step(self.MOVES)

    def test_returns_at_every_step(self):
        self.at_every_step(self.RETURNS)

    def at_every_step(self, actions):
        self.start()
        for action, (act, *earlier) in actions.items():
            with self.subTest(action):
                states = []
                for number, change in enumerate((None, *earlier, act)):
                    name = f"{action}, whole {number}"
                    self.again(name)
                    if change:
                        self.assertFalse(self.dies(10**9, self.act(change, name)))
                    states.append(self.seen(name))
                self.assertEqual(len({str(state[0]) for state in states}), len(states))
                ends, step, died, starts = set(), 0, True, 0
                while died:
                    step += 1
                    name = f"{action} {step}"
                    self.again(name)
                    held = os.open(self.folder / name / "text/A/a.docx", os.O_RDONLY)
                    died = self.dies(step, self.act(act, name))
                    visible = {
                        str(p.relative_to(self.folder / name / "files")): None if p.is_dir() else p.read_bytes()
                        for p in (self.folder / name / "files").rglob("*")
                    }
                    [state] = [state for state in states if state[0] == visible] or [None]
                    self.assertIsNotNone(state, f"seen after dying at {step}: {visible}")
                    self.none_open_without_a_row(name)
                    leaves = action.startswith(("delete", "move", "another", "other"))
                    self.copies_fit(name, visible, held, not leaves)
                    os.close(held)
                    starts += self.starts(name, state)
                    self.assertEqual(self.seen(name), state, step)
                    ends.add(state[1])
                    shutil.rmtree(self.folder / name)
                self.assertEqual(ends, {state[1] for state in states})
                print(f"{action}: killed at each of {step - 1} steps, and {starts} starts after it")

    def test_an_undo_at_every_step(self):
        """The same command goes on after a kill, and ends as if there had been none."""
        self.start()
        store = self.make("start")
        before, since = on_disk(store), Undo.now(self)
        store.move(ANNA, "A/a.docx", "New/a.docx")
        self.save(store, "New/a.docx", b"two", module.label(store.find("New/a.docx")))
        store.move(ANNA, "A/B", "B")
        store.delete(ANNA, "New")
        self.save(store, "A/a.docx", b"another")
        self.untrash(store, "T")
        store.delete(ANNA, "Empty")
        self.fill(store)
        self.known = {row["id"]: row["name"] for row in store.db.execute("SELECT * FROM item")}
        store.db.close()

        def undo(_, store):
            while not store.undo(ANNA, since)["finished"]:
                pass

        self.again("whole")
        self.assertFalse(self.dies(10**9, self.act(undo, "whole")))
        whole = self.seen("whole")
        self.assertEqual(whole[0], before)
        step, died, starts = 0, True, 0
        while died:
            step += 1
            name = f"undo {step}"
            self.again(name)
            died = self.dies(step, self.act(undo, name))
            self.none_open_without_a_row(name)
            left = f"{name}, left"
            subprocess.run(["cp", "-a", self.folder / name, self.folder / left], check=True)
            starts += self.starts(left, self.seen(name))
            shutil.rmtree(self.folder / left)
            # Every third goes on dying, later every time, until it gets through.
            more = 1 if step % 3 else step
            while died and step % 3 == 0 and self.dies(more, self.act(undo, name)):
                more += 7
            self.assertFalse(self.dies(10**9, self.act(undo, name)))
            self.assertEqual(self.seen(name), whole, step)
            shutil.rmtree(self.folder / name)
        print(f"undo: killed at each of {step - 1} steps, and {starts} starts after it")

    def test_publishing_at_every_step(self):
        step, died = 0, True
        while died:
            step += 1
            name = f"publish {step}"
            store = self.make(name)
            self.save(store, "A/a.docx")
            self.save(store, "b.docx")
            shutil.rmtree(store.text / "A")
            store.db.close()
            died = self.dies(step, lambda arm: (arm(), self.fill(self.make(name))))
            store = self.make(name)
            self.agree(store)
            self.fill(store)
            self.agree(store)
            self.assertEqual([r["state"] for r in store.db.execute("SELECT state FROM text")], ["ready"] * 2)
            store.db.close()
            shutil.rmtree(self.folder / name)
        print(f"publish: killed at each of {step - 1} steps")

    def test_every_tree_is_its_own(self):
        """No link and no mount at any depth. Else the start refuses, and nothing at all has changed."""

        def seen(root):
            """Every place by itself: its kind and mode, which one it is, and what it holds."""
            return {
                str(path): (
                    path.lstat().st_mode, path.lstat().st_ino,
                    os.readlink(path) if path.is_symlink() else path.read_bytes() if path.is_file() else None,
                )
                for path in (root, *root.rglob("*"))
            }

        def link(place, target):
            return lambda root: ((root / place).rename(root / "away"), (root / place).symlink_to(target))

        trees = ("files", "text", "versions", "incoming")
        # What is done to the company, where another place is mounted, and the tree that is named.
        cases = [(link(tree, other), None, tree) for tree, other in itertools.permutations(trees, 2)]
        cases += [(None, tree, tree) for tree in trees]
        cases += [
            (link("text/b.docx", "../files"), None, "text"),
            (link("text/b.docx", "../files/A"), None, "text"),
            (link("text/A/B", "../../files/A/B"), None, "text"),
            (link("text/A/B/C/a.docx", "../../../../files"), None, "text"),
            (link("text/b.docx/text.txt", "../../files/text.txt"), None, "text"),
            (link("text/A", "../files/A"), None, "text"),
            (link("files/A", "../versions"), None, "files"),
            (link("files/A/B", "../../versions"), None, "files"),
            (link("files/text.txt", "../journal.sqlite"), None, "files"),
            (lambda root: (root / "incoming/left").symlink_to("../files"), None, "incoming"),
            (lambda root: (root / "versions/more").symlink_to("../files"), None, "versions"),
            (lambda root: os.mkfifo(root / "text/A/pipe"), None, "text"),
            (None, "text/b.docx", "text"),
            (None, "text/A/B/C", "text"),
            (None, "text/b.docx/text.txt", "text"),
            (None, "files/A/a folder", "files"),
        ]
        for number, (change, mounted, tree) in enumerate(cases):
            store = self.make(f"own {number}")
            for path in ("text.txt", "b.docx", "A/text.txt", "A/B/text.txt", "A/B/C/a.docx", "A/a folder/notes.txt"):
                self.save(store, path, b"a note")
            self.fill(store)
            store.db.execute("DELETE FROM rights")
            store.db.close()
            root = self.folder / f"own {number}"
            for folder in trees:
                (root / folder).chmod(0o711)
            if change:
                change(root)
            mounts = self.folder / "mounts"
            places = [root, root / "files.old", *([root / mounted] if mounted else [])]
            lines = (str(place.resolve()).replace(" ", "\\040") for place in places)
            mounts.write_text("".join(f"30 24 8:1 /x {line} rw - xfs /dev/x rw\n" for line in lines))
            before = seen(root)
            with self.subTest(f"{number}: {mounted or [str(p.relative_to(root)) for p in root.rglob('*') if p.is_symlink()]}"):
                try:
                    with patch.object(module, "MOUNTS", mounts, create=True):
                        self.make(root.name)
                    said = "started"
                except OSError as error:
                    said = str(error)
                self.assertEqual(seen(root), before, said)
                self.assertTrue(said.startswith(f"{tree} is not a tree of its own"), said)

    def test_a_tree_of_its_own_is_accepted(self):
        """The company itself may be mounted, and so may what lies beside its trees."""
        store = self.make()
        self.save(store, "A/a.docx")
        mounts = self.folder / "mounts"
        mounts.write_text("".join(f"30 24 8:1 / {self.folder.resolve()}/{place} rw - xfs /dev/x rw\n" for place in ("company", "company/text2", "company/files.old")))
        with patch.object(module, "MOUNTS", mounts):
            self.agree(self.make())

    def test_the_start_at_every_step(self):
        """Copies are missing, too many and old, and a folder has to be closed."""
        step, died = 0, True
        while died:
            step += 1
            name = f"start {step}"
            store = self.make(name)
            for path in ("A/B/C/a.docx", "O/P/o.docx", "b.docx", "old.docx", "was a file.docx/new.pdf", "was a folder.docx"):
                self.save(store, path)
            self.fill(store)
            shutil.rmtree(store.text / "O")
            (store.text / "b.docx" / "text.txt").unlink()
            (store.text / "old.docx" / "text.txt").write_text("File 1, version 1\nold text\n")
            shutil.copytree(store.text / "A", store.text / "Gone")
            # From a time when these names stood for something else.
            shutil.copy(store.text / "A/B/C/a.docx/text.txt", store.text / "was a file.docx")
            shutil.copy(store.text / "A/B/C/a.docx/text.txt", store.text / "A/B/b.docx")
            (store.text / "was a folder.docx/text.txt").unlink()
            shutil.copytree(store.text / "A/B/C/a.docx", store.text / "was a folder.docx/text.txt")
            store.db.execute("DELETE FROM rights WHERE unit = (SELECT id FROM item WHERE name = 'A')")
            store.db.close()
            died = self.dies(step, lambda arm: (arm(), self.make(name)))
            tops = [self.folder / name / tree / "A" for tree in ("files", "text")]
            closed = [not folder.stat().st_mode & 0o070 for top in tops for folder in (top, top / "B", top / "B/C")]
            if any(closed[1:3] + closed[4:]):
                self.assertTrue(closed[0] and closed[3], f"further down before the top, at {step}")
            store = self.make(name)
            self.agree(store)
            for top in tops:
                for folder in (top, top / "B", top / "B/C"):
                    self.assertEqual(folder.stat().st_mode & 0o777, 0o700)
            self.fill(store)
            self.agree(store)
            store.db.close()
            shutil.rmtree(self.folder / name)
        print(f"start: killed at each of {step - 1} steps")


if __name__ == "__main__":
    unittest.main()
