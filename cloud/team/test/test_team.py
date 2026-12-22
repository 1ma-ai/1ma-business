"""The calls over the socket: who asks, what is answered, how many at once."""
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
                                 ("POST", "/folder"), ("POST", "/check"), ("GET", "/other")):
                self.assertEqual(self.ask(method, call, b"x", path="a.txt")[:2], nothing, person)
        self.people(state="active")
        self.assertEqual(len(self.ask("GET", "/list")[1]["items"]), 1)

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
        with patch.object(self.store, "list", slow):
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
