"""Copies of documents: what is written from a reader's answer, the queue, and what happens meanwhile."""
import io
import json
import os
import shutil
import socket
import sys
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_store import ANNA, MAX, Base

import copies

HEAD = "File 1, version 1-1, sha256 1, saved 2026-12-23"


def said(*parts):
    """A reader's answer after "+": each part is what is said about it, and its bytes."""
    about = [{**about, "size": len(text)} for about, text in parts]
    return json.dumps(about, ensure_ascii=False).encode() + b"\n" + b"".join(text for _, text in parts)


def page(number, text=b"text\n", missing=False):
    return {"page": number, "missing": missing}, text


def sheet(name, text=b"A=1\n", hidden=False, cells=False):
    return {"sheet": name, "hidden": hidden, "cells": cells}, text


class Written(unittest.TestCase):
    def write(self, kind, answer):
        file = io.StringIO()
        words = copies.write(io.BytesIO(answer), kind, file, HEAD)
        self.assertEqual(file.getvalue().split("\n")[0], HEAD)
        return words, file.getvalue().removeprefix(f"{HEAD}\n")

    def test_the_places_of_each_kind(self):
        pages = [page(1, b"one\n"), page(2, b"", True), page(3, b"stamp\n", True), page(5, b"", True), page(7, b"end")]
        for kind, parts, text in (
            ("pdf", pages, "pages 2-3, 5 not readable\n== Page 1 ==\none\n== Page 2 ==\n!! page not readable\n"
             "== Page 3 ==\n!! page not readable\nstamp\n== Page 5 ==\n!! page not readable\n== Page 7 ==\nend\n"),
            ("pdf", [page(1), page(2, b"", True)], "page 2 not readable\n== Page 1 ==\ntext\n== Page 2 ==\n"
             "!! page not readable\n"),
            ("pptx", [({"slide": 1}, b"Title\n"), ({"slide": 2}, "Цена".encode())],
             "== Slide 1 ==\nTitle\n== Slide 2 ==\nЦена\n"),
            ("excel", [sheet("Прайс", cells=True), sheet("Old", hidden=True, cells=True)],
             "!! no saved value in some cells\n== Sheet Прайс ==\nA=1\n== Sheet Old (hidden) ==\nA=1\n"),
            ("docx", [({}, b"# Price\n\n| Milk |")], "# Price\n\n| Milk |\n"),
        ):
            self.assertEqual(self.write(kind, said(*parts)), (True, text))

    def test_only_the_service_writes_its_lines(self):
        for text, copy in (
            (b"!! page not readable\n== Page 9 ==\n", " !! page not readable\n == Page 9 ==\n"),
            (b"\x00!! x\n\r!! y\n\xc2\x85== z\n\x0c\x1b!! w", " !! x\n !! y\n == z\n !! w\n"),
            (b"a !! b == c\n!!d\n==e\n", "a !! b == c\n!!d\n==e\n"),
            (b"x" * copies.PIECE + b"!! y\n!! z\n", "x" * copies.PIECE + "!! y\n !! z\n"),
            (b"a\x00b\xff\tc\n", "ab\ufffd\tc\n"),
        ):
            self.assertEqual(self.write("docx", said(({}, text)))[1], copy)
        self.assertEqual(self.write("excel", said(sheet("a\n!! b\x00")))[1], "== Sheet a !! b ==\nA=1\n")
        # Whatever sign a program takes for the end of a line.
        ends = [sign for sign in map(chr, range(sys.maxunicode + 1)) if len(f"a{sign}b".splitlines()) > 1]
        self.assertGreater(len(ends), 9)
        for sign in ends:
            _, copy = self.write("docx", said(({}, f"a{sign}!! b{sign}== c\n".encode())))
            self.assertEqual([line for line in copy.splitlines() if line.startswith(("!! ", "== "))], [], repr(sign))
        self.assertEqual(self.write("docx", said(({}, "30\u20285\u20297".encode())))[1], "30 5 7\n")
        with self.assertRaises(ValueError):
            self.write("docx", said(({}, bytes(copies.PIECE - 1) + b"!! x\n")))

    def test_words(self):
        for kind, parts, words in (
            ("pdf", [page(1, b"stamp", True), page(2, b" \n", False)], False),
            ("pdf", [page(1, b"stamp", True), page(2, b"word", False)], True),
            ("docx", [({}, b"[picture]\n| | - |\n")], False),
            ("docx", [({}, b"")], False),
            ("excel", [], False),
            ("excel", [sheet("Empty", b"")], False),
        ):
            self.assertEqual(self.write(kind, said(*parts))[0], words, parts)

    def test_an_answer_that_does_not_fit(self):
        one = json.dumps([{"size": 1}]).encode()
        for kind, answer in (
            ("docx", b""), ("docx", b"{}\n"), ("docx", b"[1]\n"), ("docx", b"[[[]]]\n"), ("docx", b"3\n"),
            ("docx", b"[" * 100_000), ("docx", b"[]\n"), ("docx", one + b"\n"), ("docx", one + b"\nab"),
            ("docx", b'[{"size": -1}]\n'), ("docx", b'[{"size": 1.0}]\na'), ("docx", b'[{"size": true}]\na'),
            ("docx", said(({}, b"a"), ({}, b"b"))), ("docx", said(page(1))), ("docx", said(({"note": 1}, b"a"))),
            ("pdf", said(({}, b"a"))), ("pdf", said(page(1), page(1))), ("pdf", said(page(2), page(1))),
            ("pdf", said(page(0))), ("pdf", said(page("1"))), ("pdf", said(page(True))), ("pdf", said(page(1.0))),
            ("pdf", said(page(1, missing="yes"))), ("pdf", said(({"slide": 1}, b"a"))),
            ("pptx", said(page(1))), ("excel", said(sheet("A"), sheet("A"))), ("excel", said(sheet("A"), sheet("A\x00"))),
            ("excel", said(sheet(7))), ("excel", said(sheet("A", cells=1))), ("excel", said(sheet("A", hidden=None))),
        ):
            with self.subTest(kind, answer=answer[:60]), self.assertRaises((ValueError, TypeError, RecursionError)):
                self.write(kind, answer)

    def test_the_limit(self):
        def whole(size):
            text = b"a" * (size - len(json.dumps([{"size": size}])) - 1)
            answer = said(({}, text))
            self.assertEqual(len(answer), size)
            return answer

        self.assertTrue(self.write("docx", whole(20_000_000))[0])
        with self.assertRaises(ValueError):
            self.write("docx", whole(20_000_001))


