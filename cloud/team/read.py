"""Reads one document and sends its text back, each part under the name of its place.

systemd starts one for every document (1ma-read@.service). It has no network, no files but the one
handed in, and no place to write. If it ends without an answer, the document is not readable.
"""
import json
import os
import re
import socket
import subprocess
import sys
import zipfile
from collections import defaultdict
from xml.etree.ElementTree import iterparse, parse

PROGRAMS = "/opt/company/service/reader"
# A page with less text than this under a picture of this many square inches is a scan with a stamp.
FEW_LETTERS, LARGE_PICTURE = 200, 40


def run(file, *argv):
    os.lseek(file, 0, os.SEEK_SET)
    return subprocess.run(argv, stdin=file, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True).stdout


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
        else:  # the text of the others is their only list of parts
            text += inline(next((x for x in [inside, *inside] if x and is_parts(x)), []))
    return text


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
    for block in blocks:
        kind, inside = block["t"], block.get("c")
        if kind in ("Plain", "Para"):
            yield inline(inside)
        elif kind == "Header":
            level, (name, _, _), parts = inside
            if slides and re.fullmatch(r"slide-\d+", name):
                title = inline(parts)  # pandoc's own title for a slide without one is its number
                yield from ("", f"== Slide {name[6:]} ==" + ("" if title == f"Slide {name[6:]}" else f" {title}"))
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


def pandoc(file, kind):
    tree = json.loads(run(file, f"{PROGRAMS}/pandoc", "--sandbox", "-f", kind, "-t", "json"))
    return {}, "\n".join(lines(tree["blocks"], slides=kind == "pptx"))


def old_word(file):
    start = os.pread(file, 8, 0)
    if start.startswith(b"PK"):
        return pandoc(file, "docx")
    if start != bytes.fromhex("d0cf11e0a1b11ae1"):
        raise ValueError("not a Word file")
    return {}, run(file, "/usr/bin/catdoc", "-w", "-d", "utf-8").decode()


# PDF


def pdf(file):
    pages = run(file, "/usr/bin/pdftotext", "-layout", "-enc", "UTF-8", "-", "-").decode().split("\f")[:-1]
    letters = [len(re.findall(r"\w", page)) for page in pages]
    covered = defaultdict(float)
    if any(0 < count < FEW_LETTERS for count in letters):
        for row in run(file, "/usr/bin/pdfimages", "-list", "-").decode().splitlines()[2:]:
            page, _, _, width, height, *more = row.split()
            across, down = more[-4:-2]
            if int(across) and int(down):
                covered[int(page)] += int(width) / int(across) * int(height) / int(down)
    missing = [
        number
        for number, count in enumerate(letters, 1)
        if not count or count < FEW_LETTERS and covered[number] >= LARGE_PICTURE
    ]
    text = "\n".join(f"== Page {number} ==\n{page}" for number, page in enumerate(pages, 1))
    return {"pages": missing, "of": len(pages)}, text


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
                    value = node.findtext("{*}v")
                    if node.get("t") == "e":
                        found[sheet.get("name")][node.get("r")] = value or "error"
                    elif not value and node.get("t") != "str" and node.find("{*}f") is not None:
                        found[sheet.get("name")][node.get("r")] = "no saved value"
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
    text, empty = [], 0
    for sheet in book.sheets_metadata:
        own = special.get(sheet.name, {})
        empty += sum(value == "no saved value" for value in own.values())
        text.append(f"\n== Sheet {sheet.name} ==" + ("" if sheet.visible == SheetVisibleEnum.Visible else " (hidden)"))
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
        for number in sorted(rows):
            if rows[number]:
                cells = " | ".join(f"{column(place)}={rows[number][place]}" for place in sorted(rows[number]))
                text.append(f"{sheet.name}!{number}: {cells}")
    text += ["[picture]"] * pictures
    return {"cells": empty}, "\n".join(text)


READ = {
    "docx": lambda file: pandoc(file, "docx"),
    "pptx": lambda file: pandoc(file, "pptx"),
    "doc": old_word,
    "pdf": pdf,
    "excel": excel,
}


def main():
    line = socket.socket(fileno=0)
    # From here on an end without an answer is the document's doing.
    line.sendall(b"+")
    kind, files, _, _ = socket.recv_fds(line, 16, 1)
    said, text = READ[kind.decode()](files[0])
    text = text.encode(errors="replace")
    line.sendall(json.dumps({**said, "size": len(text)}).encode() + b"\n")
    line.sendall(text)


if __name__ == "__main__":
    main()
