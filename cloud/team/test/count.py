"""How many of the clause numbers a text gives. Fixed before the first run of any reader.

A number counts as given exactly if the line that holds the clause shows it, as Word does, right before the
clause and nothing else before it. A list sign, an indent, a heading sign and signs of bold or of an escape are
no part of the line; the one dot at the end of a number may be missing. In a table the cell stands for the line.
"""
import re


def plain(text):
    text = re.sub(r"\\([^\w\s])", r"\1", text)
    text = re.sub(r"\*\*|__|&nbsp;", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def shown(text, clause):
    """What stands before the clause; None if the clause is not there."""
    for line in text.split("\n"):
        for cell in line.split("|"):
            cell = plain(cell)
            if clause in cell:
                before = cell.partition(clause)[0].strip()
                return re.sub(r"^([-*+#]+ ?)+", "", before).strip()
    return None


def count(text, clauses):
    """The clauses that are not given exactly, as (wanted, shown, clause)."""
    wrong = []
    for wanted, clause in clauses:
        found = shown(text, clause)
        if found is None or found.removesuffix(".") != wanted.removesuffix("."):
            wrong.append((wanted, found, clause))
    return wrong
