"""1ma-team: the one service that writes the company folder. HTTP on a Unix socket.

Who asks is read from the kernel, never from the request. README.md lists the calls.
"""
import argparse
import json
import os
import re
import secrets
import shutil
import socket
import socketserver
import struct
import sys
import threading
import time
from collections import defaultdict
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
import clean
import copies
from names import Refused
from store import Caller, People, Store

NOTE = re.compile(r"[\w-]{1,64}", re.ASCII)
# In all; of one person; of one person with those that wait; for one request.
AT_ONCE, EACH, WAITING, SECONDS = 8, 2, 16, 60
# One check: files, and bytes of the list, which can take 26 times as much memory once read.
PIECE, PIECE_BYTES = 100, 512 << 10


class Body:
    """What the caller still has to send."""

    def __init__(self, stream, size):
        self.stream, self.left = stream, size

    def read(self, size):
        piece = self.stream.read(min(size, self.left))
        self.left -= len(piece) or self.left
        return piece


class Handler(BaseHTTPRequestHandler):
    def handle(self):
        # Ends a request that hangs: the socket is closed under it.
        end = threading.Timer(SECONDS, self.connection.shutdown, (socket.SHUT_RDWR,))
        end.daemon = True
        self.uid, self.since = self.client_address
        self.number = self.uid - self.server.first_uid
        with self.server.places[self.uid], self.server.all_places:
            end.start()
            try:
                super().handle()
            except OSError:
                pass  # the caller is gone, or its time is up
            finally:
                end.cancel()

    def log_message(self, *_):
        pass

    def answer(self, work):
        url = urlsplit(self.path)
        self.asked = {key: values[0] for key, values in parse_qs(url.query).items()}
        self.body = Body(self.rfile, max(0, int(self.headers.get("content-length") or 0)))
        status, result = 200, None
        try:
            if url.path == "/copy" and self.command == "POST":
                if self.uid:
                    raise Refused("who")
                result = self.server.store.copy()
            elif url.path == "/erase" and self.command in ("GET", "POST"):
                if self.uid:
                    raise Refused("who")
                store = self.server.store
                order = json.loads(self.body.read(self.body.left)) if self.command == "POST" else None
                with store.held():
                    result = store.erase(order) if self.command == "POST" else store.preview(self.asked.get("item"))
            elif url.path == "/rights" and self.command in ("GET", "POST"):
                if self.uid:
                    raise Refused("who")
                result = self.server.store.rights(self.asked.get("unit", "") if self.command == "POST" else None)
            else:
                self.server.store.people.same(self.number, self.since)
                call = work.get(url.path)
                if not call:
                    raise Refused("call")
                result = call()
        except Refused as refused:
            status, result = 409, {"code": refused.code, **refused.facts}
        except Exception as error:
            # File names are the company's business: the log gets the place, not the message.
            copies.report(error)
            status, result = 503, {"code": "unavailable"}
        if result is not None:
            text = json.dumps(result).encode()
            self.start(status, len(text), "application/json")
            self.wfile.write(text)
        while self.body.left:
            self.body.read(1 << 20)

    def start(self, status, size, kind, **headers):
        self.send_response(status)
        for name, value in {"content-type": kind, "content-length": size, **headers}.items():
            self.send_header(name, str(value))
        self.end_headers()

    def caller(self):
        op, chat = self.asked.get("op", ""), self.asked.get("chat", "")
        return Caller(
            self.number,
            self.since,
            op if NOTE.fullmatch(op) else secrets.token_hex(16),
            chat if NOTE.fullmatch(chat) else None,
        )

    def do_GET(self):
        self.answer({
            "/list": self.list, "/file": self.file, "/versions": self.versions, "/trash": self.trash,
            "/undo": self.undone,
        })

    def do_POST(self):
        self.answer({
            "/check": self.check, "/folder": self.folder, "/move": self.move, "/restore": self.restore,
            "/untrash": self.untrash, "/undo": self.undo,
        })

    def do_PUT(self):
        self.answer({"/file": self.save})

    def do_DELETE(self):
        self.answer({"/item": self.delete})

    def list(self):
        with self.server.store.held(self.caller()):
            return self.server.store.list(self.asked.get("path", ""), self.asked.get("after"))

    def versions(self):
        with self.server.store.held(self.caller()):
            return self.server.store.versions_of(self.asked.get("path", ""))

    def trash(self):
        with self.server.store.held(self.caller()):
            return self.server.store.trash(self.asked.get("after"))

    def file(self):
        with self.server.store.held(self.caller()):
            file, version = self.server.store.read(self.asked.get("path", ""))
        with file:
            size = os.fstat(file.fileno()).st_size
            self.start(200, size, "application/octet-stream", version=version)
            shutil.copyfileobj(file, self.wfile, 1 << 20)

    def check(self):
        if self.body.left > PIECE_BYTES:
            raise Refused("size")
        files = json.loads(self.body.read(self.body.left))
        if len(files) > PIECE:
            raise Refused("size")
        found = []
        with self.server.store.held(self.caller()):
            for file in files:
                try:
                    self.server.store.check(file["path"], file["size"])
                    found.append({})
                except Refused as refused:
                    found.append({"code": refused.code, **refused.facts})
        return {"files": found}

    def save(self):
        version = self.server.store.save(
            self.caller(), self.asked.get("path", ""), self.body, self.body.left, self.asked.get("from")
        )
        return {"version": version}

    def folder(self):
        self.server.store.make_folder(self.caller(), self.asked.get("path", ""))
        return {}

    def move(self):
        self.server.store.move(
            self.caller(), self.asked.get("path", ""), self.asked.get("to", ""), self.asked.get("from")
        )
        return {}

    def restore(self):
        version = self.server.store.restore(
            self.caller(), self.asked.get("path", ""), self.asked.get("version", ""), self.asked.get("from")
        )
        return {"version": version}

    def untrash(self):
        return {"path": self.server.store.untrash(self.caller(), self.asked.get("item", ""))}

    def undone(self):
        with self.server.store.held(self.caller()):
            return self.server.store.undone(self.caller(), self.asked.get("run"))

    def undo(self):
        return self.server.store.undo(self.caller(), self.asked.get("since", ""), self.asked.get("run"))

    def delete(self):
        return {"item": self.server.store.delete(self.caller(), self.asked.get("path", ""))}


