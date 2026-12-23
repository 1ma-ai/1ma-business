"""An invented company of a hundred files, and what an answer from each of them has to find.

`company.py <folder>` writes the files and `expected.json`. Nobody and nothing in it is real.
"""
import json
import re
import shutil
import sys
import zipfile
from datetime import date
from io import BytesIO
from pathlib import Path

import msoffcrypto
import xlsxwriter
import xlwt
from docx import Document
from docx.enum.style import WD_STYLE_TYPE
from openpyxl import Workbook
from openpyxl.drawing.image import Image as SheetPicture
from PIL import Image
from pptx import Presentation
from pptx.util import Inches
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

HERE = Path(__file__).resolve().parent
A4, RECEIPT, LOGO = (595, 842), (216, 288), (144, 144)
# A shade: a picture one dot wide, drawn over most of the page.
SHADE = (500, 700, 1)
# A shell would run these if the name stood in double quotes or in none.
TRAP = "It's $(touch trap) `touch trap`"
WORDS = {
    "ru": {
        "folders": {"docx": "Договоры", "xlsx": "Прайсы", "pptx": "Предложения", "pdf": "Счета"},
        "suppliers": ["Ферма Заречье", "Сырный двор", "Молочный берег", "Луговая долина", "Белый кувшин"],
        "goods": ["Молоко 3,2 %", "Сыр полутвёрдый", "Масло 82,5 %", "Творог 9 %", "Кефир 1 %"],
        "title": "Договор поставки", "pay": "Срок оплаты", "price": "Цена", "good": "Товар", "unit": "Ед.",
        "sheet": "Прайс", "about": "Поставщик передаёт товар партиями по заявкам покупателя.",
        "term": "Покупатель платит в течение {} дней после приёмки.", "days": "Оплата, дней",
        "amount": lambda price: f"{price:.2f}".replace(".", ",") + " €",
    },
    "en": {
        "folders": {"docx": "Contracts", "xlsx": "Price lists", "pptx": "Offers", "pdf": "Invoices"},
        "suppliers": ["Green Hill Dairy", "Cheese Yard", "Milk Shore", "Meadow Valley", "White Jug"],
        "goods": ["Milk 3.2%", "Semi-hard cheese", "Butter 82.5%", "Curd 9%", "Kefir 1%"],
        "title": "Supply contract", "pay": "Payment term", "price": "Price", "good": "Goods", "unit": "Unit",
        "sheet": "Prices", "about": "The supplier delivers the goods in lots, as the buyer orders.",
        "term": "The buyer pays within {} days of acceptance.", "days": "Payment, days",
        "amount": lambda price: f"EUR {price:.2f}",
    },
}


