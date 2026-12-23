"""The folder on disk: saves, versions, trash, journal, rights, removal and a kill at every step."""
import fcntl
import hashlib
import io
import itertools
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import copies
import store as module
from names import Refused
from store import Caller, People, Store

ANNA, MAX = Caller(1, "a1", "op-anna", "thr_a"), Caller(2, "m1", "op-max", None)
STEPS = ("chmod", "fchmod", "fsync", "link", "mkdir", "rename", "rmdir", "unlink")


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
        self.assertEqual({store.text, *store.text.rglob("*")}, places)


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
        self.save(store, "A/B/c.txt")
        self.save(store, "A/B/c.docx")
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
        fixed = os.statvfs_result((*left[:3], 1000 // left.f_frsize + 1, 1000 // left.f_frsize + 1, *left[5:]))
        with patch.object(module.os, "statvfs", return_value=fixed):
            store.spare_bytes = fixed.f_bavail * fixed.f_frsize - 1000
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
        self.assertEqual([r["name"] for r in store.list()["items"]], ["Open", "root.txt"])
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
    """A child process dies before its 1st, 2nd … nth call to the disk or the database."""

    ACTIONS = {
        "new file": lambda t, s: t.save(s, "b.docx", b"two"),
        "new file in new folders": lambda t, s: t.save(s, "X/Y/b.docx", b"two"),
        "replace": lambda t, s: t.save(s, "A/a.docx", b"two", s.list("A")["items"][1]["version"], MAX),
        "new folder": lambda t, s: s.make_folder(ANNA, "N"),
        "delete a file": lambda t, s: s.delete(ANNA, "A/a.docx"),
        "delete a folder": lambda t, s: s.delete(ANNA, "A"),
        "delete an empty folder": lambda t, s: s.delete(ANNA, "Empty"),
    }

    def dies(self, step, work):
        """Runs `work` in a child that stops at `step`. True when it died, False when it got through."""
        child = os.fork()
        if not child:
            code = 1
            try:
                left = [step]

                def count():
                    left[0] -= 1
                    if not left[0]:
                        os._exit(9)

                class Counting(sqlite3.Connection):
                    def execute(self, *args):
                        count()
                        return super().execute(*args)

                def counted(real):
                    def call(*args, **more):
                        count()
                        return real(*args, **more)
                    return call

                def arm():
                    for name in STEPS:
                        setattr(os, name, counted(getattr(os, name)))
                    connect = sqlite3.connect
                    module.sqlite3.connect = lambda *a, **m: connect(*a, factory=Counting, **m)

                work(arm)
                code = 0
            finally:
                os._exit(code)
        code = os.waitstatus_to_exitcode(os.waitpid(child, 0)[1])
        self.assertIn(code, (0, 9))
        return code == 9

    def start(self, name):
        store = self.make(name)
        self.save(store, "A/a.docx")
        self.save(store, "A/B/c.docx")
        store.make_folder(ANNA, "Empty")
        self.fill(store)
        store.db.close()

    def seen(self, name):
        store = self.make(name)
        self.agree(store)
        state = on_disk(store), len(journal(store))
        store.db.close()
        return state

    def none_open_without_a_row(self, name):
        db = sqlite3.connect(self.folder / name / "journal.sqlite")
        rows = db.execute("SELECT name FROM item JOIN rights USING (unit) WHERE parent = 'root'").fetchall()
        db.close()
        for tree in ("files", "text"):
            for top in (self.folder / name / tree).iterdir():
                # A copy at the top belongs to a file there, not to a folder.
                if top.is_dir() and not (top / "text.txt").is_file() and top.stat().st_mode & 0o050:
                    self.assertIn((top.name,), rows, tree)

    def copies_fit(self, name, visible, held, deleting):
        """What an agent finds beside the files at this moment, also one that stands in a copy's folder."""
        root, found = self.folder / name / "text", {}
        for copy in root.rglob("text.txt"):
            found[str(copy.parent.relative_to(root))] = copy.read_text()
        try:
            with open(os.open("text.txt", os.O_RDONLY, dir_fd=held)) as file:
                found["A/a.docx", "held"] = file.read()
        except FileNotFoundError:
            pass
        for path, text in found.items():
            said = text.split("\n")[1]
            if said != copies.WAITING:
                path = path if isinstance(path, str) else path[0]
                self.assertEqual(said.encode(), visible.get(path, b"no such file"), path)
        if not deleting:
            self.assertLessEqual({path for path, data in visible.items() if data is not None}, set(found))

    def test_at_every_step(self):
        for action, act in self.ACTIONS.items():
            with self.subTest(action):
                self.start(action)
                before = self.seen(action)

                def work(arm, name):
                    arm()
                    act(self, self.make(name))

                self.assertFalse(self.dies(10**9, lambda arm: work(arm, action)))
                after = self.seen(action)
                self.assertNotEqual(before, after)
                ends, step, died = set(), 0, True
                while died:
                    step += 1
                    name = f"{action} {step}"
                    self.start(name)
                    held = os.open(self.folder / name / "text/A/a.docx", os.O_RDONLY)
                    died = self.dies(step, lambda arm: work(arm, name))
                    visible = {
                        str(p.relative_to(self.folder / name / "files")): None if p.is_dir() else p.read_bytes()
                        for p in (self.folder / name / "files").rglob("*")
                    }
                    self.assertIn(visible, (before[0], after[0]), f"seen after dying at {step}")
                    self.none_open_without_a_row(name)
                    self.copies_fit(name, visible, held, action.startswith("delete"))
                    os.close(held)
                    again = 0
                    if died and step % 3 == 0:
                        # The start after it dies too, one step later every time, until one gets through.
                        while self.dies(again + 1, lambda arm: (arm(), self.make(name))):
                            again += 1
                    ended = self.seen(name)
                    self.assertEqual(ended, after if visible == after[0] else before, f"{step}, {again}")
                    ends.add(ended[1])
                    shutil.rmtree(self.folder / name)
                self.assertEqual(ends, {before[1], after[1]})
                print(f"{action}: killed at each of {step - 1} steps")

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
