"""Made-up documents for the parts of a document, for text that has to come back whole, and for broken files.

`parts.py <folder>` writes them and `parts.json`. Every part holds one word of its own, so that a program can
count how often a reader gives it: `words` maps the word to what it stands for. `whole` counts lines that must
all come back, in their order. A file with `no` must not end as a text.
"""
import json
import re
import sys
import zipfile
from io import BytesIO
from pathlib import Path

from docx import Document
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.opc.packuri import PackURI
from docx.opc.part import Part
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls
from pptx import Presentation
from pptx.oxml import parse_xml as slide_xml
from pptx.util import Inches

W = nsdecls("w")
TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml"
BODY = "The supplier delivers the goods in lots, as the buyer orders."
FILES = {}
ROOT = Path(sys.argv[1])


def path(name, **about):
    FILES[name] = about
    target = ROOT / name
    target.parent.mkdir(parents=True, exist_ok=True)
    return str(target)


def word(name, words, make, **about):
    doc = Document()
    doc.add_paragraph("Beginning. " + BODY)
    make(doc)
    doc.add_paragraph("Ending. " + BODY)
    doc.save(path(name, words=words, **about))


def put(line, xml):
    line._p.append(parse_xml(xml.replace(">", f" {W}>", 1)))


# Word, part by part


def heads(doc):
    first = doc.sections[0]
    first.different_first_page_header_footer = True
    first.first_page_header.paragraphs[0].text, first.first_page_footer.paragraphs[0].text = "HEADFIRST", "FOOTFIRST"
    first.header.paragraphs[0].text, first.footer.paragraphs[0].text = "HEADPAGE contract No 77", "FOOTPAGE signature"
    doc.add_section()  # the same header goes on in it
    third = doc.add_section()
    third.header.is_linked_to_previous = False
    third.header.paragraphs[0].text = "HEADTHIRD"


def notes(doc):
    for kind, tag, relation, word in (("footnotes", "footnote", RT.FOOTNOTES, "FOOTNOTE"), ("endnotes", "endnote", RT.ENDNOTES, "ENDNOTE")):
        data = (
            f'<w:{kind} {W}><w:{tag} w:type="separator" w:id="-1"><w:p><w:r><w:separator/></w:r></w:p></w:{tag}>'
            f'<w:{tag} w:type="continuationSeparator" w:id="0"><w:p><w:r><w:continuationSeparator/></w:r></w:p></w:{tag}>'
            f'<w:{tag} w:id="1"><w:p><w:r><w:{tag}Ref/></w:r><w:r><w:t xml:space="preserve"> {word} within 14 days</w:t></w:r></w:p></w:{tag}></w:{kind}>'
        )
        part = Part(PackURI(f"/word/{kind}.xml"), f"{TYPE}.{kind}+xml", data.encode(), doc.part.package)
        doc.part.relate_to(part, relation)
        line = doc.add_paragraph(f"Line with {tag}")
        put(line, f'<w:r><w:{tag}Reference w:id="1"/></w:r>')
        line.add_run(" goes on.")


def comments(doc):
    line = doc.add_paragraph("Price is agreed.")
    doc.add_comment(line.runs, text="COMMENTBODY ask for less", author="COMMENTAUTHOR", initials="A")


def changes(doc):
    about = 'w:id="{}" w:author="CHANGEAUTHOR" w:date="2026-01-01T00:00:00Z"'
    line = doc.add_paragraph("Price ")
    put(line, f'<w:del {about.format(1)}><w:r><w:delText xml:space="preserve">DELETED500 </w:delText></w:r></w:del>')
    put(line, f'<w:ins {about.format(2)}><w:r><w:t>INSERTED600</w:t></w:r></w:ins>')
    moved = doc.add_paragraph("From here: ")
    put(moved, f'<w:moveFrom {about.format(3)}><w:r><w:t>MOVED700</w:t></w:r></w:moveFrom>')
    here = doc.add_paragraph("To here: ")
    put(here, f'<w:moveTo {about.format(4)}><w:r><w:t>MOVED700</w:t></w:r></w:moveTo>')


