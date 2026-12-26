"""How long things are kept. Time passes by making every moment in the database older."""
import os
import sqlite3
import subprocess
import sys
import unittest
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_store import ANNA, MAX, Base, in_database, on_disk

import clean
import store as module

BLOCK = 1 << 12


class Kept(Base):
    def setUp(self):
        super().setUp()
        self.disk(bytes_free=50, files_free=50)
        patched = patch.object(module.os, "statvfs", lambda _: self.left)
        patched.start()
        self.addCleanup(patched.stop)

    def disk(self, bytes_free, files_free, size=100):
        """The folder has room for so many blocks and files."""
        self.left = os.statvfs_result((BLOCK, BLOCK, size, bytes_free, bytes_free, size, files_free, files_free, 0, 255))

    def make(self, name="company"):
        # The disk of these tests is too small for a stage. Only the clean-up looks at it.
        return super().make(name, spare_bytes=-(1 << 40), spare_files=-(1 << 40))

    def pass_days(self, store, days):
        """Everything so far happened so many days earlier."""
        def earlier(time):
            return time and module.moment(datetime.fromisoformat(time) - timedelta(days=days))

        store.db.create_function("earlier", 1, earlier)
        for table, *columns in (
            ("journal", "time"), ("version", "time"), ("item", "trashed"), ("undo", "time", "since", "finished"),
        ):
            store.db.execute(f"UPDATE {table} SET " + ", ".join(f"{one} = earlier({one})" for one in columns))
        return earlier

    def replace(self, store, path, data, caller=ANNA):
        return self.save(store, path, data, module.label(store.find(path)), caller)

    def many(self, store, path, count):
        """So many versions of one file; each holds its number."""
        version = None
        for number in range(1, count + 1):
            version = self.save(store, path, b"%d" % number, version)

    def numbers(self, store, path):
        """The versions that are left, by the list and by what is in them."""
        numbers = [int(one["version"].split("-")[0]) for one in store.versions_of(path)["versions"]]
        kept = store.versions / store.find(path)["id"]
        self.assertEqual(sorted(int(one.name) for one in kept.iterdir()), sorted(numbers))
        return sorted(numbers)

    def names(self, store):
        """Of every item there is, in the trash too."""
        return sorted(row["name"] for row in store.db.execute("SELECT name FROM item"))

    def cite(self, store, path, number):
        store.db.execute("INSERT INTO cited VALUES (?, ?)", (store.find(path)["id"], number))

    def clean(self, store):
        files, alone = on_disk(store), store.alone

        def rows():
            return sum(store.db.execute(f"SELECT count(*) FROM {one}").fetchone()[0] for one in ("item", "version"))

        @contextmanager
        def counted():
            with alone() as db:
                before = rows()
                yield db
                self.assertLessEqual(before - rows(), clean.PIECE, "more rows in one hold of the lock")

        with patch.object(store, "alone", counted):
            clean.once(store)
        self.assertEqual(on_disk(store), files)
        self.assertEqual(store.db.execute("SELECT count(*) FROM gone").fetchone()[0], 0)
        self.agree(store)


