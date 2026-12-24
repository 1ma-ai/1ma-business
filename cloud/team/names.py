"""What a file or folder may be called. The closed list is refused.json."""
import json
import unicodedata
from fnmatch import fnmatchcase
from pathlib import Path

closed = json.loads(Path(__file__).with_name("refused.json").read_text())
FORBIDDEN = set('<>:"\\|?*\u2028\u2029')
# They make a name read differently from what it is: invoice_fdp.exe.
DIRECTION = set("\u061c\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069")

# A whole path is shorter.
LONGEST = 400


class Refused(Exception):
    """`code` is what the page and the command turn into a sentence."""

    def __init__(self, code, **facts):
        super().__init__(code)
        self.code = code
        self.facts = facts


def folded(name):
    """Two names with the same folded form are one name on Windows and macOS."""
    return unicodedata.normalize("NFC", unicodedata.normalize("NFD", name).casefold())


def matches(name, patterns):
    return any(fnmatchcase(name, pattern) for pattern in patterns)


def check_part(name, folder):
    plain = folded(name).rstrip(". ")
    if not folder and matches(folded(name), closed["skipped"]):
        raise Refused("skipped")
    if matches(plain, closed["names"]):
        raise Refused("type")
    ending = plain.rpartition(".")[2].strip() if "." in plain else ""
    if folder:
        if ending in closed["folders"]:
            raise Refused("type")
    elif ending in closed["archives"]:
        raise Refused("archive")
    elif ending in closed["programs"] or ending in closed["code"]:
        raise Refused("type")
    if (
        not name
        or len(name) > 120
        or len(name.encode()) > 240
        or name[0] in ".-"
        or name[-1] in ". "
        or any(c in FORBIDDEN or c in DIRECTION or unicodedata.category(c) == "Cc" for c in name)
    ):
        raise Refused("name")


def check(path, folder=False):
    """The parts of an accepted path, normalised. Everything before the last is a folder."""
    try:
        path = unicodedata.normalize("NFC", path)
        path.encode()
    except (TypeError, UnicodeEncodeError):
        raise Refused("name") from None
    parts = path.split("/")
    for part in parts[:-1]:
        check_part(part, True)
    check_part(parts[-1], folder)
    if len(path) >= LONGEST or folded(parts[0]) == "knowledge":
        raise Refused("name")
    return parts