def boxes(doc):
    """As Word saves them: the new form, and an old one for old programs."""
    inside = '<w:txbxContent><w:p><w:r><w:t>{}</w:t></w:r></w:p></w:txbxContent>'
    new = (
        f'<w:r {W} xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" xmlns:v="urn:schemas-microsoft-com:vml" '
        'xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
        'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"><mc:AlternateContent><mc:Choice Requires="wps"><w:drawing>'
        '<wp:inline><wp:extent cx="2000000" cy="500000"/><wp:docPr id="9" name="Box"/><a:graphic><a:graphicData uri="http://schemas.microsoft.com/office/word/2010/wordprocessingShape">'
        '<wps:wsp><wps:cNvSpPr/><wps:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="2000000" cy="500000"/></a:xfrm><a:prstGeom prst="{}"><a:avLst/></a:prstGeom></wps:spPr>'
        '<wps:txbx>{}</wps:txbx><wps:bodyPr/></wps:wsp></a:graphicData></a:graphic></wp:inline></w:drawing></mc:Choice>'
        '<mc:Fallback><w:pict><v:shape style="width:100pt;height:30pt"><v:textbox>{}</v:textbox></v:shape></w:pict></mc:Fallback></mc:AlternateContent></w:r>'
    )
    doc.add_paragraph("Box: ")._p.append(parse_xml(new.format("rect", inside.format("TEXTBOX999"), inside.format("TEXTBOX999"))))
    doc.add_paragraph("Shape: ")._p.append(parse_xml(new.format("ellipse", inside.format("SHAPE888"), inside.format("SHAPE888"))))
    old = f'<w:r {W} xmlns:v="urn:schemas-microsoft-com:vml"><w:pict><v:shape style="width:100pt;height:30pt"><v:textbox>{inside.format("OLDBOX777")}</v:textbox></v:shape></w:pict></w:r>'
    doc.add_paragraph("Old box: ")._p.append(parse_xml(old))


def hidden(doc):
    doc.add_paragraph("Seen ").add_run("HIDDENTEXT").font.hidden = True


def field(line, code, result):
    for xml in ('<w:r><w:fldChar w:fldCharType="begin"/></w:r>', f'<w:r><w:instrText xml:space="preserve"> {code} </w:instrText></w:r>',
                '<w:r><w:fldChar w:fldCharType="separate"/></w:r>', f'<w:r><w:t>{result}</w:t></w:r>', '<w:r><w:fldChar w:fldCharType="end"/></w:r>'):
        put(line, xml)


def fields(doc):
    field(doc.add_paragraph("Signed on "), 'DATE \\@ "d MMMM yyyy"', "FIELDDATE 1 December 2026")
    field(doc.add_paragraph("Page "), "PAGE", "FIELDPAGE3")
    field(doc.add_paragraph("As clause "), "REF _Ref1 \\r \\h", "FIELDREF2.2")
    put(doc.add_paragraph("Simple "), '<w:fldSimple w:instr=" NUMPAGES "><w:r><w:t>FIELDSIMPLE12</w:t></w:r></w:fldSimple>')
    put(doc.add_paragraph("Form "), '<w:sdt><w:sdtContent><w:r><w:t>FORMFIELD Anna</w:t></w:r></w:sdtContent></w:sdt>')


def links(doc):
    relation = doc.part.relate_to("https://example.com/LINKADDRESS", RT.HYPERLINK, is_external=True)
    line = doc.add_paragraph("See ")
    line._p.append(parse_xml(f'<w:hyperlink {nsdecls("w", "r")} r:id="{relation}"><w:r><w:t>LINKTEXT</w:t></w:r></w:hyperlink>'))
    field(doc.add_paragraph("And "), 'HYPERLINK "https://example.com/FIELDADDRESS"', "FIELDLINK")