class Versions(Kept):
    def test_upload(self):
        store = self.make()
        self.save(store, "old.txt")
        store.delete(ANNA, "old.txt")
        self.pass_days(store, 31)
        job_code = "import fcntl,sys; f=open(sys.argv[1]); fcntl.flock(f, fcntl.LOCK_SH); print('ready', flush=True); input()"
        with subprocess.Popen([sys.executable, "-c", job_code, store.file.with_name("copying")],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE) as job:
            try:
                self.assertEqual(job.stdout.readline(), b"ready\n")
                with patch("subprocess.run", **{"return_value.stdout": "yes\n"}), patch("time.sleep"), \
                        self.assertRaises(StopIteration), patch.object(store.tight, "wait", side_effect=[None]) as wait:
                    clean.run(store)
                wait.assert_called_with(3600)
                self.assertEqual(self.names(store), ["old.txt"])
            finally:
                job.kill()
        self.clean(store)
        self.assertEqual(self.names(store), [])

    def test_existing_journal(self):
        root = self.folder / "company"
        root.mkdir()
        db = sqlite3.connect(root / "journal.sqlite")
        db.execute("""CREATE TABLE version (
          item TEXT NOT NULL, number INTEGER NOT NULL, sha256 TEXT NOT NULL, size INTEGER NOT NULL,
          time TEXT NOT NULL, actor TEXT NOT NULL, PRIMARY KEY (item, number))""")
        db.close()
        store = self.make()
        self.many(store, "a.txt", 2)
        self.pass_days(store, 31)
        self.disk(0, 0)
        self.clean(store)
        self.assertEqual(self.numbers(store, "a.txt"), [2])

    def test_the_last_hundred_stay(self):
        for piece in (clean.PIECE, 2):
            with self.subTest(piece), patch.object(clean, "PIECE", piece):
                store = self.make(f"by {piece}")
                self.many(store, "a.txt", 105)
                self.many(store, "b.txt", 100)
                self.pass_days(store, 29)
                self.replace(store, "a.txt", b"106")
                self.clean(store)
                self.assertEqual(self.numbers(store, "a.txt"), list(range(1, 107)))
                self.pass_days(store, 2)
                self.clean(store)
                self.assertEqual(self.numbers(store, "a.txt"), list(range(7, 107)))
                self.assertEqual(self.numbers(store, "b.txt"), list(range(1, 101)))

    def test_the_age_counts_from_the_replacement(self):
        """A file from long ago that was overwritten yesterday comes back, also from the fullest folder."""
        store = self.make()
        self.many(store, "a.txt", 2)
        self.pass_days(store, 90)
        self.replace(store, "a.txt", b"3")
        self.pass_days(store, 1)
        self.disk(0, 0)
        self.clean(store)
        self.assertEqual(self.numbers(store, "a.txt"), [2, 3])
        store.restore(ANNA, "a.txt", *[store.versions_of("a.txt")["versions"][n]["version"] for n in (1, 0)])
        self.assertEqual(on_disk(store), {"a.txt": b"2"})

    def test_more_goes_only_for_the_room(self):
        """Down to four fifths of the bytes and of the files, what was replaced longest ago first."""
        store = self.make()
        for days, path in ((20, "b.txt"), (20, "a.txt"), (31, "c.txt")):
            self.many(store, path, 3)
            self.pass_days(store, days)
        self.many(store, "new.txt", 3)
        for free, left in (
            ((20, 20), 3 * [[1, 2, 3]]), ((19, 20), [[2, 3], [1, 2, 3], [1, 2, 3]]),
            ((20, 18), [[3], [2, 3], [1, 2, 3]]), ((0, 0), 3 * [[3]]),
        ):
            self.disk(*free)
            self.clean(store)
            self.assertEqual([self.numbers(store, path) for path in ("b.txt", "a.txt", "c.txt")], left, free)
        self.assertEqual(self.numbers(store, "new.txt"), [1, 2, 3])

    def test_what_leaves_anyway_makes_room_too(self):
        store = self.make()
        self.many(store, "a.txt", 3)
        self.save(store, "gone.txt")
        store.delete(ANNA, "gone.txt")
        self.many(store, "many.txt", 102)
        self.pass_days(store, 31)
        self.disk(17, 17)
        self.clean(store)
        self.assertEqual((self.numbers(store, "a.txt"), len(self.numbers(store, "many.txt"))), ([1, 2, 3], 100))

    def test_a_cited_one_stays(self):
        store = self.make()
        self.many(store, "a.txt", 103)
        self.cite(store, "a.txt", 2)
        self.pass_days(store, 31)
        self.disk(0, 0, size=1000)
        self.clean(store)
        self.assertEqual(self.numbers(store, "a.txt"), [2, 103])


