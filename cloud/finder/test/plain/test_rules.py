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


# Every form that may have a space (_) or a hyphen (~) between its groups, and the word it needs.
SPACED = [
    ("PHONE", "", "+7_912_345_67_89 +375_29_123_45_67 +1_212_555_0143 +44_(0)_20_7946_0958 +49_30_1234_5678 8_029_123_45_67"
    " 375_29_123_45_67 8(0212)_12_34_56 916_123_45_67 8916_123_45_67 (029)_123_45_67 029_123_45_67 (0212)_12_34_56"
    " (415)_555_2671 1_(415)_555_2671 415_555_2671 07700_900123 07700_900_123 020_7946_0958 (01632)_960123 01632_960123"),
    ("PHONE", "", "+7~912~345~67~89 +375~29~123~45~67 +1~212~555~0143 +44~20~7946~0958 +49~30~1234~5678 8~029~123~45~67 8(029)123~45~67"
    " 37529123~45~67 8(0212)12~34~56 916~123~45~67 8916~123~45~67 029~123~45~67 (0212)~12~34~56 029~234~56~78 (029)~234~56~78 234~56~78"
    " (415)~555~2671 1~415~555~2671 415~555~2671 07700~900~123 020~7946~0958 (01632)~960123 01632~960123"),
    ("PHONE", "", "8_(029)_123~45~67 +375_(29)_123~45~67 8_029_123~45~67 375_29_123~45~67 (0212)_12~34~56 (415)_555~2671 07700_900~123"),
    ("PHONE", "тел.", "29_123_45_67 29~123~45~67 29_123~45~67 1234_56_78 12_345~67"),
    ("CARD", "", "4111_1111_1111_1111 4111~1111~1111~1111 4111_~_1111_~_1111_~_1111"),
    ("IBAN", "", "BY13_NBRB_3600_9000_0000_2Z00_AB00"),
    ("INSURANCE_NUMBER", "", "112_233_445_95 112~233~445~95 112~233~445_95 112~233~445__95"),
    ("INSURANCE_NUMBER", "СНИЛС", "112_233_445_96 112~233~445~96 112~233~445_96 112~233~445__96"),
    ("PASSPORT", "", "4509_№_123456 45_09_№123456 серия_45_09_номер_123456 MP_1234567"),
    ("PASSPORT", "паспорт", "45_09_123456 75_1234567 45_09_№_123456 XX_1234567"),
    ("ACCOUNT", "счёт", "12345_678_9_0123_4567890"),
    ("BIRTH_DATE", "родился", "27~04~1990 1990~04~27 27_апреля_1990 27_апреля_1990_г."),
    ("BIRTH_DATE", "born", "April_27,_1990 27th_of_April_1990"),
]
SIGNS = [(" ", "-"), ("\u00a0", "-"), *((space, hyphen) for space in " \u00a0" for hyphen in "\u2010\u2011\u2012\u2013")]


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

    def test_a_space_and_a_hyphen_are_the_same_in_every_form(self):
        for kind, word, forms in SPACED:
            for form in forms.split(" "):
                for space, hyphen in SIGNS:
                    number = form.replace("_", space).replace("~", hyphen)
                    for before in (word,) if word else ("", "итог"):
                        text = f"{before} {number} и всё".lstrip()
                        at = text.index(number)
                        with self.subTest(text=ascii(text)):
                            # A date may end before its last sign, and an address of a phone may begin behind its first.
                            (a, b, given), *more = [p for p in found(text) if p[2] == kind] or [(0, 0, None)]
                            self.assertEqual((a, text[a:b].rstrip("."), given), (at, number.rstrip("."), kind), more)

    def test_a_sum_is_no_phone_whatever_stands_behind_it(self):
        for sign in ("\u2013", " \u2013", "\u00a0\u2013", "\u2014"):
            for space in " \u00a0":
                self.assertEqual(found(f"телефон стоит 125{space}000{sign} дорого"), [])

    def test_an_iban_ends_before_the_next_column(self):
        for between in " \t\u00a0":
            number = "BY13 NBRB 3600 9000 0000 2Z00 AB00"
            self.assertEqual(found(f"{number}{between}BYN"), [(0, len(number), "IBAN")])

    def test_every_case_of_the_word_for_a_personal_number(self):
        endings = "ый ого ому ым ом ые ых ыми".split()
        nouns = "номер номера номеру номером номере номера номеров номерам номерами номерах №".split()
        number = "3270490A015PB6"
        for ending in endings:
            one, other = f"личн{ending}", f"идентификационн{ending}"
            for noun in nouns:
                for word in (
                    *(one, other, f"{one} {other}", f"{other} {one}", f"{one} ({other})", f"{other} ({one})", f"({one}) {other}"),
                    *(f"({other}) {one}", f"{other}\u00a0{one}", one.title(), other.upper()),
                ):
                    text = f"{word} {noun} {number}"
                    self.assertEqual(found(text), [(len(text) - len(number), len(text), "PERSONAL_NUMBER")], text)

    def test_a_break_and_a_mark_of_a_file_are_no_part_of_a_table(self):
        """In every layout, for the first and the last column, as themselves and as escapes."""
        for kind, head, values in (("PHONE", "phone", ("291234567", "297654321")), ("PASSPORT", "Паспорт", ("45 09 123456", "4509 654321"))):
            for sign in (*rules.CELLS, r"\t"):
                for begin in ("", "\ufeff", r"\ufeff"):
                    for end in ("\n", "\r\n", r"\n", r"\r\n", "\r\r\n"):
                        for quote in ("", '"') if sign in ";," else ("",):
                            for first in (True, False):
                                rows = [(f"{quote}{a}{quote}", b) for a, b in ((head, "Код"), (values[0], "17"), (values[1], "18"))]
                                text = begin + "".join(sign.join(row if first else row[::-1]) + end for row in rows)
                                with self.subTest(text=ascii(text)):
                                    view = View(text)
                                    places = [view.place(*p) for p in rules.tables(view.rows)]
                                    self.assertEqual([(text[a:b], k) for a, b, k, *_ in places], [(v, kind) for v in values])

    def test_a_mark_of_a_file_is_no_part_of_a_field(self):
        self.assertEqual(found('"\ufeffфио\r": "\ufeffДемид Лось\r"'), [(11, 21, "PERSON")])
        self.assertEqual(found('\ufeff"Код, номер",phone\r\n17,291234567\r\n'), [(24, 33, "PHONE")])
        self.assertEqual(found("Код;phone\r\n17;5\r\n\r\n18;291234567"), [])  # the empty line ends the table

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