def cells(doc):
    rows = doc.add_table(rows=3, cols=3)
    rows.style = "Table Grid"
    rows.cell(0, 0).merge(rows.cell(1, 0)).text = "CELLDOWN"
    rows.cell(2, 0).merge(rows.cell(2, 1)).text = "CELLACROSS"
    for (down, across), text in {(0, 1): "1 l", (0, 2): "1.10", (1, 1): "5 l", (1, 2): "5.20", (2, 2): "6.30"}.items():
        rows.cell(down, across).text = text
    outer = doc.add_table(rows=1, cols=2)
    outer.style = "Table Grid"
    outer.cell(0, 0).text = "CELLOUTER"
    inner = outer.cell(0, 1).add_table(rows=2, cols=2)
    for number, cell in enumerate(cell for row in inner.rows for cell in row.cells):
        cell.text = f"CELLINNER{number}"
    two = doc.add_table(rows=1, cols=2)
    two.cell(0, 0).text = "CELLLINES"
    two.cell(0, 1).text = "CELLONE"
    two.cell(0, 1).add_paragraph("CELLTWO 41.37")
    two.cell(0, 1).add_paragraph("CELL|PIPE")


WORD = (
    ("headers and footers", heads, {"HEADFIRST": "header of the first page", "FOOTFIRST": "footer of the first page", "HEADPAGE": "header", "FOOTPAGE": "footer", "HEADTHIRD": "header of a later section"}),
    ("notes", notes, {"FOOTNOTE": "footnote", "ENDNOTE": "endnote"}),
    ("comments", comments, {"COMMENTBODY": "comment", "COMMENTAUTHOR": "its author"}),
    ("tracked changes", changes, {"DELETED500": "deleted text", "INSERTED600": "inserted text", "MOVED700": "moved text (stands twice in the file, once for a person)", "CHANGEAUTHOR": "who changed it"}),
    ("boxes", boxes, {"TEXTBOX999": "text box", "SHAPE888": "text in a shape", "OLDBOX777": "text box of old Word"}),
    ("hidden text", hidden, {"HIDDENTEXT": "hidden text"}),
    ("fields", fields, {"FIELDDATE": "date", "FIELDPAGE3": "page number", "FIELDREF2.2": "cross-reference", "FIELDSIMPLE12": "short form of a field", "FORMFIELD": "form field"}),
    ("links", links, {"LINKTEXT": "text of a link", "LINKADDRESS": "its address", "FIELDLINK": "text of a link that is a field", "FIELDADDRESS": "its address"}),
    ("cells", cells, {"CELLDOWN": "cell merged down", "CELLACROSS": "cell merged across", "CELLOUTER": "cell beside an inner table", "CELLINNER0": "inner table", "CELLINNER3": "its last cell", "CELLONE": "first line of a cell", "CELLTWO": "second line of a cell"}),
)


# PowerPoint


def show():
    """Five slides; the file calls them otherwise than they stand, the third is hidden."""
    deck = Presentation()
    master = deck.slide_master.shapes
    for place, text in ((master, "MASTERTEXT"), (deck.slide_layouts[5].shapes, "LAYOUTTEXT")):
        tree = place._spTree
        tree.append(slide_xml(
            '<p:sp xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"><p:nvSpPr><p:cNvPr id="99" name="Own"/>'
            '<p:cNvSpPr txBox="1"/><p:nvPr userDrawn="1"/></p:nvSpPr><p:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="3000000" cy="400000"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr>'
            f'<p:txBody><a:bodyPr/><a:p><a:r><a:rPr lang="en-US"/><a:t>{text}</a:t></a:r></a:p></p:txBody></p:sp>'))
    slides = [deck.slides.add_slide(deck.slide_layouts[5]) for _ in range(5)]
    for number, slide in enumerate(slides, 1):
        slide.shapes.title.text = f"SLIDETITLE{number}"
    slides[0].notes_slide.notes_text_frame.text = "SPEAKERNOTE say 89.90"
    slides[1].shapes.add_group_shape().shapes.add_textbox(0, 0, Inches(2), Inches(1)).text_frame.text = "GROUPED555"
    slides[2]._element.set("show", "0")
    box = slides[2].shapes.add_textbox(0, Inches(3), Inches(2), Inches(1)).text_frame
    box.text = "HIDDENSLIDE"
    rows = slides[3].shapes.add_table(3, 3, Inches(1), Inches(2), Inches(6), Inches(2)).table
    rows.cell(0, 0).merge(rows.cell(1, 0))
    rows.cell(2, 0).merge(rows.cell(2, 1))
    for (down, across), text in {(0, 0): "SLIDEDOWN", (0, 1): "1 l", (0, 2): "1.10", (1, 1): "5 l", (1, 2): "5.20", (2, 0): "SLIDEACROSS", (2, 2): "6.30"}.items():
        rows.cell(down, across).text = text
    link = slides[4].shapes.add_textbox(0, Inches(3), Inches(2), Inches(1)).text_frame.paragraphs[0].add_run()
    link.text, link.hyperlink.address = "SLIDELINK", "https://example.com/SLIDEADDRESS"
    price = slides[4].shapes.add_textbox(0, Inches(4), Inches(2), Inches(1)).text_frame.paragraphs[0]
    for text, how in (("RAISED 89", None), ("90", "30000"), (" EUR", None)):
        run = price.add_run()
        run.text = text
        if how:
            run._r.get_or_add_rPr().set("baseline", how)
    # The last slide comes second.
    order = deck.slides._sldIdLst
    order.insert(1, order[-1])
    return deck


