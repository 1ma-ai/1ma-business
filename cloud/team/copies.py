"""The text of a document beside it: one at a time through the reader, then published by the store.

A copy is text/<path of the file>/text.txt. A line that starts with "!! " says what is missing in
it. Only this file writes such lines and those that name a place, so they can be counted and trusted.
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
# Bytes of one answer, and of a line that is looked at in one go.
LIMIT, PIECE = 20_000_000, 1 << 16
KINDS = {
    "docx": "docx", "docm": "docx", "doc": "doc", "pptx": "pptx", "pptm": "pptx", "pdf": "pdf",
    "xlsx": "excel", "xlsm": "excel", "xls": "excel",
}
# These are text already.
PLAIN = {"txt", "md", "csv", "tsv", "json", "xml", "html", "svg", "eml", "log", "yaml"}
# What a part of a document is called, and what the reader says about it besides its size.
PLACE = {"pdf": "page", "pptx": "slide", "excel": "sheet"}
FIELDS = {"page": ("page", "missing"), "slide": ("slide",), "sheet": ("sheet", "hidden", "cells")}
FLAGS = {"missing", "hidden", "cells"}
WAITING, UNREADABLE = "!! not ready yet", "!! Text not readable"
CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")
# With these, every sign that ends a line for some programs, but for the end of a line itself.
SEPARATOR = re.compile("[\u2028\u2029]")


def report(error):
    print(type(error).__name__, *traceback.format_tb(error.__traceback__), file=sys.stderr, flush=True)


def ending(path):
    """Of the file's own name; "" without a dot, whatever its folders are called."""
    _, dot, last = path.rpartition("/")[2].rpartition(".")
    return last.lower() if dot else ""


def first_state(name):
    """What a saved file's copy starts as; None for a file that needs none."""
    if ending(name) in PLAIN:
        return None
    return "waiting" if ending(name) in KINDS else "unreadable"


def headline(key, number, sha256, time):
    return f"File {key}, version {number}-{key[:8]}-{sha256[:8]}, sha256 {sha256[:8]}, saved {time[:10]}"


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


def listed(line, kind):
    """The reader's list of parts, which is as little to be trusted as the document."""
    parts, place = json.loads(line), PLACE.get(kind)
    last, names = 0, set()
    for part in parts:
        if set(part) != {"size", *FIELDS.get(place, ())} or type(part["size"]) is not int or part["size"] < 0:
            raise ValueError("part")
        if any(type(part[flag]) is not bool for flag in FLAGS & set(part)):
            raise ValueError("flag")
        if place == "sheet":
            name = part[place] = " ".join(CONTROL.sub("", part[place]).split())
            if name in names:
                raise ValueError("sheet")
            names.add(name)
        elif place:
            if type(part[place]) is not int or part[place] <= last:
                raise ValueError("number")
            last = part[place]
    if not place and len(parts) != 1:
        raise ValueError("parts")
    if len(line) + sum(part["size"] for part in parts) > LIMIT:
        raise ValueError("too long")
    return parts, place


def pieces(stream, left):
    """The lines of one part, the longest ones in several pieces."""
    decoder, starts = codecs.getincrementaldecoder("utf-8")("replace"), True
    while left:
        piece = stream.readline(min(left, PIECE))
        if not piece:
            raise ValueError("cut")
        left -= len(piece)
        text = CONTROL.sub("", SEPARATOR.sub(" ", decoder.decode(piece, not left)))
        if starts and text.startswith(("!! ", "== ")):
            text = f" {text}"
        elif starts and len(text) < 3 and len(piece) == PIECE:
            raise ValueError("not text")  # what this line starts with would show only in the next piece
        yield text
        starts = piece.endswith(b"\n")


def write(stream, kind, file, head):
    """Writes the copy; True when it holds a word that was not under a missing page."""
    parts, place = listed(stream.readline(1 << 20), kind)
    missing = [part[place] for part in parts if part.get("missing")]
    file.write(f"{head}\n")
    if missing:
        file.write(f"page{'s' if len(missing) > 1 else ''} {ranges(missing)} not readable\n")
    if any(part.get("cells") for part in parts):
        file.write("!! no saved value in some cells\n")
    words = False
    for part in parts:
        if place:
            file.write(f"== {place.title()} {part[place]}{' (hidden)' if part.get('hidden') else ''} ==\n")
        if part.get("missing"):
            file.write("!! page not readable\n")
        text = "\n"
        for text in pieces(stream, part["size"]):
            file.write(text)
            words = words or not part.get("missing") and bool(re.search(r"\w", text.replace("[picture]", "")))
        if not text.endswith("\n"):
            file.write("\n")
    if stream.read(1):
        raise ValueError("more than was listed")
    return words


def read(reader, kind, document, target, head, began):
    """Writes the copy and says what it became, or None when no reader could begin."""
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
        began()
        state = "ended"
        try:
            with line.makefile("rb") as stream, open(target, "w", encoding="utf-8", newline="") as file:
                state = "ready" if write(stream, kind, file, head) else "unreadable"
        except (ValueError, TypeError, RecursionError, ConnectionError, TimeoutError):
            pass  # the document ended its reader, or went over a limit
    if state != "ready":
        target.write_text(short(head, state), encoding="utf-8")
    return state


def one(store, reader=READER):
    """Reads the newest file that waits. False: later; None: nothing waits."""
    job = store.waiting()
    if not job:
        return None
    row, path, document = job
    with document, store.staging() as (stage, _), store.room(LIMIT, 1):
        target = stage / "text.txt"
        head = headline(row["item"], row["version"], row["sha256"], row["time"])
        state = read(reader, KINDS[ending(path)], document, target, head, lambda: store.begun(row))
        if state:
            store.publish(row, path, state, stage)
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
            report(error)
            done, pause = False, 60
        if done is None and not store.news.wait(3600):
            store.again()
        if done is not False:
            pause = 0
            continue
        # The last reader may still be on its way out; a missing one is tried again every minute.
        pause = min(60, pause * 2 or 0.05)
        if pause == 60:
            print("a document waits: no reader, or no room", file=sys.stderr, flush=True)
        time.sleep(pause)
