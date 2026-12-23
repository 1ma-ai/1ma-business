"""Trial only: small invented documents."""
import sys, zipfile
from docx import Document
from docx.shared import Cm
from openpyxl import Workbook
from pptx import Presentation
from pptx.util import Inches
from PIL import Image
from reportlab.pdfgen import canvas
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
import datetime
out = sys.argv[1]
Image.effect_noise((1240, 1754), 60).convert("RGB").save(f"{out}/scan.jpg")
Image.effect_noise((200, 80), 60).convert("RGB").save(f"{out}/logo.jpg")
d = Document()
d.sections[0].header.paragraphs[0].text = "КОЛОНТИТУЛ Договор № 12_А"
d.add_heading("Договор поставки № 12_А", 1)
d.add_picture(f"{out}/logo.jpg", width=Cm(3))
d.add_heading("Срок оплаты", 2)
d.add_paragraph("Покупатель платит в течение 14 дней. Цена 1 234,50 € * скидка 5%.")
for t in ("Первый пункт", "Второй пункт"): d.add_paragraph(t, style="List Number")
t = d.add_table(rows=1, cols=3); t.style = "Table Grid"
for c, x in zip(t.rows[0].cells, ("Товар", "Ед.", "Цена")): c.text = x
for r in (("Молоко 3,2% пастеризованное в бутылке", "л", "89,90"), ("Сыр", "кг", "740")):
    for c, x in zip(t.add_row().cells, r): c.text = x
m = t.add_row().cells; m[0].merge(m[1]).text = "Итого"; m[2].text = "829,90"
d.save(f"{out}/contract.docx")
b = Workbook(); s = b.active; s.title = "Прайс 2026"
s.append(["Артикул", "Товар", "Цена", "Дата", "Доля", "С НДС", "Ошибка"])
s.append(["A-1", "Молоко", 89.9, datetime.date(2026, 12, 1), 0.2, "=C2*1.2", "#DIV/0!"])
s["E2"].number_format = "0%"; s["A4"] = "две\nстроки"; s["C5"] = 7
h = b.create_sheet("Скрытый"); h["B3"] = "тайная цена"; h.sheet_state = "hidden"
b.save(f"{out}/price.xlsx")
p = Presentation()
a = p.slides.add_slide(p.slide_layouts[0]); a.shapes.title.text = "Предложение"; a.placeholders[1].text = "Срок 14 дней"
a = p.slides.add_slide(p.slide_layouts[5]); a.shapes.title.text = "Цены"
x = a.shapes.add_textbox(Inches(1), Inches(1), Inches(4), Inches(1)); x.text_frame.text = "Надпись: 555 €"
t = a.shapes.add_table(2, 2, Inches(1), Inches(3), Inches(6), Inches(1)).table
for i, row in enumerate((("Товар", "Цена"), ("Молоко", "89,90"))):
    for j, v in enumerate(row): t.cell(i, j).text = v
a.notes_slide.notes_text_frame.text = "Заметка докладчика 777"
a = p.slides.add_slide(p.slide_layouts[6]); a.shapes.add_picture(f"{out}/scan.jpg", 0, 0, height=Inches(7))
p.save(f"{out}/offer.pptx")
pdfmetrics.registerFont(TTFont("D", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"))
def pdf(name, pages, **more):
    c = canvas.Canvas(f"{out}/{name}", pagesize=(595, 842), **more)
    for page in pages:
        c.setFont("D", 11)
        if "scan" in page: c.drawImage(f"{out}/scan.jpg", 0, 0, 595, 842)
        if "text" in page:
            for y in range(20): c.drawString(50, 780 - 20 * y, f"Строка {y}: цена 89,90 € срок 14 дней")
        if "stamp" in page: c.drawString(50, 30, "Подписано электронной подписью, лист 3 из 7")
        c.showPage()
    c.save()
pdf("annex.pdf", ["text", "scan", "scan stamp", "scan text", "", "text"])
pdf("scan.pdf", ["scan", "scan"]); pdf("locked.pdf", ["text"], encrypt="secret")

def bomb(name, source, member, start, piece, end, gigabytes):
    with zipfile.ZipFile(f"{out}/{name}", "w", zipfile.ZIP_DEFLATED, compresslevel=1) as z, zipfile.ZipFile(f"{out}/{source}") as real:
        for other in real.namelist():
            if other != member: z.writestr(other, real.read(other))
        with z.open(member, "w") as f:
            f.write(real.read(member).split(start)[0] + start)
            for _ in range(int(gigabytes * 1e9 / len(piece))): f.write(piece)
            f.write(end)
bomb("bomb.docx", "contract.docx", "word/document.xml", b"<w:body>", b"<w:p><w:r><w:t>aaaaaaaaaaaaaaaa</w:t></w:r></w:p>" * 20000, b"</w:body></w:document>", 2)
bomb("bomb.xlsx", "price.xlsx", "xl/worksheets/sheet1.xml", b"<sheetData>", b"<row><c t=\"inlineStr\"><is><t>aaaaaaaaaaaaaaaaaaaaaaa</t></is></c></row>" * 20000, b"</sheetData></worksheet>", 2)
d = Document()
for i in range(3000): d.add_paragraph("договор поставка товар цена срок оплата " * 14)
d.save(f"{out}/long.docx")
b = Workbook(write_only=True); s = b.create_sheet("Прайс")
for i in range(50000): s.append([f"A-{i}", "молоко сыр масло кофе", "шт", i / 7, i, "поставщик", "=D1*2"])
b.save(f"{out}/large.xlsx")
pdf("long.pdf", ["text"] * 1500)
open(f"{out}/broken.docx", "wb").write(open(f"{out}/contract.docx", "rb").read()[:20000])