SLIDES = {
    "SPEAKERNOTE": "speaker note", "HIDDENSLIDE": "text of a hidden slide", "MASTERTEXT": "text of the slide master", "LAYOUTTEXT": "text of the slide layout",
    "GROUPED555": "text in a group", "SLIDEDOWN": "cell merged down", "SLIDEACROSS": "cell merged across", "SLIDELINK": "text of a link", "SLIDEADDRESS": "its address",
}
# Where each title stands, as a person counts the slides.
PLACES = {"SLIDETITLE1": 1, "SLIDETITLE5": 2, "SLIDETITLE2": 3, "SLIDETITLE3": 4, "SLIDETITLE4": 5}


def macro(source, name, main, about):
    """The same document as the kind that may hold programs."""
    with zipfile.ZipFile(ROOT / source) as old, zipfile.ZipFile(path(name, **about), "w", zipfile.ZIP_DEFLATED) as new:
        for member in old.namelist():
            data = old.read(member)
            if member == "[Content_Types].xml":
                data, found = re.subn(re.escape(main[0]).encode(), main[1].encode(), data)
                assert found == 1
            new.writestr(member, data)


# What has to come back whole


def paper(name, body, **about):
    """A Word file with this body, made fast."""
    made = BytesIO()
    Document().save(made)
    with zipfile.ZipFile(made) as old, zipfile.ZipFile(path(name, **about), "w", zipfile.ZIP_DEFLATED) as new:
        for member in old.namelist():
            data = old.read(member)
            if member == "word/document.xml":
                data = re.sub(rb"<w:body>.*?(?=<w:sectPr)", lambda _: b"<w:body>" + body.encode(), data, flags=re.S)
            new.writestr(member, data)


def p(text):
    return f'<w:p><w:r><w:t xml:space="preserve">{text}</w:t></w:r></w:p>'


def rows(down, across, text):
    line = "<w:tr>{}</w:tr>"
    return "<w:tbl><w:tblPr/>" + "".join(line.format("".join(f"<w:tc><w:tcPr/>{p(text(row, cell))}</w:tc>" for cell in range(across))) for row in range(down)) + "</w:tbl>"


def whole():
    paper("whole/12000 paragraphs.docx", "".join(p(f"Paragraph {n}. {BODY}") for n in range(12000)), whole={"pattern": r"Paragraph (\d+)\.", "many": 12000})
    # A contract says the same on purpose.
    same = "The buyer pays within 14 days of acceptance."
    paper("whole/repeated lines.docx", "".join(p(f"Lot {n}.") + p(same) + p(BODY) for n in range(200)), whole={"pattern": r"Lot (\d+)\.", "many": 200}, repeated={same: 200, BODY: 200})
    cell = lambda row, column: f"Item {row}" if not column else f"{row}.{column}"
    paper("whole/3000 rows.docx", p("Prices") + rows(3000, 6, cell), whole={"pattern": r"\| *Item (\d+) *\|", "many": 3000})
    paper("whole/20000 rows.docx", p("Prices") + rows(20000, 6, cell), whole={"pattern": r"\| *Item (\d+) *\|", "many": 20000}, large=True)
    # Two thirds of the largest answer the service takes.
    paper("whole/13 MB of text.docx", "".join(p(f"Paragraph {n}. " + BODY * 21) for n in range(10000)), whole={"pattern": r"Paragraph (\d+)\.", "many": 10000}, large=True)
    deck = Presentation()
    for number in range(300):
        slide = deck.slides.add_slide(deck.slide_layouts[1])
        slide.shapes.title.text, slide.placeholders[1].text = f"Offer {number}", same
    deck.save(path("whole/300 slides.pptx", whole={"pattern": r"Offer (\d+)", "many": 300}, repeated={same: 300}))


