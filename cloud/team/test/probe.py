"""Temporary: what the programs print for a few small files."""
import json
import subprocess
import sys
import zipfile
from io import BytesIO
from pathlib import Path

import xlsxwriter
from docx import Document
from docx.oxml import parse_xml
from PIL import Image
from pptx import Presentation
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

pandoc, out = sys.argv[1], Path(sys.argv[2])
out.mkdir()


def show(title, *argv):
    print(f"--- {title}\n{subprocess.run(argv, capture_output=True, text=True).stdout.strip()}", flush=True)


def picture(size):
    data = BytesIO()
    Image.effect_noise(size, 60).convert("RGB").save(data, "PNG")
    return ImageReader(BytesIO(data.getvalue()))


paper = canvas.Canvas(str(out / "strip.pdf"), pagesize=(595, 842))
for size, box in (((1, 200), (500, 700)), ((200, 1), (500, 700)), ((1240, 1754), (595, 842)), ((1, 1), (500, 0.5)), ((2, 2), (3, 3))):
    paper.drawImage(picture(size), 0, 0, *box)
    paper.drawString(50, 780, "Discount 7 %")
    paper.showPage()
paper.save()
show("pdfimages", "pdfimages", "-list", str(out / "strip.pdf"))

doc = Document()
for before, raised, how, after in (("89", "90", "superscript", " EUR"), ("100", "1", "superscript", ""), ("12 m", "2", "superscript", ""), ("H", "2", "subscript", "O"), ("5", "a, b", "superscript", ""), ("1", " ", "superscript", "2")):
    line = doc.add_paragraph(before)
    setattr(line.add_run(raised).font, how, True)
    line.add_run(after)
W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
box = "<w:txbxContent><w:p><w:r><w:t>In the text box 55.5</w:t></w:r></w:p></w:txbxContent>"
doc.add_paragraph("Beside the box")._p.append(parse_xml(f'''<w:r {W} xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"
 xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"
 xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape" xmlns:v="urn:schemas-microsoft-com:vml"><mc:AlternateContent>
<mc:Choice Requires="wps"><w:drawing><wp:inline><wp:extent cx="2000000" cy="500000"/><wp:docPr id="9" name="Text Box 9"/><a:graphic>
<a:graphicData uri="http://schemas.microsoft.com/office/word/2010/wordprocessingShape"><wps:wsp><wps:cNvSpPr txBox="1"/><wps:spPr/><wps:txbx>{box}</wps:txbx>
<wps:bodyPr/></wps:wsp></a:graphicData></a:graphic></wp:inline></w:drawing></mc:Choice>
<mc:Fallback><w:pict><v:shape style="width:200pt;height:40pt"><v:textbox>{box}</v:textbox></v:shape></w:pict></mc:Fallback></mc:AlternateContent></w:r>'''))
doc.save(out / "raised.docx")
subprocess.run([pandoc, "-f", "markdown", "-o", str(out / "note.docx")], input="Pay 100[^1] now.\n\n[^1]: Within 14 days.\n", text=True, check=True)
for name in ("raised.docx", "note.docx"):
    for to in ("json", "plain"):
        show(f"{name} {to}", pandoc, "--sandbox", "-f", "docx", "-t", to, str(out / name))

deck = Presentation()
slide = deck.slides.add_slide(deck.slide_layouts[1])
slide.shapes.title.text, line = "Price", slide.placeholders[1].text_frame.paragraphs[0]
line.add_run().text = "89"
raised = line.add_run()
raised.text = "90"
raised.font._element.set("baseline", "30000")
slide.notes_slide.notes_text_frame.text = "In the notes 66.6"
deck.save(str(out / "notes.pptx"))
for to in ("json", "plain"):
    show(f"notes.pptx {to}", pandoc, "--sandbox", "-f", "pptx", "-t", to, str(out / "notes.pptx"))

book = xlsxwriter.Workbook(str(out / "saved.xlsx"))
page = book.add_worksheet("Totals")
page.write_formula("A1", "=2*3", None, 6)
page.write_formula("A2", '=IF(A1>1,"","x")', None, "")
book.close()
print("---", zipfile.ZipFile(out / "saved.xlsx").read("xl/worksheets/sheet1.xml").decode().split("<sheetData>")[1])