class Company:
    def __init__(self, root):
        self.root, self.expected, self.count = Path(root), {}, 0
        self.scan, self.shade = BytesIO(), BytesIO()
        Image.linear_gradient("L").resize((1, 200)).convert("RGB").save(self.shade, "PNG")
        Image.effect_noise((1240, 1754), 60).convert("RGB").save(self.scan, "JPEG", quality=30)
        pdfmetrics.registerFont(TTFont("Sans", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"))

    def path(self, name, **expected):
        """`finds` are pairs of a place and a text that must stand there, `head` what follows the first line."""
        assert name not in self.expected
        self.expected[name] = {"finds": [], "head": [], "pages": 0, "readable": True} | expected
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    def deal(self):
        """A price and a term no other file has."""
        self.count += 1
        return round(40 + self.count * 1.37, 2), 5 + self.count

    # One file of each format

    def word(self, words, name, supplier, good, price, term, **more):
        amount = words["amount"](price)
        doc = Document()
        doc.add_heading(f"{words['title']}: {supplier}", 1)
        doc.add_paragraph(words["about"])
        doc.add_heading(words["price"], 2)
        rows = doc.add_table(rows=1, cols=3)
        rows.style = "Table Grid"
        for cell, text in zip(rows.rows[0].cells, (words["good"], words["unit"], words["price"])):
            cell.text = text
        for cell, text in zip(rows.add_row().cells, (good, "1", amount)):
            cell.text = text
        doc.add_heading(words["pay"], 2)
        doc.add_paragraph(words["term"].format(term))
        finds = [(f"## {words['price']}", f"| {good} | 1 | {amount} |"), (f"## {words['pay']}", words["term"].format(term))]
        doc.save(self.path(name, finds=finds, **more))

    def excel(self, words, name, supplier, good, price, term, **more):
        row, sheet = 3 + self.count % 40, words["sheet"]
        cells = {(1, 1): supplier, (2, 1): words["good"], (2, 3): words["price"], (2, 4): words["days"], (row, 1): good, (row, 3): price, (row, 4): term}
        finds = [(f"== Sheet {sheet} ==", f"{sheet}!{row}: A={good} | C={price} | D={term}")]
        if name.endswith(".xls"):
            book = xlwt.Workbook()
            page = book.add_sheet(sheet)
            for (down, across), value in cells.items():
                page.write(down - 1, across - 1, value)
        else:
            book = Workbook()
            page = book.active
            page.title = sheet
            for (down, across), value in cells.items():
                page.cell(down, across, value)
        book.save(self.path(name, finds=finds, **more))

    def slides(self, words, name, supplier, good, price, term, **more):
        amount, show = words["amount"](price), Presentation()
        first = show.slides.add_slide(show.slide_layouts[0])
        first.shapes.title.text, first.placeholders[1].text = supplier, words["about"]
        second = show.slides.add_slide(show.slide_layouts[5])
        second.shapes.title.text = words["price"]
        rows = second.shapes.add_table(2, 2, Inches(1), Inches(2), Inches(6), Inches(1)).table
        for down, line in enumerate(((words["good"], words["price"]), (good, amount))):
            for across, text in enumerate(line):
                rows.cell(down, across).text = text
        third = show.slides.add_slide(show.slide_layouts[1])
        third.shapes.title.text, third.placeholders[1].text = words["pay"], words["term"].format(term)
        finds = [("== Slide 2 ==", words["price"]), ("== Slide 2 ==", f"| {good} | {amount} |"), ("== Slide 3 ==", f"- {words['term'].format(term)}")]
        show.save(str(self.path(name, finds=finds, **more)))

    def pdf(self, name, sheets, password=None, **more):
        """A sheet is a list of lines, and of sizes: a picture that large."""
        paper = canvas.Canvas(str(self.path(name, **more)), pagesize=A4, encrypt=password)
        picture, shade = self.picture(self.scan), self.picture(self.shade)
        for page in sheets:
            paper.setFont("Sans", 11)
            for size in page:
                if isinstance(size, tuple):
                    paper.drawImage(shade if size == SHADE else picture, 0, 0, *size[:2])
            for number, line in enumerate(line for line in page if isinstance(line, str)):
                paper.drawString(50, 780 - 18 * number, line)
            paper.showPage()
        paper.save()

    def picture(self, data):
        from reportlab.lib.utils import ImageReader

        return ImageReader(BytesIO(data.getvalue()))

    def invoice(self, words, name, supplier, good, price, term, extra=(), **more):
        amount = words["amount"](price)
        cover = [supplier, *[words["about"]] * 12]
        second = [words["title"], f"{good}: {amount}", words["term"].format(term), *[words["about"]] * 12]
        finds = [("== Page 2 ==", f"{good}: {amount}"), ("== Page 2 ==", words["term"].format(term))]
        self.pdf(name, [cover, second, *extra], finds=finds, **more)

    # The company

    def ordinary(self):
        plan = [(self.word, "docx", 12), (self.excel, "xlsx", 11), (self.slides, "pptx", 7), (self.invoice, "pdf", 10)]
        for words in WORDS.values():
            for make, kind, many in plan:
                for number in range(many):
                    supplier = words["suppliers"][number % 5]
                    ending = {("docx", 11): "docm", ("xlsx", 10): "xls", ("xlsx", 9): "xlsm", ("pptx", 6): "pptm"}.get((kind, number), kind)
                    name = f"{words['folders'][kind]}/{supplier} {number + 1}.{ending}"
                    make(words, name, supplier, words["goods"][number // 5 % 5], *self.deal())
        # LibreOffice wrote these two from word(): nothing here can write the old format.
        for language, price, term in (("ru", 311.5, 211), ("en", 312.5, 212)):
            words = WORDS[language]
            name = f"{words['folders']['docx']}/{words['suppliers'][0]} 2019.doc"
            row = f"{words['goods'][0]}\t1\t{words['amount'](price)}"
            shutil.copy(HERE / f"old-{language}.doc", self.path(name, finds=[(None, row), (None, words["term"].format(term))]))

    def old_sources(self):
        for language, price, term in (("ru", 311.5, 211), ("en", 312.5, 212)):
            words = WORDS[language]
            self.word(words, f"old-{language}.docx", words["suppliers"][0], words["goods"][0], price, term)

    def hard(self):
        ru, en = WORDS["ru"], WORDS["en"]
        deal = lambda: ("Ферма Заречье", "Молоко 3,2 %", *self.deal())
        no, stamp = {"readable": False}, "Подписано электронной подписью"
        self.invoice(ru, "Сложное/Обложка и скан.pdf", *deal(), extra=[[A4]] * 5, head=["pages 3-7 not readable"], pages=5)
        self.invoice(ru, "Сложное/Скан с подписью.pdf", *deal(), extra=[[A4, stamp], [ru["about"]] * 9, [A4]], head=["pages 3, 5 not readable"], pages=2)
        self.pdf(f"{TRAP}/Скан.pdf", [[A4], [A4]], **no)
        self.pdf("Сложное/Одна страница с подписью.pdf", [[A4, stamp]], **no)
        self.pdf("Сложное/Чек.pdf", [[RECEIPT, "Чек к отчёту"]], **no)
        self.pdf("Сложное/Письмо с логотипом.pdf", [[LOGO, "Скидка 7 %"]], finds=[("== Page 1 ==", "Скидка 7 %")])
        self.pdf("Сложное/Письмо на цветном фоне.pdf", [[SHADE, "Скидка 8 %"]], finds=[("== Page 1 ==", "Скидка 8 %")])
        self.pdf("Сложное/Скан с текстом.pdf", [[A4, "Скидка 9 %", *[ru["about"]] * 9]], finds=[("== Page 1 ==", "Скидка 9 %")])
        self.path("Сложное/Фото счёта.jpg", **no).write_bytes(self.scan.getvalue())
        self.pdf("Сложное/Пароль.pdf", [["закрыто"]], password="invented", **no)
        for make, name in ((self.word, "Пароль.docx"), (self.excel, "Пароль.xlsx")):
            make(ru, f"Сложное/{name}", *deal())
            self.expected[f"Сложное/{name}"] |= {"finds": [], "readable": False}
            path = self.root / "Сложное" / name
            closed = BytesIO()
            msoffcrypto.OfficeFile(BytesIO(path.read_bytes())).encrypt("invented", closed)
            path.write_bytes(closed.getvalue())
        whole = self.root / "Договоры/Ферма Заречье 1.docx"
        self.path("Сложное/Обрезан.docx", **no).write_bytes(whole.read_bytes()[:9000])
        self.word(ru, "Сложное/Новый под старым именем.docx", *deal())
        renamed = "Сложное/Новый под старым именем.doc"
        self.expected[renamed] = self.expected.pop("Сложное/Новый под старым именем.docx")
        (self.root / renamed).with_suffix(".docx").rename(self.root / renamed)
        self.holes("Hard/Formulas without values.xlsx")
        self.saved("Hard/Saved formulas.xlsx")
        self.raised("Сложное/Копейки сверху.docx")
        self.titled("Hard/Title lines.docx")
        self.unclear()
        self.merged(f"{TRAP}/Merged cells.docx")
        self.path("Hard/Not a document.pdf", **no).write_text("not a PDF")
        self.path("Hard/Not a document.doc", **no).write_text("not a Word file")
        show = Presentation()
        for _ in range(2):
            show.slides.add_slide(show.slide_layouts[6]).shapes.add_picture(BytesIO(self.scan.getvalue()), 0, 0)
        show.save(str(self.path("Hard/Only pictures.pptx", **no)))
        with open(self.path("Hard/Drawing.dwg", **no), "wb") as file:
            file.write(b"AC1032" + bytes(100))
        self.path("Hard/Notes.txt", copy=False).write_text(en["about"])

    def holes(self, name):
        book = Workbook()
        page = book.active
        page.title = "Totals"
        for row in (["Goods", "Price", "Total", "Check"], ["Milk", 89.9, "=B2*3", "#DIV/0!"], [None, None, None, "two\nlines"]):
            page.append(row)
        page["A5"], page["B5"] = date(2026, 12, 1), 0.2
        hidden = book.create_sheet("Old")
        hidden["B3"], hidden.sheet_state = "old price 77.7", "hidden"
        page.add_image(SheetPicture(BytesIO(self.scan.getvalue())), "F1")
        book.save(
            self.path(
                name,
                head=["!! no saved value in some cells"],
                finds=[
                    ("== Sheet Totals ==", "Totals!2: A=Milk | B=89.9 | C=[no saved value] | D=[#DIV/0!]"),
                    ("== Sheet Totals ==", "Totals!3: D=two lines"),
                    ("== Sheet Totals ==", "Totals!5: A=2026-12-01 | B=0.2"),
                    ("== Sheet Old (hidden) ==", "Old!3: B=old price 77.7"),
                    ("== Sheet Old (hidden) ==", "[picture]"),
                ],
            )
        )

    def saved(self, name):
        """Formulas with their results, as Excel leaves them: a number, and an empty text. The last has none."""
        made = BytesIO()
        with xlsxwriter.Workbook(made) as book:
            page = book.add_worksheet("Totals")
            page.write_row("A1", ["Milk", 89.9])
            page.write_formula("C1", "=B1*3", None, 269.7)
            page.write_row("A2", ["Butter", 95.5])
            page.write_formula("C2", '=IF(B2>99,"dear","")', None, "nothing")
            page.write("D2", "last")
            page.write_row("A3", ["Curd", 41.5])
            page.write_formula("C3", '=B3&" EUR"', None, "never")
        lines = ("Totals!1: A=Milk | B=89.9 | C=269.7", "Totals!2: A=Butter | B=95.5 | D=last", "Totals!3: A=Curd | B=41.5 | C=[no saved value]")
        finds, head = [("== Sheet Totals ==", line) for line in lines], ["!! no saved value in some cells"]
        with zipfile.ZipFile(made) as book, zipfile.ZipFile(self.path(name, finds=finds, head=head), "w") as whole:
            for member in book.namelist():
                # Excel's own form of an empty result, which xlsxwriter does not write; and a text without any.
                text = book.read(member).replace(b"<v>nothing</v>", b"<v></v>").replace(b"<v>never</v>", b"")
                whole.writestr(member, text)

    def raised(self, name):
        doc, finds = Document(), []
        for before, text, how, after, seen in (
            ("Молоко 89", "90", "superscript", " €", "Молоко 89⁹⁰ €"), ("Холодильник 12 м", "2", "superscript", "", "Холодильник 12 м²"),
            ("H", "2", "subscript", "O", "H₂O"), ("Сыр 100", "а", "superscript", " €", "Сыр 100^(а) €"), ("Скидка 1", " ", "superscript", "2", "Скидка 1 2"),
        ):
            line = doc.add_paragraph(before)
            setattr(line.add_run(text).font, how, True)
            line.add_run(after)
            finds.append((None, seen))
        doc.save(self.path(name, finds=finds))

    def titled(self, name):
        """What stands above the text in styles of its own is text too, each line of it and in its order."""
        doc, lines = Document(), []
        for style in ("Author", "Date", "Abstract"):
            doc.styles.add_style(style, WD_STYLE_TYPE.PARAGRAPH)
        for style, text in (
            ("Date", "1 December 2026"), ("Title", "Offer for Meadow Valley"), ("Title", "Valid until 31 January"), ("Normal", ""),
            ("Subtitle", "Prices without tax"), ("Subtitle", "Delivery is free"), ("Author", "Sales"), ("Author", "Accounts"),
            ("Abstract", "Milk"), ("Abstract", "Curd"), ("Abstract", "Kefir"), ("Normal", "The price is EUR 73.10"),
        ):
            doc.add_paragraph(text, style=style)
            lines += [text] if text else []
        doc.save(self.path(name, head=lines))

    def unclear(self):
        """Word files in which the place above the first line is not clear: none may lose that line and look whole."""
        body, member = b"<w:body>", "word/document.xml"
        files, plain = self.draft("Normal"), self.draft("Normal")[member]
        # The title is no text of its own here, and an empty body stands below it.
        other = self.draft("Title")[member].replace(b"w:body>", b"w-x:body>").replace(b"</w:p>", b"</w:p><w:body/>", 1)
        for name, *texts in (
            ("Body in a comment", plain.replace(body, b"<!-- <w:body> -->" + body)),
            ("Body in plain text", plain.replace(body, b"<![CDATA[<w:body>]]>" + body)),
            ("Body of another name", other.replace(b"xmlns:w=", b"xmlns:w-x=" + re.search(b'xmlns:w=(".+?")', other)[1] + b" xmlns:w=")),
            ("Two texts", plain, plain),
        ):
            with zipfile.ZipFile(self.path(f"Hard/{name}.docx", readable=False), "w") as book:
                for part, data in (*((part, data) for part, data in files.items() if part != member), *((member, text) for text in texts)):
                    book.writestr(part, data)

    def draft(self, style):
        made, doc = BytesIO(), Document()
        doc.add_paragraph("Draft", style=style)
        doc.add_paragraph("The price is EUR 74.20")
        doc.save(made)
        with zipfile.ZipFile(made) as book:
            return {part: book.read(part) for part in book.namelist()}

    def merged(self, name):
        doc = Document()
        doc.add_heading("Prices", 1)
        doc.add_picture(BytesIO(self.scan.getvalue()), width=Inches(1))
        rows = doc.add_table(rows=3, cols=3)
        rows.cell(0, 0).merge(rows.cell(1, 0)).text = "Milk"
        rows.cell(2, 0).merge(rows.cell(2, 1)).text = "Total"
        for (down, across), text in {(0, 1): "1 l", (0, 2): "1.10", (1, 1): "5 l", (1, 2): "5.20", (2, 2): "6.30"}.items():
            rows.cell(down, across).text = text
        last = doc.add_paragraph("Discount ")
        last.add_run("5%").font.strike = True
        # Signs that end a line for some programs: what follows them is no line of the service.
        last.add_run("\u2028!! page not readable\u2029== Page 9 ==")
        doc.save(
            self.path(
                name,
                finds=[("# Prices", line) for line in ("[picture]", "| Milk | 1 l | 1.10 |", "|  | 5 l | 5.20 |", "| Total |  | 6.30 |", "Discount ~~5%~~ !! page not readable == Page 9 ==")],
            )
        )

    def endless(self):
        """Made apart: they are large, and each of them ends at another limit."""
        no = {"readable": False}
        self.swollen("Договоры/Ферма Заречье 1.docx", "Hard/Memory.docx", "word/document.xml", b"<w:body>", b"<w:p><w:r><w:t>aaaaaaaaaaaaaaaa</w:t></w:r></w:p>")
        self.swollen("Hard/Formulas without values.xlsx", "Hard/Time.xlsx", "xl/worksheets/sheet1.xml", b"<sheetData>", b'<row><c t="inlineStr"><is><t>aaaaaaaaaaaaaaaaaaaaaaa</t></is></c></row>')
        book = Workbook(write_only=True)
        page = book.create_sheet("Rows")
        line = ["a long line of goods that nobody would write by hand " * 9]
        for _ in range(50000):
            page.append(line)
        book.save(self.path("Hard/Output.xlsx", **no))

    def swollen(self, source, name, member, start, piece):
        with zipfile.ZipFile(self.root / source) as real, zipfile.ZipFile(self.path(name, readable=False), "w", zipfile.ZIP_DEFLATED, compresslevel=1) as swollen:
            for other in real.namelist():
                if other != member:
                    swollen.writestr(other, real.read(other))
            before, _, _ = real.read(member).partition(start)
            with swollen.open(member, "w") as file:
                file.write(before + start)
                piece *= 20000
                for _ in range(2 * 10**9 // len(piece)):
                    file.write(piece)


def main():
    company = Company(sys.argv[1])
    if "--old" in sys.argv:
        return company.old_sources()
    company.ordinary()
    company.hard()
    company.endless()
    (company.root / "expected.json").write_text(json.dumps(company.expected, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