class Server(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True
    request_queue_size = 64

    def __init__(self, path, store, first_uid):
        self.store, self.first_uid = store, first_uid
        self.places = defaultdict(lambda: threading.Semaphore(EACH))
        self.all_places = threading.Semaphore(AT_ONCE)
        self.open, self.counting = defaultdict(int), threading.Lock()
        Path(path).unlink(missing_ok=True)
        super().__init__(str(path), Handler)
        os.chmod(path, 0o660)

    def get_request(self):
        """The caller's address is their uid, as the kernel knows it, and their activation now."""
        request, _ = super().get_request()
        credentials = request.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
        uid = struct.unpack("3i", credentials)[1]
        try:
            since = self.store.people.since(uid - self.first_uid)
        except Exception:
            since = None  # the answer will say that the service cannot work
        return request, (uid, since)

    def count(self, uid, change):
        with self.counting:
            self.open[uid] += change
            return self.open[uid]

    def process_request(self, request, caller):
        """The limits count from here, before a byte of the request is read."""
        if self.count(caller[0], 1) > WAITING:
            self.shutdown_request(request)
            self.count(caller[0], -1)
        else:
            super().process_request(request, caller)

    def process_request_thread(self, request, caller):
        try:
            super().process_request_thread(request, caller)
        finally:
            self.count(caller[0], -1)


def main():
    options = argparse.ArgumentParser()
    options.add_argument("--root", default="/srv/company")
    options.add_argument("--people", default="/var/lib/1ma-names")
    options.add_argument("--socket", default="/run/1ma-team/sock")
    options.add_argument("--first-uid", type=int, default=20000)
    options.add_argument("--limit", type=int, default=100 * 1024 * 1024)
    options.add_argument("--spare-bytes", type=int, default=10**9)
    options.add_argument("--spare-files", type=int, default=1000)
    given = options.parse_args()
    os.umask(0o077)
    store = Store(given.root, People(given.people, given.first_uid), given.limit, given.spare_bytes, given.spare_files)
    def changes(store):
        while True:
            time.sleep(1)
            try:
                with store.held():
                    pass
            except Exception as error:
                copies.report(error)

    for work in (copies.run, clean.run, changes):
        threading.Thread(target=work, args=(store,), daemon=True).start()
    with Server(given.socket, store, given.first_uid) as server:
        server.serve_forever()


if __name__ == "__main__":
    sys.excepthook = lambda kind, error, tb: copies.report(error)
    main()