class Trash(Kept):
    def test_thirty_days(self):
        for piece in (clean.PIECE, 1):
            with self.subTest(piece), patch.object(clean, "PIECE", piece):
                store = self.make(f"by {piece}")
                self.many(store, "A/B/C/a.docx", 3)
                self.save(store, "A/early.txt")
                self.save(store, "Stays/early.txt")
                self.save(store, "Stays/on.txt")
                for path in ("A/early.txt", "Stays/early.txt"):
                    store.delete(ANNA, path)
                self.pass_days(store, 2)
                store.delete(ANNA, "A")
                self.pass_days(store, 29)
                self.disk(0, 0)
                self.clean(store)
                # What was deleted by itself before goes by itself; its folder can still come back.
                self.assertEqual(self.names(store), ["A", "B", "C", "Stays", "a.docx", "on.txt"])
                self.assertEqual([row["name"] for row in store.trash()["items"]], ["A"])
                self.pass_days(store, 2)
                self.assertEqual(store.trash()["items"], [])
                self.clean(store)
                self.assertEqual(self.names(store), ["Stays", "on.txt"])
                self.assertEqual(store.db.execute("SELECT count(*) FROM rights").fetchone()[0], 2)
                self.assertEqual({row["action"] for row in store.db.execute("SELECT * FROM journal")}, {"save", "folder", "delete"})

    def test_a_cited_one_stays_with_its_folders(self):
        store = self.make()
        self.many(store, "A/B/a.docx", 3)
        self.save(store, "A/B/b.docx")
        self.save(store, "A/C/c.docx")
        self.cite(store, "A/B/a.docx", 2)
        store.delete(ANNA, "A")
        [row] = store.trash()["items"]
        self.pass_days(store, 31)
        self.clean(store)
        self.assertEqual(self.names(store), ["A", "B", "a.docx"])
        self.assertEqual([file.read_bytes() for file in store.versions.glob("*/*")], [b"2"])
        self.assertEqual(store.trash()["items"], [])
        self.refused("missing", store.untrash, ANNA, row["item"])
        # It goes once nothing cites it.
        store.db.execute("DELETE FROM cited")
        self.clean(store)
        self.assertEqual((self.names(store), list(store.versions.iterdir())), ([], []))


