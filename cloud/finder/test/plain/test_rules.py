"""The rules for numbers, without a model: every format of the gate in its five places, and what must stay."""

import re
import sys
import unicodedata
import unittest
from functools import partial
from pathlib import Path
from unittest import mock

import formats

sys.path.insert(0, str(Path(__file__).parents[2]))
import rules  # noqa: E402
from view import View  # noqa: E402


def found(text):
    return rules_of(View(text))


def rules_of(view):
    return sorted({p for step in rules.steps(view) for p in step()})


def hidden(text):
    out = [False] * len(text)
    for a, b, _ in found(text):
        out[a:b] = [True] * (b - a)
    return out


def cut(text):
    """What is found, as it reads in the view."""
    view = View(text)
    return [view.rows[a:b] for a, b, _ in rules_of(view)]


BREAKS = "\n", "\r\n", "\r", r"\n", r"\r\n", r"\r", r"\u000a", r"\u000d\u000a"

# Every form that may have a space (_) or a hyphen (~) between its groups, and the word it needs.
SPACED = [
    ("PHONE", "", "+7_912_345_67_89 +375_29_123_45_67 +1_212_555_0143 +44_(0)_20_7946_0958 +49_30_1234_5678 8_029_123_45_67"
    " 375_29_123_45_67 8(0212)_12_34_56 8_(0212)_12_34_56 916_123_45_67 7_916_123_45_67 8916_123_45_67 (029)_123_45_67 029_123_45_67"
    " (0212)_12_34_56 80_29_123_45_67 8_0154_29_38_25 80_154_29_38_25 8_02139_30_955 (415)_555_2671 1_(415)_555_2671 415_555_2671"
    " 07700_900123 07700_900_123 020_7946_0958 (01632)_960123 01632_960123"),
    ("PHONE", "", "+7~912~345~67~89 +375~29~123~45~67 +1~212~555~0143 +44~(0)~20~7946~0958 +49~30~1234~5678 8~029~123~45~67 8(029)123~45~67"
    " 375~29~123~45~67 37529123~45~67 8(0212)12~34~56 8~(0212)~12~34~56 916~123~45~67 7~916~123~45~67 7~(916)~123~45~67 8916~123~45~67"
    " 029~123~45~67 (0212)~12~34~56 029~234~56~78 (029)~234~56~78 234~56~78 80~29~123~45~67 8~0154~29~38~25 80~154~29~38~25 8~02139~30~955"
    " (415)~555~2671 1~415~555~2671 415~555~2671 07700~900123 07700~900~123 020~7946~0958 (01632)~960123 01632~960123"),
    ("PHONE", "", "8_(029)_123~45~67 +375_(29)_123~45~67 8_029_123~45~67 80_29_123~45~67 375_29_123~45~67 (0212)_12~34~56 8_(0212)_12~34~56"
    " 8_0154_29~38~25 8_02139_30~955 8_02139_3~09~55 (415)_555~2671 415_555~2671 07700_900~123"),
    ("PHONE", "тел.", "29_123_45_67 29~123~45~67 29_123~45~67 1234_56_78 12_345~67 25~12~40 2~25~12~40 29~12~34~567 29_~_123_~_45_~_67"
    " 234_~_56_~_78 8_029_123_~_45_~_67 29_123_~_45_~_67 495_123_~_4567 8_029_123_~_45_67 +48_22_123_~_45_~_67 (415)_555_~_2671"
    " 020_7946_~_0958 8_029_~_992_39_12 601_234_567 601_~_234_~_567"),
    ("CARD", "", "4111_1111_1111_1111 4111~1111~1111~1111 4111_~_1111_~_1111_~_1111"),
    ("IBAN", "", "BY13_NBRB_3600_9000_0000_2Z00_AB00 BY13~NBRB~3600~9000~0000~2Z00~AB00"),
    ("INSURANCE_NUMBER", "", "112_233_445_95 112~233~445~95 112~233~445_95 112~233~445__95"),
    ("INSURANCE_NUMBER", "СНИЛС", "112_233_445_96 112~233~445~96 112~233~445_96 112~233~445__96"),
    ("PASSPORT", "", "4509_№_123456 45_09_№123456 серия_45_09_номер_123456 MP_1234567"),
    ("PASSPORT", "паспорт", "45_09_123456 75_1234567 45_09_№_123456 XX_1234567"),
    ("ACCOUNT", "счёт", "12345_678_9_0123_4567890 12345~678~9~0123~4567890"),
    ("BIRTH_DATE", "родился", "27~04~1990 1990~04~27 27_апреля_1990 27_апреля_1990_г"),
    ("BIRTH_DATE", "born", "April_27,_1990 27th_of_April_1990"),
]
# Every space there is, and every hyphen but the long dash, which is a sign of the sentence.
SPACES = [c for c in map(chr, range(0x1_0000)) if unicodedata.category(c) == "Zs"]
SIGNS = [(" ", "-"), *((space, "-") for space in SPACES), *((" ", hyphen) for hyphen in "\u2010\u2011\u2012\u2013\u2212\uff0d")]
SIGNS += [("\u00a0", "\u2011"), ("\u202f", "\u2212")]


