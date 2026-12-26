"""The finder: is given texts on a Unix socket and answers where people's data stands in them.

One connection is one request: a line of JSON in, a line of JSON out (README.md has the contract). The texts stay in
memory. Nothing written anywhere holds a character of them: not a log line, not an error, not a refusal."""

import asyncio
import hashlib
import json
import os
import sys
import threading
import time
from collections import OrderedDict
from contextlib import contextmanager
from itertools import islice
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))  # `python -I` leaves it out

from places import WORD, Repeats, final, merge  # noqa: E402
from rules import Row, clean, field, named, steps  # noqa: E402
from view import View  # noqa: E402

KNOWN = json.loads((HERE / "known.json").read_text("utf-8"))
WINDOW, SHARED = 1200, 120  # characters
STRETCH = 100_000  # characters of the repeat pass that take about as long as a window
PLACES = 1000  # of one rule; to find them takes about as long as a window or two
HELD = 1_600_000  # characters of requests in memory at once; with it reached the finder stays under its 0.9 GB
ITEM = 50  # an item takes as much memory as this many characters, before its text and its label
LINE = 8 * 1024 * 1024  # bytes of one request
CACHED = 200_000  # finished windows and items together with their places
CHUNK = 64 * 1024
SECONDS = 60
TURN = 0.05  # seconds of work before the next request is chosen; a window is never cut


class Refused(Exception):
    """The request breaks the contract. Its only argument is a fixed word."""


class Full(Exception):
    """With this request the bound would be passed."""


class Item:
    def __init__(self, given):
        if not isinstance(given, dict) or given.keys() - {"text", "label", "fresh", "identifier"}:
            raise Refused("item")
        self.text, self.label = given.get("text"), given.get("label")
        self.fresh, self.identifier = "fresh" in given, "identifier" in given
        if not isinstance(self.text, str):
            raise Refused("text")
        if "label" in given and not isinstance(self.label, str):
            raise Refused("label")
        if any(given.get(mark, True) is not True for mark in ("fresh", "identifier")):
            raise Refused("mark")
        if self.identifier and (self.fresh or "label" in given):
            raise Refused("mark")
        mark, label = "identifier" if self.identifier else "", units(self.label or "")
        # With its length in front a label may hold anything and still ends where it ends.
        whole = units(f"{mark}\0{len(label) // 2}\0") + label + units(self.text)
        self.sha256 = hashlib.sha256(whole).hexdigest()
        self.size = ITEM + len(self.text) + len(self.label or "")


def units(text):
    """The text as JavaScript counts it. It may hold half of a character pair, which UTF-8 has no form for."""
    return text.encode("utf-16-le", "surrogatepass")


def windows(text):
    """The pieces of a text the models read, as (start, end): each begins inside the one before it, so no name is lost at a cut."""
    start = 0
    while True:
        end = min(start + WINDOW, len(text))
        if end < len(text):
            space = text.rfind(" ", end - SHARED, end)
            end = space if space > start else end
        yield start, end
        if end == len(text):
            return
        start = end - SHARED


class Cache:
    """What was found, under a keyed digest of where; the least recently used goes first."""

    def __init__(self, room=CACHED):
        self.found, self.room, self.key = OrderedDict(), room, os.urandom(32)

    def name(self, text):
        return hashlib.blake2b(units(text), key=self.key, digest_size=16).digest()

    def get(self, name):
        if name in self.found:
            self.found.move_to_end(name)
            return self.found[name]
        return None

    def put(self, name, places):
        if name not in self.found:
            self.found[name] = tuple(places)
            self.room -= 1 + len(self.found[name])
            while self.room < 0:
                self.room += 1 + len(self.found.popitem(last=False)[1])


class Broken(Exception):
    """A known text was not found: a model does not work, whatever it answers."""


class Unread(Exception):
    """A text on which the view, the rules or the places fail. Only its own request is not answered."""


@contextmanager
def reading():
    """Around what depends on nothing but the text. The models do not belong here: an error of theirs ends the finder."""
    try:
        yield
    except MemoryError:
        raise
    except Exception as error:
        raise Unread from error


class Request:
    def __init__(self, items, answer, forgotten):
        self.items, self.size = items, sum(item.size for item in items)
        self.answer, self.forgotten = answer, forgotten  # called with the answer; called when its texts are let go
        self.left = 0  # windows and stretches still to do; a new request is looked at first, to count them
        self.given_up = self.done = False
        self.work = None