class Needed(Kept):
    """An undo that was cut off finds everything it needs, for 30 days from its first call."""

    def begin(self, store, since):
        with patch.object(module, "STRETCH", 0):
            self.assertIsNone(store.undo(ANNA, since)["finished"])

    def test_the_old_parent_in_the_trash(self):
        store = self.make()
        self.save(store, "A/x.txt", caller=MAX)
        store.delete(MAX, "A/x.txt")
        [row] = store.trash()["items"]
        store.delete(MAX, "A")
        self.save(store, "old.txt", caller=MAX)
        store.delete(MAX, "old.txt")
        self.pass_days(store, 29)
        since = self.now()
        store.untrash(ANNA, row["item"])
        self.save(store, "new.txt")  # a target without an old parent
        self.begin(store, since)
        since = self.pass_days(store, 2)(since)
        self.clean(store)
        self.assertNotIn("old.txt", self.names(store))
        self.assertEqual((store.undo(ANNA, since)["skipped"], on_disk(store)), ([], {}))

    def test_a_version_does_not_scan_all_targets(self):
        store = self.make()
        self.many(store, "a.txt", 2)
        self.begin(store, self.now())
        with store.together():
            store.db.executemany("INSERT INTO undo_item (run,item,first,was,path) VALUES (1,?,1,'none',?)",
                                 ((str(i), str(i)) for i in range(1000)))
        with store.beside() as db:
            db.set_progress_handler(lambda: 1, 1000)
            self.assertEqual(db.execute(clean.LEAVES, (store.find("a.txt")["id"], 1)).rowcount, 1)

    def test_an_old_version(self):
        store = self.make()
        self.many(store, "a.txt", 2)
        since = self.now()
        for number in range(3, 105):
            self.replace(store, "a.txt", b"%d" % number)
        since = self.pass_days(store, 29)(since)
        self.begin(store, since)
        since = self.pass_days(store, 2)(since)
        self.disk(0, 0, size=1000)
        self.clean(store)
        self.assertEqual(self.numbers(store, "a.txt"), [2, 104])
        result = store.undo(ANNA, since)
        self.assertEqual((result["undone"], result["skipped"], on_disk(store)), (1, [], {"a.txt": b"2"}))
        # Finished, it needs nothing any more; its answer stays the same.
        self.clean(store)
        self.assertEqual(self.numbers(store, "a.txt"), [104, 105])
        self.assertEqual(store.undo(ANNA, since), result)

    def test_a_folder_from_the_trash(self):
        store = self.make()
        self.save(store, "A/B/a.docx", b"a", caller=MAX)
        self.save(store, "A/b.docx", b"b", caller=MAX)
        before, since = on_disk(store), self.now()
        store.delete(ANNA, "A/B/a.docx")
        store.delete(ANNA, "A")
        since = self.pass_days(store, 29)(since)
        self.begin(store, since)
        since = self.pass_days(store, 2)(since)
        self.clean(store)
        result = store.undo(ANNA, since)
        self.assertEqual((result["skipped"], on_disk(store)), ([], before))

    def test_a_folder_that_a_colleague_deleted(self):
        """It waits too, with the file in it: the undo can still say why it leaves the file alone."""
        store = self.make()
        self.save(store, "A/a.txt", caller=MAX)
        since = self.now()
        self.replace(store, "A/a.txt", b"two")
        store.delete(MAX, "A")
        since = self.pass_days(store, 29)(since)
        self.begin(store, since)
        since = self.pass_days(store, 2)(since)
        self.clean(store)
        result = store.undo(ANNA, since)
        self.assertEqual(([one["code"] for one in result["skipped"]], result["left"]), (["gone"], 0))

    def test_a_finished_one_keeps_nothing_in_the_trash(self):
        store = self.make()
        self.save(store, "a.txt", caller=MAX)
        since = self.now()
        store.delete(ANNA, "a.txt")
        self.save(store, "a.txt", b"another", caller=MAX)
        since = self.pass_days(store, 29)(since)
        self.assertEqual([one["code"] for one in store.undo(ANNA, since)["skipped"]], ["taken"])
        self.pass_days(store, 2)
        self.clean(store)
        self.assertEqual(self.names(store), ["a.txt"])

    def test_not_for_ever(self):
        store = self.make()
        self.many(store, "a.txt", 2)
        since = self.now()
        self.replace(store, "a.txt", b"3")
        self.save(store, "b.txt")
        store.delete(ANNA, "b.txt")
        self.begin(store, since)
        since = self.pass_days(store, 31)(since)
        self.disk(0, 0)
        self.clean(store)
        self.assertEqual((self.numbers(store, "a.txt"), self.names(store)), ([3], ["a.txt"]))
        self.assertEqual([store.db.execute(f"SELECT count(*) FROM {one}").fetchone()[0] for one in ("undo", "undo_item")], [0, 0])
        self.refused("time", store.undo, ANNA, since)