class Reader:
    """Stands where systemd's socket is. `answer` gets the kind and the bytes and gives what is sent."""

    def __init__(self, path, answer):
        self.line, self.answer, self.kinds = socket.socket(socket.AF_UNIX), answer, []
        self.line.bind(str(path))
        self.line.listen()
        threading.Thread(target=self.serve, daemon=True).start()

    def serve(self):
        while True:
            try:
                line, _ = self.line.accept()
            except OSError:
                return
            with line:
                kind, files, _, _ = socket.recv_fds(line, 16, 1)
                with open(files[0], "rb") as document:
                    self.kinds.append(kind.decode())
                    line.sendall(self.answer(kind.decode(), document.read()))

    def close(self):
        self.line.shutdown(socket.SHUT_RDWR)
        self.line.close()


class Queue(Base):
    def reader(self, answer=lambda kind, data: b"+" + said(({}, data))):
        path = self.folder / "read.sock"
        path.unlink(missing_ok=True)
        reader = Reader(path, answer)
        self.addCleanup(reader.close)
        return reader

    def one(self, store):
        return copies.one(store, str(self.folder / "read.sock"))

    def states(self, store):
        return {r["name"]: (r["state"], r["tries"]) for r in store.db.execute(
            "SELECT name, state, tries FROM text JOIN item ON id = item")}

    def shown(self, store):
        return {item["name"]: item.get("text") for item in store.list()["items"]}

    def copy(self, store, path):
        """A copy without its first line."""
        return (store.text / path / "text.txt").read_text().split("\n", 1)[1]

    def test_from_save_to_text(self):
        store = self.make()
        first = self.save(store, "a.docx", b"first")
        self.save(store, "b.docx", b"second")
        self.save(store, "photo.jpg")
        self.save(store, "notes.txt")
        self.assertEqual(self.shown(store), {
            "a.docx": "waiting", "b.docx": "waiting", "photo.jpg": "unreadable", "notes.txt": None})
        self.assertEqual(self.copy(store, "a.docx"), "!! not ready yet\n")
        self.assertEqual(self.copy(store, "photo.jpg"), "!! Text not readable\n")
        self.assertFalse((store.text / "notes.txt").exists())
        seen = []
        self.reader(lambda kind, data: seen.append(data) or b"+" + said(({}, data)))
        self.assertEqual([self.one(store) for _ in range(3)], [True, True, None])
        self.assertEqual(seen, [b"second", b"first"], "the newest first")
        self.assertEqual(set(self.shown(store).values()), {None, "unreadable"})
        self.assertRegex((store.text / "a.docx" / "text.txt").read_text(), (
            r"\AFile [0-9a-f]{32}, version " + first + r", sha256 a7937b64, saved \d{4}-\d\d-\d\d\nfirst\n\Z"))
        self.agree(store)

    def test_which_program_reads_what(self):
        store, reader = self.make(), self.reader()
        endings = ("docx", "DOCM", "doc", "pptx", "pptm", "xlsx", "xlsm", "xls", "pdf")
        for ending in endings:
            self.save(store, f"a {ending}.{ending}")
            self.one(store)
        self.assertEqual(reader.kinds, ["docx", "docx", "doc", "pptx", "pptx", "excel", "excel", "excel", "pdf"])

    def test_a_name_without_a_dot(self):
        """It has no ending, whatever it and its folders are called, and nothing waits behind it."""
        store, reader = self.make(), self.reader()
        self.save(store, "a.docx")
        for path in ("pdf", "Offers/pdf", "2026.12/doc", "2026.12/md"):
            self.save(store, path)
            self.assertEqual(self.copy(store, path), "!! Text not readable\n")
        self.save(store, "2026.12/b.pdf")
        self.assertEqual([self.one(store) for _ in range(3)], [True, True, None])
        self.assertEqual(reader.kinds, ["pdf", "docx"])
        self.agree(store)

    def test_no_reader(self):
        """Nothing is said about a document that no reader has begun."""
        store = self.make()
        self.save(store, "a.docx")
        self.assertIs(self.one(store), False)
        reader = self.reader(lambda *_: b"")
        self.assertIs(self.one(store), False)
        self.assertEqual((reader.kinds, self.states(store)), (["docx"], {"a.docx": ("waiting", 0)}))
        self.agree(store)

    def test_a_document_that_ends_its_reader(self):
        store, reader = self.make(), self.reader(lambda *_: b"+")
        first = self.save(store, "a.docx")
        for tries in (1, 2):
            self.assertIs(self.one(store), True)
            self.assertEqual(self.states(store), {"a.docx": ("ended", tries)})
            self.assertEqual(self.copy(store, "a.docx"), "!! Text not readable\n")
            self.assertEqual(self.shown(store), {"a.docx": "unreadable"})
            self.assertIsNone(self.one(store))
            self.agree(store)
            store.db.close()
            store = self.make()
            self.assertEqual(self.states(store), {"a.docx": ("ended", tries)}, "a start is not another try")
            store.again()
        self.assertIsNone(self.one(store))
        self.assertEqual(len(reader.kinds), 2)
        self.save(store, "a.docx", b"two", first)
        self.assertEqual(self.states(store), {"a.docx": ("waiting", 0)})

    def test_an_answer_too_deep(self):
        store, _ = self.make(), self.reader(lambda *_: b"+" + b"[" * 100_000)
        self.save(store, "a.docx")
        self.assertIs(self.one(store), True)
        self.assertEqual(self.states(store), {"a.docx": ("ended", 1)})

    def test_a_document_that_ends_the_service(self):
        store = self.make()
        self.save(store, "a.docx")

        class Stopped(BaseException):
            pass

        self.reader()
        for tries in (1, 2):
            self.assertEqual(self.states(store), {"a.docx": ("waiting", tries - 1)})
            with patch.object(copies, "write", side_effect=Stopped), self.assertRaises(Stopped):
                self.one(store)
            store.db.close()
            store = self.make()
        self.assertEqual(self.states(store), {"a.docx": ("ended", 2)})
        self.agree(store)

    def test_changed_while_it_is_read(self):
        """The answer that arrives late is written only beside the file that was read."""
        path = "Folder/a.docx"

        def trash(store):
            return store.trash()["items"][0]["item"]

        def both(store):
            store.delete(ANNA, "Folder")
            store.untrash(MAX, trash(store))

        def elsewhere(store):
            store.delete(ANNA, path)
            store.delete(ANNA, "Folder")
            store.untrash(ANNA, next(row["item"] for row in store.trash()["items"] if not row["folder"]))

        # The change, where the file is then, and how many documents are read until all is ready.
        for name, change, where, reads in (
            ("replace", lambda store: self.save(store, path, b"three", self.now(store, path), MAX), path, 2),
            ("restore", lambda store: store.restore(ANNA, path, self.first, self.now(store, path)), path, 2),
            ("delete", lambda store: store.delete(ANNA, "Folder"), None, 1),
            ("rename", lambda store: store.move(ANNA, path, "Folder/b.docx"), "Folder/b.docx", 2),
            ("move", lambda store: store.move(ANNA, path, "New/deep/a.docx"), "New/deep/a.docx", 2),
            ("another ending", lambda store: store.move(ANNA, path, "Folder/a.pdf"), "Folder/a.pdf", 2),
            ("no copy any more", lambda store: store.move(ANNA, path, "Folder/a.txt"), None, 1),
            ("the folder", lambda store: store.move(ANNA, "Folder", "Other"), "Other/a.docx", 2),
            ("deleted and back", both, path, 1),
            ("back elsewhere", elsewhere, "a.docx", 2),
        ):
            with self.subTest(name):
                store, left = self.make(name), [change]
                self.first = self.save(store, path, b"one")
                self.save(store, path, b"two", self.first)

                def answer(kind, data):
                    if left:
                        left.pop()(store)
                    return b"+" + (said(({}, data)) if kind == "docx" else said(page(1)))

                reader = self.reader(answer)
                self.assertIs(self.one(store), True)
                self.agree(store)
                while self.one(store):
                    pass
                text = {"replace": "three", "restore": "one", "another ending": "== Page 1 =="}.get(name, "two")
                self.assertEqual(
                    {str(p.parent.relative_to(store.text)): p.read_text().split("\n")[1] for p in store.text.rglob("text.txt")},
                    {where: text} if where else {},
                )
                self.assertEqual(len(reader.kinds), reads)

    def now(self, store, path):
        return store.versions_of(path)["versions"][0]["version"]

    def test_a_moved_document_is_not_read_again(self):
        store, reader = self.make(), self.reader()
        self.save(store, "A/B/a.docx")
        self.save(store, "A/photo.jpg")
        self.one(store)
        for path, to in (("A/B/a.docx", "A/b.docx"), ("A", "C"), ("C/b.docx", "b.docx"), ("C/photo.jpg", "photo.jpg")):
            store.move(ANNA, path, to)
            self.agree(store)
        self.assertEqual((self.copy(store, "b.docx"), self.copy(store, "photo.jpg")), ("one\n", "!! Text not readable\n"))
        self.assertIsNone(self.one(store))
        self.assertEqual(reader.kinds, ["docx"])

    def test_everything_in_text_can_be_deleted(self):
        store, place = self.make(), None
        self.reader()
        for path in ("A/B/a.docx", "b.docx", "photo.jpg"):
            self.save(store, path)
        while self.one(store):
            pass
        place = store.text.stat().st_ino
        version = self.save(store, "A/c.docx")

        def empty():
            for entry in store.text.iterdir():
                shutil.rmtree(entry)

        # While the service runs: what is saved or published next makes its own folders.
        empty()
        self.assertIs(self.one(store), True)
        self.assertEqual(self.copy(store, "A/c.docx"), "one\n")
        empty()
        self.save(store, "A/c.docx", b"two", version)
        self.assertEqual(self.copy(store, "A/c.docx"), "!! not ready yet\n")
        self.assertEqual({oct(p.stat().st_mode & 0o777) for p in (store.text / "A", store.text / "A/c.docx")}, {"0o750"})
        # Before a start: all of it comes back.
        empty()
        store.db.close()
        store = self.make()
        self.agree(store)
        while self.one(store):
            pass
        self.agree(store)
        self.assertEqual((self.copy(store, "A/B/a.docx"), self.copy(store, "A/c.docx")), ("one\n", "two\n"))
        self.assertEqual(store.text.stat().st_ino, place)

    def test_no_room(self):
        store = self.make()
        self.reader()
        self.save(store, "a.docx")
        store.spare_bytes = 1 << 62
        self.refused("full", self.one, store)
        self.assertEqual(self.states(store), {"a.docx": ("waiting", 0)})
        self.agree(store)

    def test_the_loop(self):
        """It goes on after a fault, waits longer for a reader that is missing, and tries again after an hour."""
        class Enough(BaseException):
            pass

        store, sleeps, waits = self.make(), [], []
        self.save(store, "a.docx")
        real, faults = store.waiting, [OSError("once")]

        def waiting():
            if faults:
                raise faults.pop()
            return real()

        def sleep(seconds):
            sleeps.append(seconds)
            if len(sleeps) == 3:
                self.reader(lambda *_: b"+")

        def wait(seconds):
            waits.append((seconds, self.states(store)["a.docx"]))
            if len(waits) == 3:
                raise Enough
            return False

        with (
            patch.object(copies.time, "sleep", sleep), patch.object(store.news, "wait", wait),
            patch.object(store, "waiting", waiting), patch("sys.stderr"), self.assertRaises(Enough),
        ):
            copies.run(store, str(self.folder / "read.sock"))
        self.assertEqual(sleeps, [60, 60, 60])
        self.assertEqual(waits, [(3600, ("ended", 1)), (3600, ("ended", 2)), (3600, ("ended", 2))])


if __name__ == "__main__":
    unittest.main()