class Finder:
    """All work is done in one thread, in pieces; between two turns the next request is chosen."""

    def __init__(self, models):
        self.models = models
        self.windows, self.rules = Cache(CACHED // 2), Cache(CACHED // 2)
        self.unproven = {}  # windows found since both models last proved that they work
        self.waiting, self.more = [], threading.Condition()

    def add(self, request):
        request.work = self._work(request)
        with self.more:
            self.waiting.append(request)
            self.more.notify()

    def run(self):
        """Works until a known text fails; whoever waits then must not be answered."""
        others = 0.0  # seconds the others may still work before the oldest request has its turn
        while True:
            with self.more:
                while not self.waiting:
                    self.more.wait()
                # Whoever needs least is first; a quarter of the time is for the one who has waited longest.
                oldest = self.waiting[0]
                first = min(self.waiting, key=lambda r: (not r.given_up, r.left, r.size))
                request = first if others > 0 else oldest
            start = time.monotonic()
            end = start + TURN
            try:
                for _ in request.work:
                    if request.given_up or time.monotonic() > end:
                        break
                else:
                    request.done = True
            except Unread as error:
                note_error(error.__cause__)
                request.answer({"status": "broken"})
                request.done = True
            if request.given_up and not request.done:
                self.prove()  # what it has found so far is kept for when it comes again
            spent = time.monotonic() - start
            others = 3 * spent if request is oldest else others - spent
            if request.given_up or request.done:
                with self.more:
                    self.waiting.remove(request)
                request.forgotten()

    def prove(self):
        """Both models find the name only they can find. What was found before this moment may then be kept."""
        found = [final(View(known["text"]), self.models.find(known["text"]), []) for known in KNOWN]
        for known, places in zip(KNOWN, found):
            start = known["text"].index(known["name"])
            if not any(a <= start and start + len(known["name"]) <= b and k == "PERSON" for a, b, k in places):
                raise Broken
        for name, places in self.unproven.items():
            self.windows.put(name, places)
        self.unproven = {}
        return {known["text"]: places for known, places in zip(KNOWN, found)}

    def _work(self, request):
        """The whole way of one request; every `yield` ends a piece."""
        repeats, texts = Repeats(), {known["text"] for known in KNOWN}
        plain = [item for item in request.items if not item.identifier and not (item.fresh and item.text in texts)]
        for item in request.items:
            with reading():
                item.view, item.places = View(item.text), []
            yield
        for item in plain:
            rows = item.view.rows
            item.windows = [(a, b, self.windows.name(rows[a:b])) for a, b in windows(rows)]
            yield
        missing = {name for item in plain for *_, name in item.windows if item.fresh or self._found(name) is None}
        request.left = len(missing) + request.size // STRETCH
        for item in plain:
            item.numbers = None if item.fresh else self.rules.get(name := self.rules.name(item.sha256))
            if item.numbers is None:
                item.numbers = []
                with reading():
                    if item.label and (kind := field(item.label)):
                        item.numbers += named(kind, clean(item.view))
                with reading():
                    todo = steps(item.view)
                for step in todo:
                    with reading():
                        places = some = iter(step())
                    while some:
                        with reading():
                            item.numbers += (some := [*islice(places, PLACES)])
                        yield
                if not item.fresh:
                    self.rules.put(name, item.numbers)
        for item in plain:
            item.names = []
            for start, end, name in item.windows:
                places = None if item.fresh else self._found(name)
                if places is None:
                    places = self.models.find(item.view.rows[start:end])
                    if not item.fresh:
                        self.unproven[name] = places
                    yield
                if name in missing:
                    missing.remove(name)
                    request.left -= 1
                item.names += [(start + a, start + b, kind) for a, b, kind in places]
        known = self.prove()
        yield
        several, names = [], set()  # the rows of fields that have more than one; the words of all names that were found
        for item in plain:
            with reading():
                rows = sorted(n for n in item.numbers if isinstance(n, Row))
                learned = item.places = final(item.view, item.names, item.numbers, None if rows else repeats)
                numbers = [n for n in item.numbers if not isinstance(n, Row)]
                if rows:  # hidden here; elsewhere they count together, or by what else was found in them
                    learned = final(item.view, item.names, numbers, repeats)
                    repeats.learn(item.view, sorted({(*n.whole, n[2]) for n in rows}))
                    several.append((item.view, rows))
                people = [(a, b) for a, b, kind in (*learned, *item.names, *numbers) if kind == "PERSON"]  # also inside a longer address
                names.update(w for a, b in people for w in WORD.findall(item.view.rows, a, b) if len(w) > 1)
                repeats.learn(item.view, learned)
            yield
        for view, rows in several:
            with reading():
                repeats.learn_rows(view, rows, names)
        for item in request.items:
            if item.fresh and item.text in known:
                item.places = known[item.text]
                continue
            found = []
            for at in range(0, len(item.view.rows), STRETCH):
                with reading():
                    found += repeats.find(item.view, at, at + STRETCH)
                yield
            with reading():
                item.places = merge(item.places + found)
        with reading():
            places = [[item.view.place(*place) for place in item.places] for item in request.items]
        request.answer(
            {"status": "ok", "items": [{"sha256": i.sha256, "places": p} for i, p in zip(request.items, places)]}
        )

    def _found(self, name):
        found = self.windows.get(name)
        return self.unproven.get(name) if found is None else found


class Server:
    """Reads requests, keeps the bound, answers. A request that is not finished in time is given up."""

    def __init__(self, finder):
        self.finder, self.held = finder, 0
        self.one, self.gone = asyncio.Lock(), asyncio.Event()

    async def serve(self, path):
        loop = asyncio.get_running_loop()
        # The default handler would print what was being worked on.
        loop.set_exception_handler(lambda _, context: note("error", type(context.get("exception")).__name__))
        threading.Thread(target=self._work, args=(loop,), daemon=True).start()
        Path(path).unlink(missing_ok=True)
        os.umask(0o117)  # the socket is for this user and its group
        self.open = set()
        server = await asyncio.start_unix_server(self._connection, path, limit=CHUNK)
        note("ready")
        await self.gone.wait()
        server.close()
        await asyncio.wait([*self.open, asyncio.create_task(asyncio.sleep(0))], timeout=1)

    def _work(self, loop):
        try:
            self.finder.run()
        except BaseException as error:
            note_error(error)
            loop.call_soon_threadsafe(self.gone.set)

    async def _connection(self, reader, writer):
        self.open.add(task := asyncio.current_task())
        try:
            answer = await self._answer(reader)
            if answer:
                writer.write(json.dumps(answer, separators=(",", ":")).encode() + b"\n")
                await writer.drain()
        except OSError:
            pass  # the asker is gone
        finally:
            writer.close()
            self.open.discard(task)

    async def _answer(self, reader):
        """None when the asker has gone; nobody reads an answer then."""
        loop = asyncio.get_running_loop()
        until, request, waits = loop.time() + SECONDS, None, []
        try:
            async with asyncio.timeout_at(until), self.one:  # one body at a time, or 24 of them would fill the memory
                items = read(await receive(reader), HELD - self.held)
                size = sum(item.size for item in items)
                if self.held + size > HELD:
                    raise Full
                self.held += size
            answer = loop.create_future()
            request = Request(
                items,
                lambda given: loop.call_soon_threadsafe(self._deliver, answer, given),
                lambda: loop.call_soon_threadsafe(self._forget, size),
            )
            self.finder.add(request)
            waits = [answer, asyncio.create_task(self.gone.wait()), asyncio.create_task(reader.read(1))]
            async with asyncio.timeout_at(until):
                await asyncio.wait(waits, return_when=asyncio.FIRST_COMPLETED)
            if self.gone.is_set():
                return {"status": "broken"}
            return answer.result() if answer.done() else None
        except Refused as error:
            return {"status": "refused", "why": error.args[0]}
        except (TimeoutError, Full):
            return {"status": "not ready"}
        finally:
            for wait in waits:
                wait.cancel()
            if request:
                request.given_up = True

    @staticmethod
    def _deliver(answer, given):
        if not answer.done():
            answer.set_result(given)

    def _forget(self, size):
        self.held -= size


async def receive(reader):
    line = bytearray()
    while b"\n" not in line[-CHUNK:]:
        part = await reader.read(CHUNK)
        if not part:
            raise ConnectionError
        line += part
        if len(line) > LINE:
            raise Refused("json")
    return line


def read(line, room):
    """The items of a request. They are counted while the line is read: objects without a text fill the memory too."""

    def count(given):
        nonlocal room
        room -= ITEM
        if room < 0:
            raise Full
        return given

    try:
        given = json.loads(line, object_hook=count)
    except (ValueError, RecursionError):
        raise Refused("json") from None
    if not isinstance(given, list) or not given:
        raise Refused("list")
    return [Item(one) for one in given]


def note_error(error):
    """Its type and where it was raised; its words may hold a text."""
    at = error.__traceback__
    while at.tb_next:
        at = at.tb_next
    note("broken", type(error).__name__, Path(at.tb_frame.f_code.co_filename).name, at.tb_lineno)


def note(*words):
    print("finder:", *words, file=sys.stderr, flush=True)


def main(models, path):
    """Serves until a model stops working; systemd then starts it again, with empty caches."""
    finder = Finder(models)
    try:
        finder.prove()
    except Broken:
        note("broken", "at start")
        return 1
    asyncio.run(Server(finder).serve(path))
    return 1


if __name__ == "__main__":
    from models import Models

    sys.exit(main(Models(sys.argv[1]), sys.argv[2]))
