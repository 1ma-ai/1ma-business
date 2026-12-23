"""Reads one document and sends its text back in parts: pages, slides, sheets, or a whole Word file.

systemd starts one for every document (1ma-read@.service). It has no network, no files but the one
handed in, and no place to write. The answer is "+" once it can begin, a line of JSON that lists the
parts, and their bytes. If it ends after "+" without an answer, the document is not readable.
"""
import json
import os
import re
import secrets
import socket
import subprocess
import sys
import zipfile
from collections import defaultdict
from io import BytesIO
from xml.etree.ElementTree import iterparse, parse

PROGRAMS = "/opt/company/service/reader"
# A page with less text than this under a picture of this many square inches is a scan with a stamp.
FEW_LETTERS, LARGE_PICTURE = 200, 10
# Raised and lowered digits have signs of their own, so that 89 with a raised 90 is not 8990.
RAISED = str.maketrans("0123456789", "⁰¹²³⁴⁵⁶⁷⁸⁹")
LOWERED = str.maketrans("0123456789", "₀₁₂₃₄₅₆₇₈₉")


def run(file, *argv, **more):
    os.lseek(file, 0, os.SEEK_SET)
    source = more or {"stdin": file}
    return subprocess.run(argv, **source, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True).stdout


# Word and PowerPoint: pandoc's own tree, so that a table row stays one line and a slide its number.


def inline(parts):
    text = ""
    for part in parts:
        kind, inside = part["t"], part.get("c")
        if kind == "Str":
            text += inside
        elif kind in ("Space", "SoftBreak", "LineBreak"):
            text += " "
        elif kind == "Image":
            text += "[picture]"
        elif kind == "Note":
            text += f" (note: {flat(inside)})"
        elif kind in ("Code", "Math", "RawInline"):
            text += inside[1]
        elif kind == "Strikeout":
            text += f"~~{inline(inside)}~~"
        elif kind == "Superscript":
            text += moved(inline(inside), "^", RAISED)
        elif kind == "Subscript":
            text += moved(inline(inside), "_", LOWERED)
        else:  # the text of the others is their only list of parts
            text += inline(next((x for x in [inside, *inside] if x and is_parts(x)), []))
    return text


def moved(text, sign, digits):
    if re.fullmatch("[0-9]+", text):
        return text.translate(digits)
    return f"{sign}({text})" if text.strip() else text


def is_parts(value):
    return isinstance(value, list) and all(isinstance(part, dict) and "t" in part and part["t"] != "" for part in value)


def flat(blocks):
    return " ".join(line.strip() for line in lines(blocks) if line.strip())


def table(rows):
    below = {}
    for _, cells in rows:
        line, cells = [], list(cells)
        while cells or below.get(len(line)):
            if below.get(len(line)):
                below[len(line)] -= 1
                line.append("")
                continue
            _, _, down, across, blocks = cells.pop(0)
            for number in range(across):
                below[len(line)] = down - 1
                line.append("" if number else flat(blocks))
        yield f"| {' | '.join(line)} |"


def lines(blocks, slides=False):
    """Lines of text; with `slides`, the number of a slide before its lines."""
    for block in blocks:
        kind, inside = block["t"], block.get("c")
        if kind in ("Plain", "Para"):
            yield inline(inside)
        elif kind == "Header":
            level, (name, _, _), parts = inside
            if slides and re.fullmatch(r"slide-\d+", name):
                yield int(name[6:])
                title = inline(parts)
                if title != f"Slide {name[6:]}":  # pandoc's own title for a slide without one
                    yield title
            else:
                yield from ("", f"{'#' * level} {inline(parts)}")
        elif kind in ("OrderedList", "BulletList"):
            first = inside[0][0] if kind == "OrderedList" else None
            for number, item in enumerate(inside[1] if first is not None else inside):
                start = f"{first + number}. " if first is not None else "- "
                for line in lines(item):
                    yield start + line
                    start = "   "
        elif kind == "DefinitionList":
            for term, meanings in inside:
                yield f"{inline(term)}: {' '.join(map(flat, meanings))}"
        elif kind == "LineBlock":
            yield from map(inline, inside)
        elif kind == "Table":
            _, caption, _, head, bodies, foot = inside
            yield from ("", *lines(caption[1]))
            yield from table([*head[1], *(row for body in bodies for row in body[2] + body[3]), *foot[1]])
            yield ""
        elif kind in ("CodeBlock", "RawBlock"):
            yield inside[1]
        elif kind == "Figure":
            yield from lines(inside[2])
        elif kind in ("Div", "BlockQuote"):
            yield from lines(inside[1] if kind == "Div" else inside, slides)


