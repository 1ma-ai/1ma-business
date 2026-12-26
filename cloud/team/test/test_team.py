"""The calls over the socket: who asks, what is answered, how many at once."""
import fcntl
import http.client
import io
import json
import os
import shutil
import socket
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlencode

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import store
import team
from store import People, Store


class Local(http.client.HTTPConnection):
    def __init__(self, path):
        super().__init__("localhost", timeout=20)
        self.path = str(path)

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self.path)


class Service(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix="1ma-team-"))
        self.addCleanup(shutil.rmtree, self.folder)
        for name in ("company", "people"):
            (self.folder / name).mkdir()
        (self.folder / "people" / "lock").touch()
        self.people(state="active")
        self.rights = self.folder / "people" / "rights.json"
        self.rights.write_text("{}")
        self.store = Store(self.folder / "company", People(self.folder / "people"), 1000, 0, 0)
        self.addCleanup(self.store.db.close)
        # This process is person 7.
        self.server = team.Server(self.folder / "sock", self.store, os.getuid() - 7)
        threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def people(self, number=7, **person):
        (self.folder / "people" / "names.json").write_text(json.dumps({number: {"name": "Anna", "since": "a1", **person}}))

    def ask(self, method, call, body=None, **query):
        line = Local(self.folder / "sock")
        self.addCleanup(line.close)
        line.request(method, f"{call}?{urlencode(query)}", body)
        reply = line.getresponse()
        data = reply.read()
        if reply.headers["content-type"] == "application/json":
            data = json.loads(data)
        return reply.status, data, reply.headers

    def rows(self):
        return [dict(row) for row in self.store.db.execute("SELECT * FROM journal ORDER BY number")]

    def test_chosen(self):
        self.ask("PUT", "/file", b"one", path="A/old")
        key = self.ask("DELETE", "/item", path="A/old")[1]["item"]
        self.ask("PUT", "/file", b"two", path="A/new")
        self.ask("PUT", "/file", b"three", path="other")
        unit = self.store.find("A")["unit"]
        self.rights.write_text(json.dumps({unit: {"who": [8]}}))
        self.assertEqual(self.ask("GET", "/list")[1]["items"][0],
                         {"name": "A", "folder": True, "locked": True, "canOpen": False})
        with patch.object(store, "PAGE", 1):
            self.assertEqual(self.ask("GET", "/trash")[1], {"items": [], "next": None})
        for method, call, query in [
            ("GET", "/list", {"path": "A"}), ("GET", "/file", {}), ("GET", "/versions", {}),
            ("POST", "/restore", {}), ("POST", "/untrash", {"item": key}), ("DELETE", "/item", {}),
            ("POST", "/move", {"to": "x"}), ("POST", "/move", {"path": "other", "to": "A/x"}),
            ("PUT", "/file", {}), ("POST", "/folder", {"path": "A/sub"}),
        ]:
            self.assertEqual(self.ask(method, call, **({"path": "A/new"} | query))[:2], (409, {"code": "missing"}))
        self.assertEqual(self.ask("POST", "/check", '[{"path":"A/new","size":1}]')[1],
                         {"files": [{"code": "missing"}]})
        for method in ("GET", "POST"):
            self.assertEqual(self.ask(method, "/rights", unit=unit)[0], 409)

    def test_copy_is_root_only(self):
        self.assertEqual(self.ask("POST", "/copy")[:2], (409, {"code": "who"}))
        for method in ("GET", "POST"):
            self.assertEqual(self.ask(method, "/erase")[:2], (409, {"code": "who"}))

    def test_rights_file(self):
        for content in ("{", "[]", '{"a":{"who":"7"}}', None):
            if content:
                self.rights.write_text(content)
            else:
                self.rights.unlink()
            with patch("sys.stderr", io.StringIO()):
                self.assertEqual(self.ask("GET", "/list")[:2], (503, {"code": "unavailable"}))

    def test_every_call(self):
        self.assertEqual(self.ask("GET", "/list")[:2], (200, {"items": [], "next": None}))
        status, saved, _ = self.ask("PUT", "/file", b"one", path="Прайс & Co/№ 1.txt", op="op1", chat="thr_1")
        self.assertEqual(status, 200)
        status, data, headers = self.ask("GET", "/file", path="Прайс & Co/№ 1.txt")
        self.assertEqual((status, data, headers["version"]), (200, b"one", saved["version"]))
        status, again, _ = self.ask("PUT", "/file", b"two", path="Прайс & Co/№ 1.txt", **{"from": saved["version"]})
        self.assertEqual(status, 200)
        status, old, _ = self.ask("PUT", "/file", b"3", path="Прайс & Co/№ 1.txt", **{"from": saved["version"]})
        self.assertEqual((status, old["code"], old["who"]), (409, "exists", "Anna"))
        self.assertEqual(old["version"], again["version"])
        self.assertEqual(self.ask("POST", "/folder", path="New")[0], 200)
        self.assertEqual([i["name"] for i in self.ask("GET", "/list")[1]["items"]], ["New", "Прайс & Co"])
        self.assertEqual(self.ask("DELETE", "/item", path="New")[0], 200)
        self.assertEqual(self.ask("GET", "/file", path="New")[1], {"code": "missing"})
        self.assertEqual(self.ask("GET", "/other")[1], {"code": "call"})

    def test_the_calls_that_undo(self):
        """Each does its work, keeps the operation and the chat, and answers a refusal with its code."""
        first = self.ask("PUT", "/file", b"one", path="A/№ 1.txt")[1]["version"]
        since = self.store.versions_of("A/№ 1.txt")["versions"][0]["time"]
        second = self.ask("PUT", "/file", b"two", path="A/№ 1.txt", **{"from": first})[1]["version"]
        rows = self.ask("GET", "/versions", path="A/№ 1.txt")[1]["versions"]
        self.assertEqual([(r["version"], r["size"], r["who"]) for r in rows], [(second, 3, "Anna"), (first, 3, "Anna")])
        self.assertEqual(self.ask("GET", "/versions", path="A")[:2], (409, {"code": "missing"}))

        def restore(start):
            return self.ask("POST", "/restore", path="A/№ 1.txt", version=first, op="op3", chat="thr_1", **{"from": start})[:2]

        status, refused = restore(first)
        self.assertEqual((status, refused["code"], refused["version"], refused["who"]), (409, "exists", second, "Anna"))
        status, third = restore(second)
        self.assertEqual((status, third["version"][:2]), (200, "3-"))
        self.assertEqual((self.rows()[-1]["op"], self.rows()[-1]["chat"]), ("op3", "thr_1"))

        def move(path, to, **more):
            return self.ask("POST", "/move", path=path, to=to, op="op4", chat="thr_1", **more)[:2]

        folder = self.ask("GET", "/list")[1]["items"][0]["version"]
        self.assertEqual(move("A/№ 1.txt", "B/2.txt", **{"from": second})[1]["code"], "exists")
        self.assertEqual(move("A/№ 1.txt", "B/2.txt", **{"from": third["version"]}), (200, {}))
        self.assertEqual([r["action"] for r in self.rows() if r["op"] == "op4"], ["folder", "move"])
        self.assertEqual(move("A", "A/B", **{"from": folder}), (409, {"code": "name"}))
        self.assertEqual(move("A", "B", **{"from": folder}), (409, {"code": "taken"}))
        self.assertEqual(move("A", "C", **{"from": folder}), (200, {}))
        self.assertEqual(move("A", "C"), (409, {"code": "missing"}))

        deleted = self.ask("DELETE", "/item", path="B")[:2]
        [row] = self.ask("GET", "/trash")[1]["items"]
        self.assertEqual(deleted, (200, {"item": row["item"]}))
        self.assertEqual(row["path"], "B")
        self.assertEqual((row["name"], row["folder"], row["who"]), ("B", True, "Anna"))
        self.assertEqual(self.ask("POST", "/untrash", item=row["item"], op="op5")[:2], (200, {"path": "B"}))
        self.assertEqual(self.ask("POST", "/untrash", item=row["item"])[:2], (409, {"code": "missing"}))
        self.assertEqual(self.ask("GET", "/trash")[1], {"items": [], "next": None})

        self.assertEqual(self.ask("POST", "/undo", since="yesterday")[:2], (409, {"code": "time"}))
        status, result, _ = self.ask("POST", "/undo", since=since)
        self.assertEqual((status, result["left"], result["skipped"], self.ask("GET", "/list")[1]["items"]), (200, 0, [], []))
        self.assertEqual(self.ask("POST", "/undo", since=since)[1], result)
        self.assertEqual(self.ask("POST", "/undo", run=str(result["run"]))[1]["skipped"], [])
        self.assertEqual(self.ask("POST", "/undo", run="99")[:2], (409, {"code": "run"}))
        self.assertEqual(self.ask("GET", "/file", path="B/2.txt")[1], b"one")

    def test_showing_an_undo_only_reads(self):
        for name in ("a.txt", "b.txt"):
            self.ask("PUT", "/file", b"one", path=name)
        since = self.store.versions_of("a.txt")["versions"][0]["time"]

        def everything():
            return [[tuple(row) for row in self.store.db.execute(f"SELECT * FROM {table}")]
                    for table in ("journal", "undo", "undo_item", "item")], self.ask("GET", "/list")[1]

        for stretch, left in ((1, 1), (200, 0)):
            with patch.object(store, "STRETCH", stretch):
                run = self.ask("POST", "/undo", since=since)[1]["run"]
            before = everything()
            status, shown, _ = self.ask("GET", "/undo", run=run)
            self.assertEqual((status, shown["run"], shown["left"], bool(shown["finished"])), (200, run, left, not left))
            self.assertEqual(everything(), before)
        # A change that was cut off is left to the next one that writes.
        plan = {"from": "a.txt", "to": None, "version": None, "made": False, "rows": [], "opens": None}
        self.store.db.execute("INSERT INTO pending VALUES (1, ?)", (json.dumps(plan),))
        self.assertEqual(self.ask("GET", "/undo", run=run)[1], shown)
        self.assertEqual(self.store.db.execute("DELETE FROM pending").rowcount, 1)
        self.assertEqual(self.ask("POST", "/undo", since=since)[1], shown)
        for number in (run + 1, "", "x"):
            self.assertEqual(self.ask("GET", "/undo", run=number)[:2], (409, {"code": "run"}))
        self.server.first_uid -= 1  # this process is somebody else now
        self.people(8, state="active")
        self.assertEqual(self.ask("GET", "/undo", run=run)[:2], (409, {"code": "run"}))

    def test_the_caller_is_not_what_the_request_says(self):
        self.ask("PUT", "/file", b"one", path="a.txt", op="op1", chat="thr_1", actor="person:1", behalf="person:1")
        self.ask("PUT", "/file", b"one", path="b.txt", op="no such/form", chat="<b>")
        first, second = self.rows()
        self.assertEqual((first["actor"], first["behalf"], first["op"], first["chat"]),
                         ("person:7", "person:7", "op1", "thr_1"))
        self.assertRegex(second["op"], "^[0-9a-f]{32}$")
        self.assertIsNone(second["chat"])

    def test_nobody_else_gets_anything(self):
        self.ask("PUT", "/file", b"one", path="a.txt")
        nothing = (409, {"code": "who"})
        cases = [{"state": state} for state in ("adding", "resetting", "removed", "erasing", "erased")]
        for person in [*cases, {"number": 8, "state": "active"}]:
            self.people(**person)
            for method, call in (("GET", "/list"), ("GET", "/file"), ("PUT", "/file"), ("DELETE", "/item"),
                                 ("POST", "/folder"), ("POST", "/check"), ("GET", "/versions"), ("GET", "/trash"),
                                 ("POST", "/move"), ("POST", "/restore"), ("POST", "/untrash"), ("POST", "/undo"), ("GET", "/undo"),
                                 ("GET", "/other")):
                self.assertEqual(self.ask(method, call, b"x", path="a.txt")[:2], nothing, person)
        self.people(state="active")
        self.assertEqual(len(self.ask("GET", "/list")[1]["items"]), 1)

    def remove(self, **back):
        """As the controller does it: with the lock alone, and with `back` the person returns."""
        with open(self.folder / "people" / "lock") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.people(state="removed")
        if back:
            with open(self.folder / "people" / "lock") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                self.people(state="active", **back)

    def test_removed_while_a_read_waits(self):
        """Nothing is selected for a person once Remove has returned."""
        self.ask("PUT", "/file", b"one", path="a.txt")
        same = self.store.people.same
        for method, call, body in (("GET", "/list", None), ("GET", "/file", None), ("GET", "/versions", None),
                                   ("GET", "/trash", None), ("POST", "/move", None), ("POST", "/restore", None),
                                   ("POST", "/untrash", None), ("POST", "/undo", None), ("GET", "/undo", None),
                                   ("POST", "/check", b'[{"path": "a.txt", "size": 1}]'), ("PUT", "/file", b"x")):
            with self.subTest(f"{method} {call}"):
                self.people(state="active")
                let_in, replies = threading.Event(), []

                def seen(*who):
                    same(*who)
                    let_in.set()

                query = {"path": "" if call == "/list" else "a.txt"}
                asking = threading.Thread(target=lambda: replies.append(self.ask(method, call, body, **query)[:2]))
                with patch.object(self.store.people, "same", seen):
                    with self.store.turn:
                        asking.start()
                        self.assertTrue(let_in.wait(10))
                        self.remove()
                    asking.join()
                self.assertEqual(replies, [(409, {"code": "who"})])

    def test_removed_and_taken_back_after_connecting(self):
        """The activation is the one at the moment the service accepts, not when the request is read."""
        line = Local(self.folder / "sock")
        self.addCleanup(line.close)
        line.connect()
        end = time.monotonic() + 10
        while not self.server.open[os.getuid()] and time.monotonic() < end:
            time.sleep(0.01)
        self.assertEqual(self.server.open[os.getuid()], 1)
        self.remove(since="a2")
        line.request("PUT", "/file?path=a.txt", b"late")
        reply = line.getresponse()
        self.assertEqual((reply.status, json.loads(reply.read())), (409, {"code": "who"}))
        self.assertEqual(list(self.store.files.iterdir()), [])
        self.assertEqual(self.ask("PUT", "/file", b"new", path="a.txt")[0], 200)

    def test_no_names_file_means_nobody(self):
        (self.folder / "people" / "names.json").unlink()
        with patch("sys.stderr", io.StringIO()) as log:
            self.assertEqual(self.ask("GET", "/list")[:2], (503, {"code": "unavailable"}))
        self.assertIn("FileNotFoundError", log.getvalue())
        self.assertNotIn("names.json", log.getvalue())

    def test_check(self):
        self.ask("PUT", "/file", b"one", path="a.txt")
        files = [("new.txt", 5), ("a.txt", 5), ("A.txt", 5), ("AGENTS.md", 5), ("x.zip", 5), ("~$x.docx", 5),
                 ("big.txt", 1001), ("a?.txt", 5)]
        body = json.dumps([{"path": path, "size": size} for path, size in files])
        status, reply, _ = self.ask("POST", "/check", body)
        self.assertEqual([f.get("code") for f in reply["files"]],
                         [None, "exists", "taken", "type", "archive", "skipped", "size", "name"])
        self.assertEqual(reply["files"][1]["who"], "Anna")

    def test_a_check_is_bounded(self):
        files = [{"path": f"{n}.txt", "size": 1} for n in range(team.PIECE + 1)]
        self.assertEqual(self.ask("POST", "/check", json.dumps(files))[:2], (409, {"code": "size"}))
        self.assertEqual(self.ask("POST", "/check", json.dumps(files[1:]))[:2], (200, {"files": [{}] * team.PIECE}))
        long = [{"path": "x" * team.PIECE_BYTES, "size": 1}]
        self.assertEqual(self.ask("POST", "/check", json.dumps(long))[:2], (409, {"code": "size"}))

    def test_a_refusal_is_read_although_the_bytes_were_on_their_way(self):
        status, reply, _ = self.ask("PUT", "/file", b"x" * 5_000_000, path="a.txt")
        self.assertEqual((status, reply), (409, {"code": "size"}))
        self.assertEqual(self.ask("GET", "/list")[1], {"items": [], "next": None})

    def test_an_upload_that_breaks_off_leaves_nothing(self):
        line = Local(self.folder / "sock")
        line.putrequest("PUT", "/file?path=a.txt")
        line.putheader("content-length", "10")
        line.endheaders(b"12345")
        line.sock.shutdown(socket.SHUT_WR)
        self.assertEqual(json.loads(line.getresponse().read()), {"code": "cut"})
        line.close()
        self.assertEqual(self.ask("GET", "/list")[1], {"items": [], "next": None})
        self.assertEqual(list(self.store.incoming.iterdir()), [])

    def test_a_hanging_request_ends(self):
        with patch.object(team, "SECONDS", 0.3):
            line = Local(self.folder / "sock")
            line.putrequest("PUT", "/file?path=a.txt")
            line.putheader("content-length", "10")
            line.endheaders(b"12345")
            start = time.monotonic()
            with self.assertRaises((OSError, http.client.HTTPException)):
                line.getresponse()
            self.assertLess(time.monotonic() - start, 5)
            line.close()

    def test_two_at_once_and_the_others_wait(self):
        now, most, gate, lock = [0], [0], threading.Event(), threading.Lock()

        def slow(*_):
            with lock:
                now[0] += 1
                most[0] = max(most[0], now[0])
            gate.wait(10)
            with lock:
                now[0] -= 1
            return {}

        replies = []
        with patch.object(team.Handler, "list", slow):
            threads = [threading.Thread(target=lambda: replies.append(self.ask("GET", "/list")[0]))
                       for _ in range(6)]
            for thread in threads:
                thread.start()
            end = time.monotonic() + 5
            while sum(self.server.open.values()) < 6 and time.monotonic() < end:
                time.sleep(0.01)
            time.sleep(0.1)
            self.assertEqual(now[0], 2)
            gate.set()
            for thread in threads:
                thread.join()
        self.assertEqual((replies, most[0]), ([200] * 6, 2))


if __name__ == "__main__":
    unittest.main()
