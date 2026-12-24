"""Made-up contracts and the clause numbers a reader has to give. Written before the first run of any reader.

`contracts.py <folder>` writes the files and `numbers.json`: for every file its clauses as pairs of the number
as Word shows it and the text behind it. No text stands twice in a file. `named` files are the kinds the
trial was asked for; the others go further and are counted apart.
"""
import json
import sys
from pathlib import Path

from docx import Document
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls

W = nsdecls("w")
TEXT = {
    "ru": {
        "article": "Статья", "part": "Часть", "between": "Стороны согласовали таблицу цен.", "goods": ("Товар", "Цена"), "row": ("Молоко", "89,90 €"),
        "letters": "russianLower", "abc": "абвг",
        "clauses": [
            "Предмет договора", "Поставщик передаёт товар партиями", "Покупатель принимает товар", "Приёмка идёт в день поставки", "Акт подписывают обе стороны",
            "Срок оплаты", "Покупатель платит в течение 14 дней", "Пеня составляет 0,1 % в день", "Аванс не предусмотрен", "Ответственность", "Стороны отвечают по закону",
            "Споры решает суд", "Претензию рассматривают 10 дней", "Срок действия", "Договор действует до 31 декабря", "Договор продлевается на год",
            "Уведомления шлют почтой", "Приложения есть часть договора", "Изменения вносят письменно", "Цены не меняются до конца года",
        ],
    },
    "en": {
        "article": "Article", "part": "Part", "between": "The parties have agreed the table of prices.", "goods": ("Goods", "Price"), "row": ("Milk", "EUR 89.90"),
        "letters": "lowerLetter", "abc": "abcd",
        "clauses": [
            "Subject of the contract", "The supplier delivers the goods in lots", "The buyer accepts the goods", "Acceptance is on the day of delivery", "Both parties sign the act",
            "Terms of payment", "The buyer pays within 14 days", "The penalty is 0.1% a day", "There is no advance payment", "Liability", "The parties are liable under the law",
            "Disputes go to court", "A claim is answered within 10 days", "Term of the contract", "The contract runs until 31 December", "The contract is prolonged by a year",
            "Notices go by post", "The annexes are part of the contract", "Changes are made in writing", "Prices stay the same until the end of the year",
        ],
    },
}
LEVELS = (("decimal", "%1."), ("decimal", "%1.%2."), ("decimal", "%1.%2.%3."))


class Contract:
    def __init__(self, language):
        self.words, self.doc, self.wanted, self.last = TEXT[language], Document(), [], 100
        self.left = list(self.words["clauses"])

    def numbering(self, levels, styles=()):
        """A list of its own; `levels` are the format, the text and, if set, `start` or `legal`."""
        self.last += 1
        lines = []
        for level, (kind, text, *more) in enumerate(levels):
            more = more[0] if more else {}
            style = f'<w:pStyle w:val="{styles[level]}"/>' if styles else ""
            legal = "<w:isLgl/>" if more.get("legal") else ""
            lines.append(
                f'<w:lvl w:ilvl="{level}"><w:start w:val="{more.get("start", 1)}"/><w:numFmt w:val="{kind}"/>{style}{legal}'
                f'<w:lvlText w:val="{text}"/><w:lvlJc w:val="left"/><w:pPr><w:ind w:left="{(level + 1) * 500}" w:hanging="500"/></w:pPr></w:lvl>'
            )
        root = self.doc.part.numbering_part.element
        root.insert(0, parse_xml(f'<w:abstractNum {W} w:abstractNumId="{self.last}"><w:multiLevelType w:val="multilevel"/>{"".join(lines)}</w:abstractNum>'))
        return self.list(self.last)

    def list(self, abstract, start=None):
        """The numbers of `abstract` again: with `start`, from there."""
        root = self.doc.part.numbering_part.element
        number = max([int(n.numId) for n in root.num_lst], default=0) + 1
        again = "" if start is None else f'<w:lvlOverride w:ilvl="0"><w:startOverride w:val="{start}"/></w:lvlOverride>'
        root.append(parse_xml(f'<w:num {W} w:numId="{number}"><w:abstractNumId w:val="{abstract}"/>{again}</w:num>'))
        return number

    def clause(self, number, level, seen, style=None, where=None, text=None):
        text = self.left.pop(0) if text is None else text
        line = (where or self.doc).add_paragraph(text, style=style)
        if number:
            line._p.get_or_add_pPr().append(parse_xml(f'<w:numPr {W}><w:ilvl w:val="{level}"/><w:numId w:val="{number}"/></w:numPr>'))
        if text:
            self.wanted.append([seen, text])

    def table(self):
        rows = self.doc.add_table(rows=2, cols=2)
        rows.style = "Table Grid"
        for line, texts in zip(rows.rows, (self.words["goods"], self.words["row"])):
            for cell, text in zip(line.cells, texts):
                cell.text = text


def levels(one):
    number = one.numbering(LEVELS)
    for level, seen in ((0, "1."), (1, "1.1."), (1, "1.2."), (2, "1.2.1."), (2, "1.2.2."), (0, "2."), (1, "2.1."), (1, "2.2."), (1, "2.3."), (0, "3."), (1, "3.1."),
                        (2, "3.1.1."), (2, "3.1.2."), (0, "4."), (1, "4.1."), (1, "4.2.")):
        one.clause(number, level, seen)


def many(one):
    """Past the ninth."""
    number = one.numbering(LEVELS)
    one.clause(number, 0, "1.")
    for place in range(1, 13):
        one.clause(number, 1, f"1.{place}.")
    one.clause(number, 0, "2.")
    one.clause(number, 1, "2.1.")


