"""Reads one document and sends its text back in parts: pages, slides, sheets, or a whole Word file.

systemd starts one for every document (1ma-read@.service). It has no network, no files but the one
handed in, and no place to write. The answer is "+" once it can begin, a line of JSON that lists the
parts, and their bytes. If it ends after "+" without an answer, the document is not readable.
"""
import json
import os
import posixpath
import re
import secrets
import socket
import subprocess
import sys
import zipfile
from collections import defaultdict
from io import BytesIO
from xml.etree.ElementTree import TreeBuilder, iterparse, parse
from xml.parsers.expat import ParserCreate
from xml.sax.saxutils import escape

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


# Word: the numbers it puts in front of paragraphs by itself. The file holds only the rules for them, and
# pandoc gives a plain list or nothing. How to count follows ListItemRetriever of Open-Xml-PowerTools
# (MIT License, Copyright (c) Microsoft Corporation).


def repeated(alphabet):
    """a, b … z, aa, bb …"""
    return lambda number: alphabet[(number - 1) % len(alphabet)] * ((number - 1) // len(alphabet) + 1)


def roman(number):
    text = ""
    for value, sign in zip(
        (1000, 900, 500, 400, 100, 90, 50, 40, 10, 9, 5, 4, 1),
        ("m", "cm", "d", "cd", "c", "xc", "l", "xl", "x", "ix", "v", "iv", "i"),
    ):
        text += sign * (number // value)
        number %= value
    return text


LATIN, RUSSIAN = "abcdefghijklmnopqrstuvwxyz", "абвгдежзиклмнопрстуфхцчшщ"
# The least and the largest number that a format is known for, and its text. No other format is guessed.
FORMATS = {
    "none": (0, 32767, lambda number: ""),
    "decimal": (0, 32767, str),
    "decimalZero": (0, 32767, "{:02}".format),
    "lowerLetter": (1, 780, repeated(LATIN)),
    "upperLetter": (1, 780, repeated(LATIN.upper())),
    # Programs that know Word disagree whether "ы" is the next letter.
    "russianLower": (1, 25, repeated(RUSSIAN)),
    "russianUpper": (1, 25, repeated(RUSSIAN.upper())),
    "lowerRoman": (1, 3999, roman),
    "upperRoman": (1, 3999, lambda number: roman(number).upper()),
}
# Bytes of a part that becomes a tree, elements in one another, and styles that stand on one another.
PART, DEPTH, STYLES = 16 << 20, 200, 50


def plain_name(name):
    return sys.intern(name.rpartition(" ")[2])


def tree(data):
    """The elements by their names without a namespace, a paragraph with its place in `data`; no text."""
    made, reader, depth = TreeBuilder(), ParserCreate(namespace_separator=" "), 0

    def refuse(*_):
        raise ValueError("declarations")

    def start(name, about):
        nonlocal depth
        depth += 1
        if depth > DEPTH:
            raise ValueError("too deep")
        name, plain = plain_name(name), {plain_name(key): value for key, value in about.items()}
        if name in ("p", "pPr"):
            plain["at"] = reader.CurrentByteIndex
        made.start(name, plain)

    def end(name):
        nonlocal depth
        depth -= 1
        made.end(plain_name(name))

    reader.StartDoctypeDeclHandler = refuse
    reader.StartElementHandler = start
    reader.EndElementHandler = end
    reader.Parse(data, True)
    reader.StartElementHandler = None  # it holds the reader, and both would hold the tree
    return made.close()


def value(node, path):
    found = node.find(path)
    return None if found is None else found.get("val")


def is_on(node, path):
    return node.find(path) is not None and value(node, path) not in ("0", "false", "off")


class Numbers:
    """What Word shows in front of the paragraphs of one document."""

    def __init__(self, rules, styles):
        self.lists = {one.get("abstractNumId"): one for one in rules.iter("abstractNum")}
        self.uses = {one.get("numId"): one for one in rules.iter("num")}
        self.styles = {one.get("styleId"): one for one in styles.iter("style")}
        self.usual, self.owners, self.levels = None, {}, {}
        for style in styles.iter("style"):
            if style.get("type") == "paragraph":
                if style.get("default") in ("1", "true", "on"):
                    self.usual = style
                use, level = (value(style, f"pPr/numPr/{name}") for name in ("numId", "ilvl"))
                if use in self.uses:
                    self.owners.setdefault((value(self.uses[use], "abstractNumId"), int(level or 0)), style.get("styleId"))

    def place(self, paragraph):
        """The list and the level, each from the paragraph or else from the nearest style that names it.

        Third, if both come from a style: the names of the paragraph's style and of those below it.
        """
        nodes, style = [paragraph], self.styles.get(value(paragraph, "pPr/pStyle"), self.usual)
        while style is not None:
            nodes.append(style)
            if len(nodes) > STYLES:
                raise ValueError("styles without an end")
            style = self.styles.get(value(style, "basedOn"))
        own = level = value(paragraph, "pPr/numPr/ilvl")
        for node in nodes:
            level = level or value(node, "pPr/numPr/ilvl")
            if use := value(node, "pPr/numPr/numId"):
                direct = own or node is paragraph
                return use, int(level or 0), [] if direct else [style.get("styleId") for style in nodes[1:]]
        return None, 0, []

    def rules(self, use):
        """The levels of a list, those that say how it counts, and the numbers at which this use of it starts anew."""
        if use not in self.levels:
            node, levels, counts, starts = self.uses[use], {}, {}, {}
            link = value(self.lists[value(node, "abstractNumId")], "numStyleLink")
            # A list may only name a style that has the levels.
            for one in ([self.uses[value(self.styles[link], "pPr/numPr/numId")]] if link else []) + [node]:
                own = {int(level.get("ilvl")): level for level in self.lists[value(one, "abstractNumId")].findall("lvl")}
                levels, counts = levels | own, counts | own
                for other in one.findall("lvlOverride"):  # Word takes no start and no restart from a level in it
                    levels |= {int(other.get("ilvl")): level for level in other.findall("lvl")}
                    if start := value(other, "startOverride"):
                        starts[int(other.get("ilvl"))] = int(start)
            self.levels[use] = levels, counts, starts
        return self.levels[use]

    def of(self, paragraphs):
        """Each paragraph with its number: "" where Word shows none in a list, None where there is no list or no certainty."""
        counted, begun = defaultdict(dict), set()
        for paragraph in paragraphs:
            if paragraph.find("pPr/sectPr") is not None and paragraph.find(".//t") is None:
                yield paragraph, ""  # only the end of a section
                continue
            use, level, styles = self.place(paragraph)
            if use not in self.uses:
                yield paragraph, None
                continue
            levels, counts, starts = self.rules(use)
            if level > 8 or any(step not in counts for step in range(level + 1)):
                yield paragraph, None
                continue
            name, owner = value(self.uses[use], "abstractNumId"), value(levels[level], "pStyle")
            # A level numbers one style and those based on it: the one it names, or else the first that names the level.
            if styles and (owner if owner in self.styles else self.owners.get((name, level))) not in styles:
                yield paragraph, ""
                continue
            numbers = counted[name]
            for step in range(level + 1):
                if step not in numbers or step == level and step in starts and (use, step) not in begun:
                    numbers[step] = starts.get(step, int(value(counts[step], "start") or 0))
                    begun.add((use, step))
                elif step == level:
                    numbers[step] += 1
            for step in [step for step in numbers if step > level]:
                again = value(counts[step], "lvlRestart")
                if again is None or level < int(again):
                    del numbers[step]
            number = self.text(levels, level, numbers)
            # An empty paragraph would hand its sign in pandoc's list to the text below it.
            yield paragraph, "" if number is None and paragraph.find(".//r") is None else number

    def text(self, levels, level, numbers):
        pattern, legal = value(levels[level], "lvlText") or "", is_on(levels[level], "isLgl")

        def one(sign):
            step = int(sign[1]) - 1
            form = value(levels[step], "numFmt")
            if legal and step < level:
                if form in ("none", "decimalZero"):  # programs that know Word disagree here
                    raise LookupError(form)
                form = "decimal"
            least, largest, text = FORMATS[form]
            if step > level:
                raise LookupError(step)
            if not least <= numbers[step] <= largest:
                raise OverflowError(step)
            return text(numbers[step])

        try:
            if value(levels[level], "numFmt") in FORMATS and len(pattern) <= 100:
                return re.sub("%([1-9])", one, pattern)
        except LookupError:
            pass
        except OverflowError:
            return ""  # pandoc would begin a list of its own after the known numbers, with a wrong 1
        return None


def with_numbers(text, rules, styles):
    """The Word text with every number as text of its paragraph, which is in no list for pandoc then."""
    root, numbers, added = tree(text), Numbers(tree(rules), tree(styles)), []
    tag = re.compile(rb"""<(?:[^>"']|"[^"]*"|'[^']*')*>""")

    def add(node, piece):
        start = tag.match(text, node.get("at"))
        if not start[0].endswith(b"/>"):
            added.append((start.end(), piece))

    # Every text box counts for itself.
    for story in [*reversed([*root.iter("txbxContent")]), root]:
        joined, whole = [], {}
        for versions in story.iter("AlternateContent"):  # Word shows one of them, as a rule the first
            for other in versions[1:]:
                other.clear()
        for paragraph in story.iter("p"):
            own = paragraph.find("pPr")
            joined.append(paragraph)
            # A paragraph whose end is deleted goes on in the next one.
            if own is None or own.find("rPr/del") is None and own.find("rPr/moveFrom") is None:
                whole[paragraph] = joined
                joined = []
        for paragraph, number in numbers.of(whole):
            if number is None:
                continue
            if number:
                sign = escape(number).encode("ascii", "xmlcharrefreplace")
                has_text = (one for one in whole[paragraph] if any(part.tag != "moveFrom" and part.find(".//t") is not None for part in one))
                add(next(has_text, paragraph), b'<w:r><w:t xml:space="preserve">%b </w:t></w:r>' % sign)
            for one in whole[paragraph]:
                if one.find("pPr") is not None:
                    add(one.find("pPr"), b'<w:numPr><w:numId w:val="0"/></w:numPr>')
        story.clear()
    pieces, last = [], 0
    for place, piece in sorted(added):
        pieces += text[last:place], piece
        last = place
    return b"".join([*pieces, text[last:]])


def numbered(book, name):
    """The part `name` of a Word file with its numbers, or as it is if the rules for them are not clear."""

    def small(name):
        if book.getinfo(name).file_size > PART:
            raise ValueError("too large")
        return book.read(name)

    folder = posixpath.dirname(name)
    try:
        links = tree(small(posixpath.join(folder, "_rels", f"{posixpath.basename(name)}.rels")))
        parts = {link.get("Type").rpartition("/")[2]: posixpath.join("/", folder, link.get("Target")) for link in links}
        rules, styles = (small(posixpath.normpath(parts[kind]).lstrip("/")) for kind in ("numbering", "styles"))
        return with_numbers(small(name), rules, styles)
    except Exception:  # whatever is broken here, pandoc decides whether the document is readable
        return book.read(name)


def with_a_first_line(file, ours):
    """The Word file with the line `ours` above its text, and with the numbers Word shows.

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
        text, found = re.subn(rb"<(\w+:)?body\b[^>]*>", line, numbered(book, name), count=1)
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