# Broken and hostile


def broken():
    paper("broken/one paragraph of 12 MB.docx", p("Beginning " + "word " * 2_400_000 + "ENDOFALL"), words={"ENDOFALL": "the end of the paragraph"}, large=True)
    paper("broken/one paragraph of 30 MB.docx", p("Beginning " + "word " * 6_000_000 + "ENDOFALL"), no=True)
    deep = "".join(f"<w:tbl><w:tblPr/><w:tr><w:tc>{p(f'Depth {n}')}" for n in range(3000)) + "</w:tc></w:tr></w:tbl><w:p/>".join([""] * 3001)
    paper("broken/tables 3000 deep.docx", deep, unclear=True)
    good = (ROOT / "whole/repeated lines.docx").read_bytes()
    deck = (ROOT / "parts/slides.pptx").read_bytes()
    for name, data in {
        "a presentation.docx": deck, "a contract.pptx": good, "a page.docx": b"<html><body><p>Price 89.90</p></body></html>", "a text.docx": b"Price 89.90\n", "nothing.docx": b"", "nothing.pptx": b"",
        "a page.doc": b"<html><body><p>Price 89.90</p></body></html>", "rich text.doc": rb"{\rtf1\ansi Price 89.90\par}", "a presentation.doc": deck, "half.docx": good[: len(good) // 2], "half.pptx": deck[: len(deck) // 2],
    }.items():
        Path(path(f"broken/{name}", no=True)).write_bytes(data)
    damaged = bytearray(good)
    with zipfile.ZipFile(BytesIO(good)) as book:
        place = book.getinfo("word/document.xml")
        middle = place.header_offset + 60 + place.compress_size // 2
    damaged[middle : middle + 40] = bytes(40)
    Path(path("broken/damaged in the middle.docx", no=True)).write_bytes(damaged)
    with zipfile.ZipFile(BytesIO(good)) as old:
        parts = {name: old.read(name) for name in old.namelist()}
    text = parts["word/document.xml"]
    laughs = b'<!DOCTYPE x [<!ENTITY a "aaaaaaaaaa">' + b"".join(b'<!ENTITY %c "%s">' % (99 + n - 1, (b"&%c;" % (97 + n - 1 + (n > 1))) * 10) for n in range(1, 10)) + b"]>"
    start = text.index(b"<w:document")
    for name, data in {
        "text cut short.docx": text[: len(text) // 2],
        "own entities.docx": text[:start] + laughs + text[start:].replace(b"Lot 7.", b"Lot &k;"),
        "outside entity.docx": text[:start] + b'<!DOCTYPE x [<!ENTITY a SYSTEM "file:///etc/passwd">]>' + text[start:].replace(b"Lot 7.", b"Lot &a;"),
    }.items():
        with zipfile.ZipFile(path(f"broken/{name}", unclear="ent" in name, **({} if "ent" in name else {"no": True})), "w") as new:
            for member, old_data in parts.items():
                new.writestr(member, data if member == "word/document.xml" else old_data)


def main():
    for name, make, words in WORD:
        word(f"parts/{name}.docx", words, make)
    show().save(path("parts/slides.pptx", words=SLIDES, places=PLACES, near="RAISED 89"))
    kinds = "application/vnd.openxmlformats-officedocument.{0}.main+xml", "application/vnd.ms-{0}.macroEnabled.main+xml"
    macro("parts/cells.docx", "parts/cells.docm", (kinds[0].format("wordprocessingml.document"), kinds[1].format("word.document")), FILES["parts/cells.docx"])
    macro("parts/slides.pptx", "parts/slides.pptm", (kinds[0].format("presentationml.presentation"), kinds[1].format("powerpoint.presentation")), FILES["parts/slides.pptx"])
    whole()
    broken()
    (ROOT / "parts.json").write_text(json.dumps(FILES, ensure_ascii=False, indent=1))
    print(len(FILES), "files")


if __name__ == "__main__":
    main()