def headings(one):
    """The numbers belong to the styles, as in most templates; the first level has a word in it."""
    article = one.words["article"]
    number = one.numbering((("decimal", f"{article} %1."), ("decimal", "%1.%2."), ("decimal", "%1.%2.%3.")), ("Heading1", "Heading2", "Heading3"))
    for level in range(3):
        style = one.doc.styles[f"Heading {level + 1}"].element
        style.get_or_add_pPr().append(parse_xml(f'<w:numPr {W}><w:ilvl w:val="{level}"/><w:numId w:val="{number}"/></w:numPr>'))
    for level, seen in ((0, f"{article} 1."), (1, "1.1."), (1, "1.2."), (2, "1.2.1."), (0, f"{article} 2."), (1, "2.1."), (1, "2.2."), (2, "2.2.1."), (2, "2.2.2.")):
        one.clause(None, level, seen, style=f"Heading {level + 1}")
        one.doc.add_paragraph(f"{one.words['between']} {seen}")


def after_table(one):
    number = one.numbering(LEVELS)
    for level, seen in ((0, "1."), (1, "1.1."), (0, "2."), (1, "2.1.")):
        one.clause(number, level, seen)
    one.table()
    one.clause(number, 1, "2.2.")
    one.doc.add_paragraph(one.words["between"])
    one.clause(number, 1, "2.3.")
    one.table()
    one.clause(number, 0, "3.")
    one.clause(number, 1, "3.1.")


def again(one):
    """The second part counts from one again, the third goes on from five."""
    abstract = one.numbering(LEVELS) and one.last
    for part, start in enumerate((None, 1, 5), 1):
        one.doc.add_heading(f"{one.words['part']} {part}", 1)
        number, first = one.list(abstract, start), start or 1
        for level, seen in ((0, f"{first}."), (1, f"{first}.1."), (1, f"{first}.2."), (0, f"{first + 1}."), (1, f"{first + 1}.1.")):
            one.clause(number, level, seen)


def letters(one):
    kind, abc = one.words["letters"], one.words["abc"]
    number = one.numbering((("upperRoman", "%1."), ("decimal", "%1.%2.", {"legal": True}), (kind, "%3)"), ("lowerRoman", "(%4)")))
    for level, seen in ((0, "I."), (1, "1.1."), (1, "1.2."), (2, f"{abc[0]})"), (2, f"{abc[1]})"), (2, f"{abc[2]})"), (3, "(i)"), (3, "(ii)"), (3, "(iii)"), (3, "(iv)"),
                        (2, f"{abc[3]})"), (0, "II."), (1, "2.1."), (2, f"{abc[0]})"), (0, "III."), (0, "IV.")):
        one.clause(number, level, seen)


def by_hand(one):
    for seen in ("1.", "1.1.", "1.2.", "1.2.1.", "2.", "2.1.", "2.10.", "2.11.", "3)", "а)" if one.words is TEXT["ru"] else "a)", "IV.", "7.3"):
        text = one.left.pop(0)
        one.doc.add_paragraph(f"{seen}\t{text}" if len(one.left) % 2 else f"{seen} {text}")
        one.wanted.append([seen, text])


def plain_styles(one):
    """The lists python-docx offers by itself."""
    for style, seen in (("List Number", "1."), ("List Number", "2."), ("List Number", "3."), ("List Number 2", "1."), ("List Number 2", "2."), ("List Number", "4."), ("List Number", "5.")):
        one.clause(None, 0, seen, style=style)


# Further than asked


def two_columns(one):
    """Both languages side by side in one table, each with its own numbers, as many contracts are printed."""
    left, right = one.numbering(LEVELS), one.numbering(LEVELS)
    other = TEXT["en" if one.words is TEXT["ru"] else "ru"]["clauses"]
    rows = one.doc.add_table(rows=0, cols=2)
    rows.style = "Table Grid"
    for place, (level, seen) in enumerate(((0, "1."), (1, "1.1."), (1, "1.2."), (0, "2."), (1, "2.1."))):
        cells = rows.add_row().cells
        for cell, number, text in ((cells[0], left, one.words["clauses"][place]), (cells[1], right, other[place])):
            line = cell.paragraphs[0]
            line.add_run(text)
            line._p.get_or_add_pPr().append(parse_xml(f'<w:numPr {W}><w:ilvl w:val="{level}"/><w:numId w:val="{number}"/></w:numPr>'))
            one.wanted.append([seen, text])


def empty_clause(one):
    """Word counts a clause without text."""
    number = one.numbering(LEVELS)
    one.clause(number, 0, "1.")
    one.clause(number, 1, "1.1.")
    one.clause(number, 1, "1.2.", text="")
    one.clause(number, 1, "1.3.")
    one.clause(number, 0, "2.")


NAMED = (levels, many, headings, after_table, again, letters, by_hand, plain_styles)
FURTHER = (two_columns, empty_clause)


def main():
    root, numbers = Path(sys.argv[1]), {}
    root.mkdir(parents=True, exist_ok=True)
    for language in TEXT:
        for make in (*NAMED, *FURTHER):
            one, name = Contract(language), f"{make.__name__}-{language}.docx"
            make(one)
            texts = [text for _, text in one.wanted]
            assert len(set(texts)) == len(texts), name
            one.doc.save(root / name)
            numbers[name] = {"named": make in NAMED, "clauses": one.wanted}
    (root / "numbers.json").write_text(json.dumps(numbers, ensure_ascii=False, indent=1))
    print({name: len(one["clauses"]) for name, one in numbers.items()})


if __name__ == "__main__":
    main()