def with_a_first_line(file, ours):
    """The Word file with the line `ours` above its text.

    What stands first in the styles Title, Subtitle, Author, Date and Abstract is no text for pandoc:
    it keeps one title of several and forgets their order. Below another line they are lines too.
    """
    os.lseek(file, 0, os.SEEK_SET)
    whole = BytesIO(os.fdopen(os.dup(file), "rb").read())
    with zipfile.ZipFile(whole, "a") as book:
        links = parse(book.open("_rels/.rels")).getroot()
        name = next(link.get("Target") for link in links if link.get("Type").endswith("/officeDocument")).lstrip("/")
        member = book.getinfo(name)
        line = rb"\g<0><\1p><\1r><\1t>%b</\1t></\1r></\1p>" % ours.encode()
        text, found = re.subn(rb"<(\w+:)?body\b[^>]*>", line, book.read(member), count=1)
        if not found:
            raise ValueError("not a Word file")
        book.infolist().remove(member)
        book.writestr(name, text)
    return whole.getvalue()


def pandoc(file, kind):
    # No document can hold this line already.
    ours = secrets.token_hex(16)
    source = {"input": with_a_first_line(file, ours)} if kind == "docx" else {}
    tree = json.loads(run(file, f"{PROGRAMS}/pandoc", "--sandbox", "-f", kind, "-t", "json", **source))
    blocks = tree["blocks"]
    if kind == "docx":
        # Only our own line is dropped, and only if nothing stood above it.
        if tree["meta"] or list(lines(blocks[:1])) != [ours]:
            raise ValueError("the first line is not ours")
        return [({}, "\n".join(lines(blocks[1:])))]
    slides = []
    for line in lines(blocks, slides=True):
        if isinstance(line, int):
            slides.append(({"slide": line}, []))
        else:
            slides[-1][1].append(line)
    return [(slide, "\n".join(text)) for slide, text in slides]


def old_word(file):
    start = os.pread(file, 8, 0)
    if start.startswith(b"PK"):
        return pandoc(file, "docx")
    if start != bytes.fromhex("d0cf11e0a1b11ae1"):
        raise ValueError("not a Word file")
    return [({}, run(file, "/usr/bin/catdoc", "-w", "-d", "utf-8").decode())]


# PDF


def pdf(file):
    pages = run(file, "/usr/bin/pdftotext", "-layout", "-enc", "UTF-8", "-", "-").decode().split("\f")[:-1]
    letters = [len(re.findall(r"\w", page)) for page in pages]
    covered = defaultdict(float)
    if any(0 < count < FEW_LETTERS for count in letters):
        for row in run(file, "/usr/bin/pdfimages", "-list", "-").decode().splitlines()[2:]:
            page, _, _, width, height, *more = row.split()
            across, down = map(float, more[-4:-2])
            if min(across, down) >= 1:  # fewer dots per inch make a line or a shade, never a scan
                covered[int(page)] += int(width) / across * int(height) / down
    return [
        (
            {"page": number, "missing": not count or count < FEW_LETTERS and covered[number] >= LARGE_PICTURE},
            text,
        )
        for number, (count, text) in enumerate(zip(letters, pages), 1)
    ]


# Excel


def column(number):
    name = ""
    while number:
        number, rest = divmod(number - 1, 26)
        name = chr(65 + rest) + name
    return name