def spots(word, number, space, hyphen):
    """The places a number may stand in, with the signs of its groups around it too: a name, the text, where the number begins."""
    beside = f"{word}{space}" if word else ""
    for name, before, after in (
        ("bare", "", " и всё"),
        ("behind another word", f"итог {beside}", " и всё"),
        ("behind four digits", f"Чек 5521{space}{hyphen}{space}{beside}", " принят"),
        ("behind a date", f"Заказ от 12.05.2026{space}{beside}", " принят"),
        ("behind a date and a hyphen", f"Заказ от 12.05.2026{space}{hyphen}{space}{beside}", " принят"),
        ("before a tab and a number", f"итог\t{beside}", "\t24"),
        ("below its word", f"{word}\n" if word else "итог\n", "\n"),
        ("below its word, as an escape", f"{word}\\n" if word else "итог\\n", "\\n"),
    ):
        # Of three groups with spaces alone, a number right before them makes a row of numbers and no phone.
        if not (word and name == "bare" or number.startswith(f"415{space}") and re.search(rf"\d{space}$", before)):
            yield name, before + number + after, len(before.replace("\\n", "\n"))


class Rules(unittest.TestCase):
    def test_array_and_slash_columns(self):
        for text, expected in [
            ('{"columns":["ref","dob","phone"],"rows":[[1,"12.08.2001","32-41-89"]]}', ["12.08.2001", "32-41-89"]),
            ('{"headers":["id","memo","тел"],"index":[1],"data":[[2, "Hall, rear", "71-04-29"]]}', ["71-04-29"]),
            (r'{"values":[["ref","phone"],["hall \"blue, rear\"", "24-89-17"]]}', ["24-89-17"]),
            ('{"values":[["дата рождения","код"],\n["04.03.1998", 5]]}', ["04.03.1998"]),
            (r'{"cols":["ref","phone"],"errors":[],"data":[["", "54\u002d31-19"]]}', ["54-31-19"]),
            ('[{"cols":["phone","id"]},{"notes":["31-48-04","no"]}]', []),
            ("фио / дата рождения / размер перчаток\nмельник ева / 03.02.1991 / M", ["мельник ева", "03.02.1991"]),
            ("Ref / DOB / Seats\nwest / 07/03/1981 / 12\nnorth / 02/11/1980 / 4", ["07/03/1981", "02/11/1980"]),
            ("Ref / Phone / Number of seats in the hall by the door\nwest / 37-45-09", []),
            ("Ref / Phone / Number of seats in the hall by the door\nwest / 37-45-09 / 2", ["37-45-09"]),
        ]:
            with self.subTest(text=text):
                view = View(text)
                self.assertEqual([view.rows[a:b] for a, b, _ in rules.tables(view)], expected)
        self.assertIn("32-41-89", cut("ref / phone\n32-41-89 / no"))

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
        """A number is found whole wherever it stands, nothing of its neighbours with it, and every sign gives what the plain
        one gives."""
        for kind, word, forms in SPACED:
            for form in forms.split(" "):
                plain = {}
                for space, hyphen in SIGNS:
                    number = form.replace("_", space).replace("~", hyphen)
                    for name, text, at in spots(word, number, space, hyphen):
                        places = [p for p in found(text) if p[1] > at]
                        with self.subTest(place=name, text=ascii(text)):
                            self.assertEqual(plain.setdefault(name, places), places)
                            self.assertIn(kind, [k for *_, k in places])
                            self.assertEqual((min(places)[0], max(b for _, b, _ in places)), (at, at + len(number)), places)
                            self.assertTrue(all(any(a <= i < b for a, b, _ in places) for i in range(at, at + len(number))), places)

    def test_a_form_that_wants_hyphens_takes_no_spaces(self):
        """Without a word these are any numbers: only a hyphen says that the groups belong together."""
        for form in ("234_56_78", "29_555_11_22", "44_20_7946_0958", "44~20~7946~0958", "1_415_555_2671"):
            for space, hyphen in SIGNS:
                number = form.replace("_", space).replace("~", hyphen)
                with self.subTest(number=ascii(number)):
                    self.assertEqual(found(f"итог {number} и всё"), [])

    def test_a_long_dash_and_a_tab_are_no_part_of_a_number(self):
        """One is a sign of the sentence, the other the border of a cell."""
        series = "серия 45 09_номер 123456", "серия_45 09_номер_123456", "45 09_№ 123456", "45 09_123456"
        for sign in "\u2014\u2015\ufe58\t":
            for number in ("+375 29_123 45 67", "8 029_123 45 67", "112-233-_445 95", "4111 1111_1111 1111", "МР_1234567", "27_04_1990", *series):
                for word in ("", "тел. ", "паспорт ", "СНИЛС ", "родился "):
                    text = word + number.replace("_", sign)
                    self.assertFalse([part for part in cut(text) if sign in part], ascii(text))

    def test_a_space_and_a_hyphen_are_the_same_in_a_table(self):
        heads = {"PHONE": "Телефон", "CARD": "Карта", "INSURANCE_NUMBER": "СНИЛС", "PASSPORT": "Паспорт", "BIRTH_DATE": "Дата_рождения"}
        heads |= {"ACCOUNT": "Номер_счёта", "IBAN": "IBAN"}
        for kind, _, forms in SPACED:
            for form in forms.split(" "):
                for space, hyphen in SIGNS:
                    number, head = (s.replace("_", space).replace("~", hyphen) for s in (form, heads[kind]))
                    for sign in (";", "\t", "|", "   ", 3 * space):
                        if "  " in form.replace("_", " ") and not sign.strip(space + " "):
                            continue  # two spaces are the border of a cell there
                        text = f"Код{sign}{head}{sign}Штук\n17{sign}{number}{sign}24\n"
                        with self.subTest(text=ascii(text)):
                            view = View(text)
                            self.assertEqual([(text[a:b], k) for a, b, k in rules.tables(view)], [(number, kind)])

    def test_a_sum_is_no_phone_whatever_stands_behind_it(self):
        for sign in ("\u2013", " \u2013", "\u00a0\u2013", "\u2014"):
            for space in " \u00a0":
                self.assertEqual(found(f"телефон стоит 125{space}000{sign} дорого"), [])

    def test_a_phone_beside_its_word_ends_where_the_phone_ends(self):
        for number in ("+375 29 123-45-67", "8 (029) 123-45-67", "234-56-78", "020 7946 0958", "29 555 11 22", "1234 56 78", "+49 30 123456"):
            for behind in (
                *(" (9:00-18:00)", " - 24 часа", " (3 этаж)", " \u2013 3 этаж", " (24 hours)", " - 15 мая приём", "\t24", "\t150"),
                *(" - 2 desks", ", 3 этаж", " / 24 часа", " 3 этаж"),
            ):
                if (number, behind) != ("29 555 11 22", " 3 этаж"):
                    with self.subTest(number=number, behind=behind):
                        self.assertEqual(cut(f"Тел. {number}{behind}"), [number])
        for number in ("25-12-40", "2-12-45", "2-25-12-40"):  # and two pairs behind hyphens end it before any other number
            self.assertEqual(cut(f"Тел. {number} 24 часа"), [number])

    def test_beside_its_word_two_pairs_behind_hyphens_are_a_phone(self):
        for hyphen in "-\u2010\u2011\u2012\u2013\u2212":
            for number in ("25-12-40", "12-03-85", "2-12-45", "2-25-12-40", "29-12-34-567"):
                number = number.replace("-", hyphen)
                for word in ("тел. ", "тел ", "факс: ", "Телефон отдела: "):
                    self.assertEqual(cut(f"{word}{number}, приёмная"), [number], ascii(word + number))
        for date in ("12-03-2026", "12.03.2026", "12/03/2026", "2026-03-12"):
            self.assertEqual(cut(f"тел. {date}"), [], date)
        # Behind another word it is the day something happened to the telephone.
        self.assertEqual(cut("Телефон куплен 25-12-24"), [])

    def test_a_range_of_sums_beside_a_phone_word_is_no_phone(self):
        for text in (
            *("Телефон стоит 125 000-130 000 руб. с чехлом", "Расходы на телефон 10 000-12 000 в месяц", "телефон 10-12 000 в год"),
            *("телефон 12500-13000 руб.", "телефон 125 000 - 130 000"),
        ):
            for hyphen in "-\u2013\u2212":
                self.assertEqual(cut(text.replace("-", hyphen)), [], text)

    def test_a_price_behind_a_phone_leaves_the_phone(self):
        for number in ("291234567", "2345678", "251240", "29 555 11 22", "234-56-78", "+375 29 123-45-67"):
            for behind in (" - 2 шт.", " - 500 руб.", " - 12 500 руб.", " \u2013 25 руб.", ", 500 руб.", " - 1 500 000 руб."):
                if not (number.isdigit() and len(number) < 8 and "000 000" in behind.replace("500", "000")):  # that may be a range
                    self.assertEqual(cut(f"Тел. {number}{behind}"), [number], behind)

        for behind in (" EUR 150", " руб.", " %"):  # groups that no sum has
            self.assertEqual(cut(f"Тел. 29 123 45 67{behind}"), ["29 123 45 67"])
            self.assertEqual(cut(f"Тел. 29 123 45 67, 33 765 43 21{behind}"), ["29 123 45 67", "33 765 43 21"])
            self.assertEqual(cut(f"телефон 12500{behind}"), [])

    def test_every_phone_in_a_row_is_found(self):
        first, *others = phones = ["29 555 11 22", "33 555 33 44", "44 555 66 77"]
        for sign in (" ", ", ", "; ", " / ", " и ", " or ", " - ", ",\n", ";\n", " и\n", "\n", r",\n", r"\n", ",\r\n"):
            with self.subTest(sign=ascii(sign)):
                self.assertEqual(cut("Телефоны: " + sign.join(phones)), phones)
        self.assertEqual(cut("Тел.: 8 029 123-45-67 - 8 033 765-43-21"), ["8 029 123-45-67", "8 033 765-43-21"])
        self.assertEqual(cut("Телефон: 29 555 11 22, 12 500 руб."), [first])

    def test_a_phone_inside_belarus_needs_no_word(self):
        """Every split of the numbering plan, with and without brackets."""
        for code, groups in (
            *(("29", "123 45 67"), ("17", "123 45 67"), ("212", "12 34 56"), ("152", "77 12 34"), ("154", "29 38 25")),
            *(("2139", "30 955"), ("2139", "3 09 55"), ("154", "293825"), ("29", "1234567")),
        ):
            for begin in (f"8 0{code} ", f"8 (0{code}) ", f"8(0{code})", f"80 {code} ", f"80{code} ", f"80 ({code}) "):
                for hyphens in (False, True, None):
                    number = begin + groups if not hyphens else (begin + groups).strip().replace(" ", "-")
                    number = begin + groups.replace(" ", "-") if hyphens is None else number
                    if number.replace(" ", "").replace("-", "").isdigit() and not {" ", "-"} & set(number[2:]):
                        continue
                    self.assertEqual(cut(f"Перезвоните: {number}, завтра"), [number])
        for text in ("Сумма 8 0154 рублей", "заказ 8 0154 29 от 12.03", "артикул 8 0154", "итого 8 015 429 руб."):
            self.assertEqual(cut(text), [], text)

    def test_every_code_of_the_plan_behind_every_prefix(self):
        """The codes of libphonenumber's data for Belarus: Minsk and the mobile operators, the regions, the districts."""
        for code in ("17", "24", "25", "29", "33", "44"):
            for begin in (f"80 {code}", f"80-{code}", f"80 ({code})", f"80{code}", f"8 0{code}", f"8-0{code}", f"8 (0{code})", f"+375 {code}", f"+375 ({code})"):
                for groups in ("912 34 56", "912-34-56", "9123456"):
                    number = f"{begin}{'-' if '-' in begin else ' '}{groups}"
                    self.assertEqual(cut(f"Перезвоните: {number}, завтра"), [number])
            self.assertEqual(cut(f"Перезвоните: 80{code}9123456, завтра"), [f"80{code}9123456"])
        for code in ("152", "163", "174", "212", "222", "232", "1511", "1631", "2139", "2230", "2330"):
            for begin in (f"80 {code}", f"80-{code}", f"80 ({code})", f"8 0{code}", f"8 (0{code})"):
                number = f"{begin} {'91234' if len(code) == 4 else '91-23-45'}"
                self.assertEqual(cut(f"Перезвоните: {number}, завтра"), [number])

    def test_a_number_with_check_digits_is_tried_at_every_place(self):
        for number in ("4111 1111 1111 1111", "112-233-445 95", "BY13 NBRB 3600 9000 0000 2Z00 AB00"):
            for before in ("5521 ", "5521 - ", "Чек № 1024 ", "Оплата 12.05.2026 ", "Заказ 5521 \u2013 ", "BY13 "):
                self.assertIn(number, cut(f"{before}{number} принят"), before)
        # Two candidates that share digits: nothing of either stays.
        shared = "2026 5555 5555 5555 4444"
        self.assertTrue(rules.luhn(shared[:19]) and rules.luhn(shared[5:]))
        self.assertEqual(cut(shared), [shared[:19], shared[5:]])

    def test_a_row_with_a_word_of_a_heading_is_a_row(self):
        for end in BREAKS:
            for sign in (";", "\t", "|", "   "):
                table = lambda *rows: end.join(sign.join(row) for row in rows)  # noqa: E731
                with self.subTest(sign=sign, end=ascii(end)):
                    text = table(("ФИО", "Телефон", "Оплата"), ("Лось Демид", "295551122", "карта"), ("Рысь Ада", "337654321", "наличные"))
                    self.assertEqual(cut(text), ["Лось Демид", "295551122", "Рысь Ада", "337654321"])
                    text = table(("Имя", "Дата рождения", "Документ"), ("Лось Демид", "12.03.1985", "паспорт"), ("Рысь Ада", "01.02.1990", "права"))
                    self.assertEqual(cut(text), ["Лось Демид", "12.03.1985", "Рысь Ада", "01.02.1990"])
                    # The line may be a row or a heading: both are read, and the heading below begins its own table.
                    text = table(("ФИО", "Оплата"), ("Лось Демид", "карта"), ("Рысь Ада", "наличные"), ("Код", "Паспорт"), ("17", "4510 123456"))
                    self.assertLessEqual({"Лось Демид", "Рысь Ада", "4510 123456"}, set(cut(text)))
                    # What stands under a listed word of a row is not what the word says.
                    text = table(("ФИО", "Телефон", "Оплата"), ("Лось Демид", "295551122", "карта"), ("Рысь Ада", "337654321", "100200300400"))
                    self.assertEqual(cut(text), ["Лось Демид", "295551122", "Рысь Ада", "337654321"])
                    # A listed word under a name is a heading, and the columns above it are over.
                    text = table(("ФИО", "Телефон"), ("Лось Демид", "295551122"), ("Телефон", "Штук"), ("337654321", "1500001"))
                    self.assertEqual(cut(text), ["Лось Демид", "295551122", "337654321"])
                    text = table(("ФИО", "Телефон"), ("Лось Демид", "295551122"), ("Телефон", "ФИО"), ("337654321", "Рысь Ада"))
                    self.assertEqual(cut(text), ["Лось Демид", "295551122", "337654321", "Рысь Ада"])

    def test_a_table_in_a_string_begins_and_ends_with_the_string(self):
        table = ("Имя;Телефон", "Нина Лось;295551122", "Олег Сыч;337654321")
        for end in (r"\n", r"\r\n", r"\u000a"):
            for last in ("", end):
                text = '{"rows":2,"csv":"%s","total":150000,"b":"x;150000"}' % (end.join(table) + last)
                self.assertEqual(cut(text), ["Нина Лось", "295551122", "Олег Сыч", "337654321"], ascii(end))
            # Its columns are not those of the lines around it.
            text = 'Код;phone\n17;295551122\n{"t":"%s"}\n18;337654321' % end.join(("Штук;Код", "150000;1500001"))
            self.assertEqual(cut(text), ["295551122", "337654321"])
            # Outside a string a quote is that of a cell.
            self.assertEqual(cut(f'Имя;phone{end}"Лось; Анна";295551122{end}Рысь;337654321'), ["Лось; Анна", "295551122", "Рысь", "337654321"])
            text = f'Имя;phone{end}"Лось{end}Анна";295551122{end}Рысь;337654321'  # and one that holds a line end
            self.assertEqual(cut(text), ["Лось", "Анна", "295551122", "Рысь", "337654321"])

    def test_it_does_not_matter_where_a_long_text_is_parted(self):
        text = "Телефон:\n295551122\n\nДата рождения\n12.03.1985\nПаспорт: 4510\n123456\n4111 1111\n1111 1111\nзвоните +375 29 123\n45 67"
        whole, by = found(text), rules.stretches
        self.assertGreater(len(whole), 7)
        for size in range(1, len(text)):
            with mock.patch.object(rules, "stretches", partial(by, size=size)):
                self.assertEqual(sorted(set(found(text))), whole, size)

    def test_a_line_end_reads_as_a_space(self):
        """What a space between two words or two groups finds, a line end finds too, each row's part by itself."""
        for text, *places in (
            *(("Телефон:@295551122", "295551122"), ("тел.@295551122", "295551122"), ("Телефон отдела:@29 555 11 22", "29 555 11 22")),
            *(("Дата рождения@12.03.1985", "12.03.1985"), ("Дата@рождения 12.03.1985", "12.03.1985"), ("д.@р. 12.03.1985", "12.03.1985")),
            *(("родился 12@марта 1985", "12", "марта 1985"), ("12.03.1985@года рождения", "12.03.1985"), ("12.03.1985 г.@р.", "12.03.1985")),
            *(("Идентификационный номер@3270490A015PB7", "3270490A015PB7"), ("личный@номер 3270490A015PB7", "3270490A015PB7")),
            *(("Паспорт:@4510 123456", "4510 123456"), ("Паспорт: 4510@123456", "4510", "123456"), ("4509 №@123456", "4509 №", "123456")),
            ("Паспорт@Серия: 4510@Номер: 123456", "Серия: 4510", "Номер: 123456"),
            *(("ИНН@500100732258", "500100732258"), ("СНИЛС@112-233-445 96", "112-233-445 96"), ("112-233-@445 95", "112-233-", "445 95")),
            *(("счёт@12345678901234567890", "12345678901234567890"), ("4111 1111@1111 1111", "4111 1111", "1111 1111")),
            *(("звоните +375 29 123@45 67, спасибо", "+375 29 123", "45 67"), ("8 029 123@45 67", "8 029 123", "45 67")),
            *(("BY13 NBRB 3600@9000 0000 2Z00 AB00", "BY13 NBRB 3600", "9000 0000 2Z00 AB00"), ("phone:@291234567", "291234567")),
            *(('"phone":@"291234567"', "291234567"), ('"card": "4111 1111@1111 1112"', "4111 1111", "1111 1112")),
            ('"card":@"4111 1111 1111 1112"', "4111 1111 1111 1112"),
            ('"phone": "29 611 22 33@29 700 11 22"', "29 611 22 33", "29 700 11 22"),
            ("Телефоны:@295551122@337654321@447654321", "295551122", "337654321", "447654321"),
            ("Телефоны:@- 295551122@- 337654321", "295551122", "337654321"),
            ("Тел.: 295551122,@337654321;@447654321 или", "295551122", "337654321", "447654321"),
            ("тел. 295551122 or@337654321", "295551122", "337654321"),
            # Another number or another thing on the next line, whatever a space would make of them.
            *(("тел. 29 123 45 67@12 500 рублей", "29 123 45 67"), ("тел. 295551122@15 коробок", "295551122")),
            *(("+49 30 1234567@17 коробок", "+49 30 1234567"), ("+7 916 123 45 67@8 916 765 43 21", "+7 916 123 45 67", "8 916 765 43 21")),
        ):
            for sign in BREAKS:
                with self.subTest(text=text, sign=ascii(sign)):
                    self.assertEqual(cut(text.replace("@", sign)), places)

    def test_an_empty_line_is_never_looked_over(self):
        for sign in BREAKS:
            for text in ("Телефон отдела:@@295551122", "Телефон:@ @295551122", "личный@@номер 3270490A015PB7", "4111 1111@@1111 1111"):
                self.assertEqual(cut(text.replace("@", sign)), [], (text, ascii(sign)))
            self.assertEqual(cut("Телефоны: 295551122,@@337654321".replace("@", sign)), ["295551122"])

    def test_what_a_line_gives_by_itself_stays_beside_any_other(self):
        """Each format of the gate above and below each of its kind: nothing that it alone gives is lost, and no range holds
        a line end."""
        lines = [f"{words[0]} {number}" for _, number, words in (*formats.RU, *formats.EN)][::3]
        alone = {line: cut(line) for line in lines}
        for above in lines:
            for below in lines:
                text = f"{above}\n{below}"
                hits = found(text)
                self.assertFalse([hit for hit in hits if "\n" in text[hit[0] : hit[1]]], text)
                hits = {text[a:b] for a, b, _ in hits}
                self.assertLessEqual({*alone[above], *alone[below]}, hits, text)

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
                                    places = [view.place(*p) for p in rules.tables(view)]
                                    self.assertEqual([(text[a:b], k) for a, b, k, *_ in places], [(v, kind) for v in values])

    def test_a_mark_of_a_file_is_no_part_of_a_field(self):
        self.assertEqual(found('"\ufeffфио\r": "\ufeffДемид Лось\r"'), [(11, 21, "PERSON")])
        self.assertEqual(found('\ufeff"Код, номер",phone\r\n17,291234567\r\n'), [(24, 33, "PHONE")])
        self.assertEqual(cut("\ufeff   Код   phone\n17   291234567"), ["291234567"])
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