class CutOff(Kept):
    def test_killed_at_every_step(self):
        """What stays is there after any cut; the next start and the next clean-up do the rest, also cut off themselves."""
        store = self.make("start")
        self.many(store, "A/a.docx", 103)
        self.many(store, "b.txt", 3)
        self.cite(store, "b.txt", 1)
        for path in ("T/U/a.docx", "T/b.docx", "c.txt"):
            self.save(store, path)
        for path in ("T", "c.txt"):
            store.delete(ANNA, path)
        self.pass_days(store, 31)
        self.fill(store)
        store.db.close()
        self.disk(20, 20)

        def again(name):
            subprocess.run(["cp", "-a", self.folder / "start", self.folder / name], check=True)

        def cleans(name):
            def work(arm):
                store = self.make(name)
                arm()
                clean.once(store)
            return work

        def starts(name):
            def work(arm):
                sweep = module.Store.sweep
                with patch.object(module.Store, "sweep", lambda store: (arm(), sweep(store))[1]):
                    self.make(name)
            return work

        def seen(name):
            store = self.make(name)
            self.agree(store)
            found = on_disk(store), self.names(store), self.numbers(store, "A/a.docx"), self.numbers(store, "b.txt")
            store.db.close()
            return found

        again("whole")
        before = seen("whole")
        self.assertFalse(self.dies(10**9, cleans("whole")))
        whole = seen("whole")
        self.assertEqual(whole, (before[0], ["A", "a.docx", "b.txt"], list(range(4, 104)), [1, 2, 3]))
        step, died, cut = 0, True, 0
        while died:
            step += 1
            name = f"step {step}"
            again(name)
            died = self.dies(step, cleans(name))
            db = module.sqlite3.connect(self.folder / name / "journal.sqlite")
            for item, number in db.execute("SELECT item, number FROM version"):
                self.assertTrue((self.folder / name / "versions" / item / str(number)).exists(), "a row without its file")
            left = db.execute("SELECT count(*) FROM gone").fetchone()[0]
            db.close()
            if left:
                start = 1
                while self.dies(start, starts(name)):
                    start += 1
                cut += 1
            self.assertEqual(seen(name)[0], before[0])
            store = self.make(name)
            clean.once(store)
            store.db.close()
            found = seen(name)
            self.assertEqual(found[:3], whole[:3])
        self.assertGreater(cut, 5)
        print(f"clean-up: killed at each of {step - 1} steps, {cut} times with files left to unlink", file=sys.stderr)

    def test_a_change_that_was_cut_off_comes_first(self):
        """Its rows are written before the clean-up looks: what just came back does not leave."""
        store = self.make()
        self.save(store, "a.txt")
        store.delete(ANNA, "a.txt")
        self.pass_days(store, 29)
        [row] = store.trash()["items"]
        with patch.object(module.Store, "finish", side_effect=OSError), self.assertRaises(OSError):
            store.untrash(ANNA, row["item"])
        store.db.execute("UPDATE item SET trashed = ?", (module.days_ago(31),))
        clean.once(store)
        self.assertEqual(on_disk(store), {"a.txt": b"one"})
        self.assertEqual(on_disk(store), in_database(store))


class Daily(Kept):
    def test_when(self):
        """An hour after the start, then daily; again after an hour without the clock or after a fault."""
        class Enough(BaseException):
            pass

        store, waits, sleeps = self.make(), [], []
        command = ["timedatectl", "show", "-p", "NTPSynchronized", "--value"]
        yes = subprocess.CompletedProcess(command, 0, "yes\n")
        answers = [subprocess.CompletedProcess(command, 0, reply) for reply in ("no\n", "unknown\n")]
        answers += [subprocess.CalledProcessError(1, command), subprocess.TimeoutExpired(command, 10), yes, yes, yes]
        faults = [OSError("once")]
        real = clean.once

        def once(store):
            if faults:
                raise faults.pop()
            return real(store)

        self.save(store, "a.txt")
        store.delete(ANNA, "a.txt")
        self.pass_days(store, 31)

        def wait(seconds):
            waits.append((seconds, self.names(store)))
            if len(waits) > len(answers):
                raise Enough

        with (
            patch.object(subprocess, "run", side_effect=answers) as clock, patch.object(clean, "once", once),
            patch.object(clean.time, "sleep", sleeps.append), patch.object(store.tight, "wait", wait),
            patch("sys.stderr") as log, self.assertRaises(Enough),
        ):
            clean.run(store)
        clock.assert_called_with(command, capture_output=True, text=True, timeout=10, check=True)
        self.assertEqual(waits, [(3600, ["a.txt"])] * 6 + [(86400, [])] * 2)
        self.assertEqual(sleeps, [60] * len(answers))
        said = [call.args[0] for call in log.write.call_args_list]
        self.assertEqual(said.count("nothing is cleaned up: the clock is not known to be right"), 2)

    def test_a_save_without_room_wakes_it(self):
        store = self.make()
        self.save(store, "a.txt")
        self.assertFalse(store.tight.is_set())
        store.spare_bytes = 1 << 40
        self.refused("full", self.save, store, "b.txt")
        self.assertTrue(store.tight.is_set())


if __name__ == "__main__":
    unittest.main()