def cells_without_value(file):
    """What calamine shows as empty: a formula nobody has calculated, and an error. By sheet and cell."""
    found, pictures = defaultdict(dict), 0
    with zipfile.ZipFile(os.fdopen(os.dup(file), "rb")) as book:
        pictures = sum(name.startswith("xl/media/") for name in book.namelist())
        if "xl/workbook.xml" not in book.namelist():
            return found, pictures
        links = {link.get("Id"): link.get("Target") for link in parse(book.open("xl/_rels/workbook.xml.rels")).getroot()}
        for sheet in parse(book.open("xl/workbook.xml")).getroot().iterfind("{*}sheets/{*}sheet"):
            target = links[next(value for name, value in sheet.items() if name.endswith("}id"))]
            place = target[1:] if target.startswith("/") else f"xl/{target}"
            for _, node in iterparse(book.open(place)):
                if node.tag.endswith("}c"):
                    # None without the element; "" is an empty text, if the cell says that it is a text.
                    value, kind = node.findtext("{*}v"), node.get("t")
                    if node.find("{*}f") is not None and (value is None or not value and kind != "str"):
                        found[sheet.get("name")][node.get("r")] = "no saved value"
                    elif kind == "e":
                        found[sheet.get("name")][node.get("r")] = value or "error"
                elif node.tag.endswith("}row"):
                    node.clear()
    return found, pictures


def shown(value):
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return re.sub(r"\s+", " ", str(value)).strip()


def excel(file):
    sys.path.insert(0, PROGRAMS)
    from python_calamine import CalamineWorkbook, SheetVisibleEnum

    zipped = os.pread(file, 2, 0) == b"PK"
    special, pictures = cells_without_value(file) if zipped else ({}, 0)
    os.lseek(file, 0, os.SEEK_SET)
    book = CalamineWorkbook.from_object(os.fdopen(os.dup(file), "rb"))
    sheets = []
    for sheet in book.sheets_metadata:
        own = special.get(sheet.name, {})
        rows = defaultdict(dict)
        try:
            for number, row in enumerate(book.get_sheet_by_name(sheet.name).to_python(skip_empty_area=False), 1):
                rows[number] = {place: shown(value) for place, value in enumerate(row, 1) if value != ""}
        except Exception:
            if own or sheet.typ.name == "WorkSheet":
                raise
            continue  # a sheet that is only a chart
        for cell, value in own.items():
            name, number = re.fullmatch(r"([A-Z]+)(\d+)", cell).groups()
            place = 0
            for letter in name:
                place = place * 26 + ord(letter) - 64
            rows[int(number)][place] = f"[{value}]"
        text = []
        for number in sorted(rows):
            if rows[number]:
                cells = " | ".join(f"{column(place)}={rows[number][place]}" for place in sorted(rows[number]))
                text.append(f"{sheet.name}!{number}: {cells}")
        about = {
            "sheet": sheet.name,
            "hidden": sheet.visible != SheetVisibleEnum.Visible,
            "cells": "no saved value" in own.values(),
        }
        sheets.append((about, text))
    if sheets:  # which sheet a picture lies on is not known here
        sheets[-1][1].extend(["[picture]"] * pictures)
    return [(about, "\n".join(text)) for about, text in sheets]


# With every program that a document of the kind may need.
READ = {
    "docx": (lambda file: pandoc(file, "docx"), f"{PROGRAMS}/pandoc"),
    "pptx": (lambda file: pandoc(file, "pptx"), f"{PROGRAMS}/pandoc"),
    "doc": (old_word, "/usr/bin/catdoc", f"{PROGRAMS}/pandoc"),
    "pdf": (pdf, "/usr/bin/pdftotext", "/usr/bin/pdfimages"),
    "excel": (excel, f"{PROGRAMS}/python_calamine"),
}


def main():
    line = socket.socket(fileno=0)
    kind, files, _, _ = socket.recv_fds(line, 16, 1)
    read, *programs = READ[kind.decode()]
    if not all(map(os.path.exists, programs)):
        return
    # From here on an end without an answer is the document's doing.
    line.sendall(b"+")
    parts = [(about, text.encode(errors="replace")) for about, text in read(files[0])]
    line.sendall(json.dumps([about | {"size": len(text)} for about, text in parts]).encode() + b"\n")
    for _, text in parts:
        line.sendall(text)


if __name__ == "__main__":
    main()
