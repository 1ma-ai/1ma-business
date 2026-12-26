"""The stream of a person's home: what it holds, what moves meanwhile, and what counts as whole."""
import hashlib
import os
import shutil
import signal
import socket
import sqlite3
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

HOME = Path(__file__).resolve().parents[1] / "home"
WORDS = {b"whole\n", b"unreadable\n", b"database\n"}
# Runs the program with something changed in it: a call that fails, a clock, a short wait.
CHANGED = """
import os, runpy, sqlite3, sys, time
program = runpy.run_path(sys.argv[1])
own = program["main"].__globals__
connect = sqlite3.connect
sqlite3.connect = lambda *a, **k: connect(*a, **{**k, "timeout": 0.2})
exec(sys.argv[2])
sys.exit(program["main"](sys.argv[3:]))
"""


def start(*args, change=None):
    program = [str(HOME)] if change is None else [sys.executable, "-I", "-c", CHANGED, str(HOME), change]
    return subprocess.Popen([*program, *map(str, args)], umask=0o077, bufsize=0, stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def child(process):
    """The tar that the program started."""
    path = Path(f"/proc/{process.pid}/task/{process.pid}/children")
    while not (found := path.read_text().split()):
        time.sleep(0.01)
    return int(found[0])


def commit(db, times=1, rows=60):
    for _ in range(times):
        db.execute("begin immediate")
        for _ in range(rows):
            db.execute("update t set v=v+1, p=randomblob(3000) where id=abs(random())%400")
        db.execute("commit")


class Home(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(self.clean)
        self.home, self.back = self.root / "home", self.root / "back"
        self.home.mkdir(0o700)

    def clean(self):
        subprocess.run(["chmod", "-R", "u+rwX", self.root], check=True)
        subprocess.run(["rm", "-rf", self.root], check=True)

    def answer(self, process, data=None):
        out, word = process.communicate(data)
        self.assertIn(word, WORDS)
        self.assertEqual(process.returncode, 0 if word == b"whole\n" else 1)
        return out, word.decode().strip()

    def save(self, *flags, **options):
        return self.answer(start("save", *flags, self.home, **options))

    def restore(self, stream):
        if self.back.exists():
            subprocess.run(["chmod", "-R", "u+rwX", self.back], check=True)
            shutil.rmtree(self.back)
        self.back.mkdir(0o700)
        return self.answer(start("restore", self.back), stream)[1]

    def meanwhile(self, act, *flags, at=1, **options):
        """Lets `act` happen when `at` bytes have been read, and nobody reads on until it is done."""
        process = start("save", *flags, self.home, **options)
        stream = b""
        while len(stream) < at:
            stream += process.stdout.read(at - len(stream))
        time.sleep(0.3)  # the names are all known then, and tar waits
        act()
        rest, word = self.answer(process)
        return stream + rest, word

    def database(self, name="a.db", journal="wal", more=()):
        db = sqlite3.connect(self.home / name, isolation_level=None, check_same_thread=False, timeout=20)
        self.addCleanup(db.close)
        for pragma in (f"journal_mode={journal}", *more):
            db.execute("pragma " + pragma)
        db.execute("create table t(id integer primary key, v int, p blob)")
        db.execute("create index i on t(v)")
        db.execute("begin")
        db.executemany("insert into t values(?, 0, randomblob(3000))", [(i,) for i in range(400)])
        db.execute("commit")
        return db

    def sound(self, stream, name="a.db"):
        self.assertEqual(self.restore(stream), "whole")
        db = sqlite3.connect(self.back / name)
        try:
            return (db.execute("pragma integrity_check").fetchone()[0] == "ok"
                    and db.execute("select count(*) from t").fetchone()[0] == 400)
        except sqlite3.Error:
            return False
        finally:
            db.close()

    def listing(self, root):
        result, first = {}, {}
        for path in [root, *sorted(root.rglob("*"))]:
            info = path.lstat()
            kind = stat.S_IFMT(info.st_mode)
            name = os.fsencode(path.relative_to(root))
            content = None
            if kind == stat.S_IFREG:
                content = (first.setdefault(info.st_ino, name), hashlib.sha256(path.read_bytes()).digest())
            elif kind == stat.S_IFLNK:
                content = os.readlink(path)
            result[name] = (kind, stat.S_IMODE(info.st_mode), int(info.st_mtime), content)
        return result


class WhatItHolds(Home):
    def test_everything_comes_back_as_it_was(self):
        h = self.home
        for name in ("plain", "-x", "new\nline", "back\\nslash", " space ", "é"):
            (h / name).write_text(name)
        (h / os.fsdecode(b"no-utf8-\xff")).write_text("x")
        (h / "shared").write_text("two names")
        os.link(h / "shared", h / "again")
        (h / "link").symlink_to("/nowhere")
        os.mkfifo(h / "fifo")
        (h / "script").write_text("#!/bin/sh")
        (h / "script").chmod(0o775)
        with open(h / "sparse", "wb") as file:
            file.truncate(50_000_000)
            file.write(b"start")
        (h / "log-wal").write_text("no database beside it")
        (h / "empty.db").touch()
        (h / "closed").mkdir()
        self.database("closed/a.db").close()
        (h / "closed").chmod(0o555)
        for name, when in (("plain", 0), ("script", time.time() + 10 ** 8)):
            os.utime(h / name, (when, when))
        before = self.listing(h)
        for flags in ((), ("--stopped",)):
            with self.subTest(flags=flags):
                stream, word = self.save(*flags)
                self.assertEqual(word, "whole")
                self.assertLess(len(stream), 3_000_000)
                self.assertEqual(self.restore(stream), "whole")
                self.assertEqual(self.listing(self.back), before)
                self.assertLess((self.back / "sparse").stat().st_blocks, 1000)

    def test_a_long_way_down(self):
        folder = os.open(self.home, os.O_RDONLY)
        for _ in range(1500):
            os.mkdir("d", dir_fd=folder)
            inner = os.open("d", os.O_RDONLY, dir_fd=folder)
            os.close(folder)
            folder = inner
        os.close(folder)
        self.assertEqual(self.save()[1], "whole")

    def test_sockets_and_the_shared_memory_of_a_database_stay_out(self):
        with socket.socket(socket.AF_UNIX) as listener:
            listener.bind(str(self.home / "s"))
            db = self.database()
            self.assertTrue((self.home / "a.db-shm").exists())
            stream, word = self.save()
            db.close()
        self.assertEqual((word, self.restore(stream)), ("whole", "whole"))
        self.assertEqual(sorted(p.name for p in self.back.iterdir()), ["a.db", "a.db-wal"])

    def test_files_beside_databases_keep_their_contents(self):
        for flags in ((), ("--stopped",)):
            for mode, suffix in (("delete", "journal"), ("delete", "wal"),
                                 ("wal", "wal"), ("delete", "shm")):
                with self.subTest(flags=flags, mode=mode, suffix=suffix):
                    name = f"{len(list(self.home.iterdir()))}.db"
                    self.database(name, journal=mode).close()
                    other = self.home / (name + "-" + suffix)
                    other.write_bytes(b"notes")
                    stream, word = self.save(*flags)
                    self.assertEqual((word, self.restore(stream)), ("whole", "whole"))
                    self.assertEqual(other.read_bytes(), b"notes")
                    self.assertEqual((self.back / other.name).read_bytes(), b"notes")

    def test_the_owner_gets_the_right_to_read_back(self):
        (self.home / "d").mkdir()
        (self.home / "d/file").write_text("x")
        (self.home / "d/file").chmod(0)
        (self.home / "d").chmod(0)
        stream, word = self.save("--stopped")
        self.assertEqual((word, self.restore(stream)), ("whole", "whole"))
        self.assertEqual((self.back / "d/file").read_text(), "x")

    def test_a_database_with_two_names_stays_one_file(self):
        self.database(journal="delete").close()
        os.link(self.home / "a.db", self.home / "b.db")
        stream, _ = self.save()
        self.assertTrue(self.sound(stream))
        self.assertTrue((self.back / "a.db").samefile(self.back / "b.db"))
        self.assertLess(len(stream), 2 * (self.home / "a.db").stat().st_size)


class WhatMoves(Home):
    def test_a_file_that_vanishes_or_changes_counts_at_night_and_not_when_stopped(self):
        first, last = self.home / "a", self.home / "z\nz"

        def grow():
            with open(first, "ab") as file:
                file.write(b"x" * 1000)

        acts = {"vanished": lambda: last.unlink(), "changed": grow,
                "shrank": lambda: os.truncate(first, 500_000)}
        for what, act in acts.items():
            for flags, wanted in (((), "whole"), (("--stopped",), "unreadable")):
                with self.subTest(what=what, flags=flags):
                    first.write_bytes(bytes(1) * 1_000_000 + os.urandom(1_000_000))
                    last.write_text("z")
                    stream, word = self.meanwhile(act, *flags)
                    self.assertEqual(word, wanted)
                    if word == "whole":
                        self.assertEqual(self.restore(stream), "whole")

    def test_a_name_that_vanishes_before_it_is_looked_at(self):
        gone = "names = os.listdir; os.listdir = lambda folder: [*names(folder), b'gone']"
        self.assertEqual(self.save(change=gone)[1], "whole")
        self.assertEqual(self.save("--stopped", change=gone)[1], "unreadable")

    def test_a_database_that_vanishes(self):
        (self.home / "0").write_bytes(os.urandom(1_000_000))
        for flags, wanted in (((), "whole"), (("--stopped",), "unreadable")):
            with self.subTest(flags=flags):
                self.database("z.db", journal="delete").close()
                self.assertEqual(self.meanwhile((self.home / "z.db").unlink, *flags)[1], wanted)

    def test_a_database_with_a_writer_is_sound(self):
        db, end = self.database(more=("wal_autocheckpoint=60",)), threading.Event()

        def write():
            while not end.is_set():
                commit(db, rows=3)

        writer = threading.Thread(target=write)
        writer.start()
        try:
            streams = [self.save() for _ in range(5)]
        finally:
            end.set()
            writer.join()
        for stream, word in streams:
            self.assertEqual(word, "whole")
            self.assertTrue(self.sound(stream))

    def into_the_log(self):
        """The first bytes of the log have been read when this many are through."""
        return 10_240 + 512 + (self.home / "a.db").stat().st_size + 512 + 4096

    def written_back(self):
        """A database whose log has just been written back whole."""
        db = self.database()
        time_of = lambda: (self.home / "a.db").stat().st_mtime_ns
        before = time_of()
        while time_of() == before:
            commit(db, rows=1)
        return db

    def test_a_log_that_starts_anew_while_it_is_read(self):
        db = self.written_back()
        stream, word = self.meanwhile(lambda: commit(db, 3), at=self.into_the_log())
        self.assertEqual(word, "whole")
        self.assertTrue(self.sound(stream))

    def test_a_log_that_changes_twice_is_no_copy(self):
        db = self.written_back()
        again = "heads = own['heads']; n = iter(range(9)); own['heads'] = lambda names: (heads(names), next(n))"
        self.assertEqual(self.save(change=again)[1], "database")
        db.close()

    def test_a_commit_that_was_cut(self):
        cut = ("import os, sqlite3, sys\nd = sqlite3.connect(sys.argv[1], isolation_level=None)\n"
               "d.execute('pragma cache_size=1'); d.execute('begin')\n"
               "d.execute('update t set v=1, p=randomblob(3000)'); os._exit(0)")
        for mode in (0o700, 0o555):
            with self.subTest(mode=oct(mode)):
                folder = self.home / oct(mode)
                folder.mkdir()
                self.database(folder / "a.db", journal="delete").close()
                subprocess.run([sys.executable, "-I", "-c", cut, folder / "a.db"], check=True)
                self.assertTrue((folder / "a.db-journal").exists())
                folder.chmod(mode)
                stream, word = self.save("--stopped")
                self.assertEqual((word, self.restore(stream)), ("whole", "whole"))
                back = self.back / oct(mode)
                back.chmod(0o700)
                db = sqlite3.connect(back / "a.db")
                self.assertEqual(db.execute("pragma integrity_check").fetchone(), ("ok",))
                self.assertEqual(db.execute("select sum(v), count(*) from t").fetchone(), (0, 400))
                db.close()


class NotHeld(Home):
    """A database that another program holds for itself alone."""

    def test_at_rest_it_is_copied(self):
        for journal in ("wal", "delete"):
            with self.subTest(journal=journal):
                db = self.database(journal, journal, ("locking_mode=exclusive",))
                stream, word = self.save(change="")
                self.assertEqual(word, "whole")
                self.assertTrue(self.sound(stream, journal))
                db.close()

    def test_in_the_middle_of_a_change_it_comes_back_as_before(self):
        db = self.database(journal="delete", more=("cache_size=1",))
        db.execute("begin")
        db.execute("update t set v=1, p=randomblob(3000)")
        stream, word = self.save(change="")
        self.assertEqual(word, "whole")
        self.assertTrue(self.sound(stream))
        with sqlite3.connect(self.back / "a.db") as copy:
            self.assertEqual(copy.execute("select sum(v) from t").fetchone(), (0,))
        copy.close()

    def test_a_damaged_one_at_rest_is_copied_as_it_is(self):
        self.database(journal="delete").close()
        os.truncate(self.home / "a.db", 5000)
        stream, word = self.save("--stopped")
        self.assertEqual((word, self.restore(stream)), ("whole", "whole"))
        self.assertEqual((self.back / "a.db").read_bytes(), (self.home / "a.db").read_bytes())

    def test_with_a_writer_it_is_no_copy(self):
        for journal in ("wal", "delete"):
            db, end = self.database(journal, journal, ("locking_mode=exclusive",)), threading.Event()

            def write():
                while not end.is_set():
                    commit(db, rows=3)

            writer = threading.Thread(target=write)
            writer.start()
            try:
                with self.subTest(journal=journal):
                    self.assertEqual(self.save(change="")[1], "database")
            finally:
                end.set()
                writer.join()
                db.close()
                (self.home / journal).unlink()

    def test_a_change_after_its_file_was_read(self):
        db = self.database(more=("locking_mode=exclusive", "wal_autocheckpoint=0"))
        at = 10_240 + 1024 + (self.home / "a.db").stat().st_size + 4096
        write_back = lambda: db.execute("pragma wal_checkpoint").fetchall()
        self.assertEqual(self.meanwhile(write_back, at=at, change="")[1], "database")

    def test_a_change_in_the_last_moment(self):
        self.database(journal="delete", more=("locking_mode=exclusive",))
        now = "time.time_ns = lambda: os.stat('a.db').st_ctime_ns + 1"
        self.assertEqual(self.save(change=now)[1], "database")


class WhatIsWhole(Home):
    def test_one_that_was_ended_never_says_whole(self):
        for i in range(8):
            (self.home / str(i)).write_bytes(os.urandom(500_000))
        whole, word = self.save()
        self.assertEqual(word, "whole")
        for victim in ("program", "tar"):
            for sign in (signal.SIGTERM, signal.SIGKILL):
                for command in ("save", "restore"):
                    with self.subTest(command=command, victim=victim, sign=sign.name):
                        self.back.mkdir(exist_ok=True)
                        process = start(command, self.home if command == "save" else self.back)
                        if command == "save":
                            process.stdout.read(1)
                        else:
                            sent = process.stdin.write(whole[:2_000_000])
                        os.kill(process.pid if victim == "program" else child(process), sign)
                        rest = whole[sent:] if command == "restore" else None
                        said = process.communicate(rest)[1]
                        self.assertEqual(said, b"" if victim == "program" else b"unreadable\n")

    def test_tar_ended_after_a_file_had_vanished(self):
        for name in "ac":
            (self.home / name).write_bytes(os.urandom(1_000_000))
        (self.home / "b").write_text("b")
        process = start("save", self.home)
        process.stdout.read(1)
        time.sleep(0.3)
        (self.home / "b").unlink()
        read = 0
        while read < 1_100_000:
            read += len(process.stdout.read(1_100_000 - read))
        time.sleep(0.3)
        os.kill(child(process), signal.SIGKILL)
        self.assertEqual(self.answer(process)[1], "unreadable")

    def test_a_file_that_cannot_be_read_is_no_copy(self):
        for name in ("x", "x: file changed as we read it", "x\ntar: y: file changed as we read it"):
            with self.subTest(name=name):
                (self.home / name).write_text("x")
                (self.home / name).chmod(0)
                closed = "os.chmod = lambda *a: None; own['sqlite'] = lambda name: False"
                self.assertEqual(self.save(change=closed)[1], "unreadable")
                (self.home / name).unlink()

    def test_a_folder_that_cannot_be_listed_is_no_copy(self):
        (self.home / "d").mkdir()
        (self.home / "d").chmod(0o100)
        self.assertEqual(self.save(change="os.chmod = lambda *a: None")[1], "unreadable")

    def test_a_stream_that_was_cut_is_not_restored(self):
        (self.home / "x").write_bytes(os.urandom(1_000_000))
        stream, _ = self.save()
        self.assertEqual(self.restore(stream[:500_000]), "unreadable")

    def test_an_output_that_cannot_be_written(self):
        (self.home / "x").write_bytes(os.urandom(1_000_000))
        process = start("save", self.home)
        process.stdout.read(1)
        process.stdout.close()
        self.assertEqual(process.stderr.read(), b"unreadable\n")
        self.assertEqual(process.wait(), 1)
        process.stdin.close()
        process.stderr.close()


if __name__ == "__main__":
    unittest.main()
