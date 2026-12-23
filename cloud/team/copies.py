"""The text of a document beside it: one at a time through the reader, then published by the store.

A copy is text/<path of the file>/text.txt. A line that starts with "!! " says what is missing in
it. Only this file writes such lines, so counting them counts what could not be read.
"""
import codecs
import json
import re
import socket
import sys
import time
import traceback

from names import Refused

READER = "/run/1ma-read.sock"
LIMIT = 20_000_000
KINDS = {
    "docx": "docx", "docm": "docx", "doc": "doc", "pptx": "pptx", "pptm": "pptx", "pdf": "pdf",
    "xlsx": "excel", "xlsm": "excel", "xls": "excel",
}
# These are text already.
PLAIN = {"txt", "md", "csv", "tsv", "json", "xml", "html", "svg", "eml", "log", "yaml"}
WAITING, UNREADABLE = "!! not ready yet", "!! Text not readable"
CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")


def ending(name):
    return name.rpartition(".")[2].lower()


def first_state(name):
    """What a saved file's copy starts as; None for a file that needs none."""
    if ending(name) in PLAIN:
        return None
    return "waiting" if ending(name) in KINDS else "unreadable"


def headline(key, number, time):
    return f"File {key}, version {number}-{key[:8]}, saved {time[:10]}"


def short(head, state):
    """A copy without text."""
    return f"{head}\n{WAITING if state == 'waiting' else UNREADABLE}\n"


def ranges(numbers):
    found = []
    for number in numbers:
        if found and found[-1][1] == number - 1:
            found[-1][1] = number
        else:
            found.append([number, number])
    return ", ".join(str(a) if a == b else f"{a}-{b}" for a, b in found)


class Text:
    """The reader's answer, which is as little to be trusted as the document."""

    def __init__(self, stream):
        said = json.loads(stream.readline(1 << 20))
        self.stream, self.left = stream, int(said["size"])
        if self.left > LIMIT:
            raise ValueError("too long")
        self.pages = sorted({int(page) for page in said.get("pages", [])})
        self.cells = bool(said.get("cells"))
        self.words = False

    def pieces(self):
        """Lines, the longest ones in parts: whether a line starts here, and the text."""
        decoder, starts = codecs.getincrementaldecoder("utf-8")("replace"), True
        while self.left:
            piece = self.stream.readline(min(self.left, 1 << 16))
            if not piece:
                raise ValueError("cut")
            self.left -= len(piece)
            yield starts, decoder.decode(piece, not self.left)
            starts = piece.endswith(b"\n")

    def write(self, file, head):
        file.write(f"{head}\n")
        if self.pages:
            file.write(f"page{'s' if len(self.pages) > 1 else ''} {ranges(self.pages)} not readable\n")
        if self.cells:
            file.write("!! no saved value in some cells\n")
        missing = set(self.pages)
        for starts, text in self.pieces():
            # The reader's own lines, which name a place, start with a form feed.
            place = starts and text.startswith("\f")
            text = CONTROL.sub("", text)
            if starts and not place and text.startswith(("!! ", "== ")):
                text = f" {text}"
            file.write(text)
            page = place and re.fullmatch(r"== Page (\d{1,9}) ==\n?", text)
            if page and int(page[1]) in missing:
                file.write("!! page not readable\n")
            self.words = self.words or not place and bool(re.search(r"\w", text.replace("[picture]", "")))


def read(reader, kind, document, target, head):
    """Writes the copy and says what it became, or None when no reader started."""
    with socket.socket(socket.AF_UNIX) as line:
        # The reader is ended after 60 seconds, by systemd.
        line.settimeout(90)
        try:
            line.connect(reader)
            socket.send_fds(line, [kind.encode()], [document.fileno()])
            if line.recv(1) != b"+":
                return None
        except OSError:
            return None
        state = "ended"
        try:
            with line.makefile("rb") as stream, open(target, "w", encoding="utf-8", newline="") as file:
                text = Text(stream)
                text.write(file, head)
                state = "ready" if text.words else "unreadable"
        except (ValueError, KeyError, TypeError, AttributeError, ConnectionError, TimeoutError):
            pass  # the document ended its reader, or went over a limit
    if state != "ready":
        target.write_text(short(head, state), encoding="utf-8")
    return state


def one(store, reader=READER):
    """Reads the newest file that waits. False: later; None: nothing waits."""
    job = store.waiting()
    if not job:
        return None
    row, document = job
    with document, store.staging() as (stage, _), store.room(LIMIT, 1):
        target = stage / "text.txt"
        head = headline(row["item"], row["version"], row["time"])
        state = read(reader, KINDS[ending(row["name"])], document, target, head)
        if state:
            store.publish(row, state, target)
    return bool(state)


def run(store, reader=READER):
    """For as long as the service lives."""
    pause = 0
    while True:
        store.news.clear()
        try:
            done = one(store, reader)
        except Refused:
            done, pause = False, 60  # no room
        except Exception as error:
            print(type(error).__name__, *traceback.format_tb(error.__traceback__), file=sys.stderr, flush=True)
            done, pause = False, 60
        if done is None:
            store.news.wait()
        if done is not False:
            pause = 0
            continue
        # The last reader may still be on its way out; a missing one is tried again every minute.
        pause = min(60, pause * 2 or 0.05)
        if pause == 60:
            print("a document waits: no reader, or no room", file=sys.stderr, flush=True)
        time.sleep(pause)
