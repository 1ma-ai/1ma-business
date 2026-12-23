"""The rules for numbers, without a model: every format of the gate in its five places, and what must stay."""

import re
import sys
import unittest
from pathlib import Path

import formats

sys.path.insert(0, str(Path(__file__).parents[2]))
import rules  # noqa: E402
from view import View  # noqa: E402


def found(text):
    view = View(text)
    return sorted({p for step in rules.STEPS for p in step(view)})


def hidden(text):
    out = [False] * len(text)
    for a, b, _ in found(text):
        out[a:b] = [True] * (b - a)
    return out


class Rules(unittest.TestCase):
    def test_every_format_in_every_place(self):
        missed = []
        for lang, cases in (("ru", formats.RU), ("en", formats.EN)):
            self.assertEqual(len(cases), 30)
            for i, (kind, number, words) in enumerate(cases):
                for j, text in enumerate(formats.places(lang, number, words)):
                    at, mask = text.rindex(number), hidden(text)
                    for m in re.finditer(r"\d+|[^\W\d_]{1,}", number):
                        # «серия» and «номер» are words, not the number
                        if m.group() not in ("серия", "номер") and not all(mask[at + m.start() : at + m.end()]):
                            missed.append((lang, i, kind, number, "sentence chat table json log".split()[j]))
                            break
        self.assertEqual(missed, [])

    def test_its_form_alone_is_enough(self):
        for kind, number in [
            ("PHONE", "+375 29 123-45-67"),
            ("PASSPORT", "4509 № 123456"),
            ("PASSPORT", "MP1234567"),
            ("EMAIL", "petrov@example.com"),
            ("ACCOUNT", "40817810099910004312"),
            ("TAX_NUMBER", "MA1953684"),
            ("TAX_NUMBER", "МА1953684"),  # typed with Cyrillic letters
            ("TAX_NUMBER", "500100732259"),
            ("TAX_NUMBER", "ма1953684"),
            ("TAX_NUMBER", "МA1953684"),
            ("PERSONAL_NUMBER", "3270490A015PB9"),
            ("PERSONAL_NUMBER", "3270490А015РВ9"),  # and with Cyrillic letters
            ("PERSONAL_NUMBER", "3270490a015pb9"),
            ("INSURANCE_NUMBER", "11223344595"),
            ("INSURANCE_NUMBER", "112 233 445 95"),
            ("INSURANCE_NUMBER", "112-233-445 95"),
            ("CARD", "4111 1111 1111 1111"),
            ("IBAN", "by13 nbrb 3600 9000 0000 2z00 ab00"),
        ]:
            self.assertEqual(found(f"итог {number} и всё"), [(5, 5 + len(number), kind)], number)

    def test_beside_its_word_a_number_needs_no_check_digits(self):
        for kind, word, number in [
            ("PHONE", "телефон", "29 123 45 67"),
            ("TAX_NUMBER", "УНП", "MA1953685"),
            ("TAX_NUMBER", "ИНН", "500100732258"),
            ("INSURANCE_NUMBER", "СНИЛС", "11223344596"),
            ("INSURANCE_NUMBER", "СНИЛС", "112 233 445 96"),
            ("INSURANCE_NUMBER", "СНИЛС", "112-233-445 96"),
            ("INSURANCE_NUMBER", "страховой номер", "3270490A015PB6"),
            ("PERSONAL_NUMBER", "личный номер", "3270490A015PB6"),
            ("PERSONAL_NUMBER", "Идентификационный №", "3270490а015рв6"),
            ("PERSONAL_NUMBER", "personal no.", "3270490A015PB6"),
            ("PERSONAL_NUMBER", "identification number", "3270490A015PB6"),
            ("ACCOUNT", "счёт", "12345678901234567890"),
        ]:
            self.assertEqual(found(f"итог {number} и всё"), [], number)
            start = len(word) + 1
            self.assertEqual(found(f"{word} {number} и всё"), [(start, start + len(number), kind)], number)

    def test_every_letter_a_form_takes_can_be_counted(self):
        """In small letters, in either script, and those that differ from K, I or S only in the alphabet's case rules."""
        for text in ("на1500000", "Мр1234567", "паспорт мр1234567", "No12 İstanbul 34", "BY12 İSTANBUL 1234"):
            self.assertEqual([k for *_, k in found(text)], ["PASSPORT"] * text.startswith("паспорт"), text)
        letters = [c for c in map(chr, range(0x80, 0x1_0000)) if c.isalpha() and c.lower() != c.upper()]
        for form in ("{}A1953684", "M{}1953684", "3270490{}015PB9", "3270490A015{0}{0}9", "{}Y13NBRB36009000", "BY13{}BRB36009000"):
            found(" ".join(form.format(c) for c in [*letters, *"ABCEHKMOPTIS"]))

    def test_the_personal_numbers_check_digit(self):
        """Valid and invalid examples of github.com/kirit0s/belarus-passport-personal-number-validator (tests, df48c3c)."""
        for number, good in (("3270287A012PB2", True), ("3041088A042PB2", True), ("3270287A012PB3", False)):
            self.assertEqual(rules.belarusian_person(number), good)

    def test_an_insurance_number_older_than_check_digits_is_not_decided_by_them(self):
        self.assertEqual(found("итог 000-000-000 00 и 00000000000"), [])

    def test_a_field_inside_a_text_names_its_value(self):
        self.assertEqual(found("phone=291234567, id=291234567"), [(6, 15, "PHONE")])
        self.assertEqual(found('{"card": "123456789012", "id": "123456789012"}'), [(10, 22, "CARD")])

    def test_the_tax_number_is_the_one_of_the_regulation(self):
        """Resolution No. 127 of 31.12.2003, example 1: 20098854 has the check digit 1."""
        self.assertEqual(sum(w * int(d) for w, d in zip(rules.TAX_WEIGHTS, "20098854")) % 11, 1)

    def test_sums_dates_quantities_and_cities_stay(self):
        for text in formats.STAY:
            self.assertEqual([text[a:b] for a, b, _ in found(text)], [], text)


if __name__ == "__main__":
    unittest.main()
