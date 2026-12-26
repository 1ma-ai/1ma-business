"""What one item teaches the finder about the others: a value repeats in every spelling of its blanks and line ends.

In the lines below ⏎ is a line end, tried as itself and as an escape; what is hidden stands between ‹ and ›. Everything is
asked twice, the second time from the caches, and each repeat as a text and as an identifier, where only repeats are hidden."""

import time
import unicodedata
import unittest
from itertools import product

from stand_in import StandIn, check, cut16, finder

from places import Repeats  # noqa: I001
from rules import steps
from view import View

ENDS = "\n", "\r\n", "\r", r"\n", r"\r\n", r"\u000d\u000a"
BLANKS = *(sign for sign in map(chr, range(0x10000)) if unicodedata.category(sign) == "Zs"), r"\u202f", r"\u00a0"
MIXED = ("\r\n", "\n"), ("\n", "\r\n"), ("\r", "\n"), (r"\r\n", r"\n"), ("\n  ", " \r\n"), ("\n\n", "\n")
SPACES = (" ", "\n"), (" ", " ")


def ask(engine, *items):
    """The items with a mark around everything hidden in them."""
    given = []
    items = [{"text": item} if isinstance(item, str) else item for item in items]
    for _ in engine._work(finder.Request([finder.Item(item) for item in items], given.append, lambda: None)):
        pass
    out = []
    for item, found in zip(items, given[0]["items"], strict=True):
        check(item, found)
        at, text = 0, ""
        for a, b, *_ in found["places"]:
            text += f"{cut16(item['text'], at, a)}‹{cut16(item['text'], a, b)}›"
            at = b
        out.append(text + cut16(item["text"], at, 10**7))
    return out


def plain(text):
    return text.replace("‹", "").replace("›", "")


class Learned(unittest.TestCase):
    maxDiff = None

    def shows(self, sources, others, **models):
        """The sources teach; each of the others shows what was learned, and nothing else does."""
        engine = finder.Finder(StandIn(**models))
        texts = [f"see {other} today" for other in others]
        for cache in ("cold", "warm"):
            with self.subTest(cache=cache, sources=sources):
                got = ask(engine, *sources, *map(plain, texts), *({"text": plain(other), "identifier": True} for other in others))
                self.assertEqual(got[len(sources) :], [*texts, *others])

    def fields(self, label, value):
        """A field as an item with its label and inside a JSON string, with every line end."""
        for end in ENDS if "⏎" in value else ENDS[:1]:
            written = value.replace("⏎", end)
            yield {"text": written, "label": label}
            yield '{"n":17,"%s":"%s"}' % (label, written)

    def test_address_repeats_with_and_without_its_completion(self):
        for address, piece in [
            ("Suite 6, 42 Flint Rd", "42 Flint Rd"),
            ("71 Cliff St, Austin, TX 78701", "71 Cliff St, Austin, TX"),
            ("16 Blue Rd, Bath BA1 6RG", "16 Blue Rd, Bath BA1"),
            ("ул. Утиная, д. 3, комн. 17", "ул. Утиная, д. 3"),
            ("Лунный б-р, д. 71", "б-р, д. 71"),
        ]:
            engine = finder.Finder(StandIn(streets=[piece]))
            for cache in ("cold", "warm"):
                with self.subTest(address=address, cache=cache):
                    got = ask(engine, address, *({"text": s, "identifier": True} for s in (piece, address)))
                    self.assertEqual(got, [f"‹{address}›", f"‹{piece}›", f"‹{address}›"])

    def test_a_number_with_spaced_hyphens(self):
        for number in ("234 - 56 - 78", "8 029 123 - 45 - 67", "987 \u2013 97 \u2013 30"):
            for source in self.fields("phone", f"29 611 22 33⏎{number}"):
                self.shows([source], [f"‹{number}›"])

    def test_a_number_of_a_list_without_its_place_in_it(self):
        for end in ENDS:
            self.shows([f"Телефоны:{end}1. 295551122{end}2. 337654321{end}"], ["‹337654321›", "‹295551122›"])

    def test_a_number_over_a_line_end_is_known_on_one_line(self):
        for end in ENDS:
            for text, one_line in (
                *(("Паспорт 4611⏎234567", "4611 234567"), ("тел. 29 611⏎22 33", "29 611 22 33")),
                *(("родился 12 марта⏎1985 года", "12 марта 1985 года"), ("card 4111 1111⏎1111 1111", "4111 1111 1111 1111")),
            ):
                self.shows([text.replace("⏎", end)], [f"‹{one_line}›"])

    def test_a_field_over_a_line_end_is_known_on_one_line(self):
        for label, value in (
            *(("phone", "95⏎7941"), ("phone", "601 234⏎567"), ("Birthday", "18⏎ноября 1976 года"), ("Birthday", "18 ноября⏎1976 года")),
            *(("Паспорт", "4536⏎881085"), ("iban", "GB82 WEST 1234⏎5698 7654 32"), ("iban", "GB58 WEST 5952⏎5542 6140 49")),
            *(("home address", "47 Mill⏎Lane, Leeds"), ("contact_person", "Colin⏎van der Marsh")),
        ):
            for source in self.fields(label, value):
                self.shows([source], [f"‹{value.replace('⏎', ' ')}›"])
                rows = "›⏎‹".join(value.split("⏎"))
                self.shows([source], [f"‹{rows}›".replace("⏎", "\n")])

    def test_an_iban_field_broken_near_its_beginning(self):
        for value in ("BY13NBR⏎B3600900000002Z00AB00", "GB82 WE⏎ST 1234 5698 7654 32", "GB82 WEST⏎1234 5698 7654 33", "GB93 W⏎EST 1396 9732 9831 25"):
            for source in self.fields("iban", value):
                got = ask(finder.Finder(StandIn()), source)[0]
                self.assertTrue(all(f"‹{row}›" in got for row in value.split("⏎")), ascii(got))

    def test_a_whole_field_repeats_whatever_ends_its_lines(self):
        for label, rows, others in (
            ("address", ["22 Harbour Road", "Leeds", "United Kingdom"], [*MIXED, *SPACES]),
            ("address", ["22 Harbour Road, Northern Shipping House", "Second Entrance, Fourth Floor, Room 415", "Leeds, United Kingdom"], MIXED),
            ("phone", ["44 910 00 97", "881 799 433", "+375 25 418-27-83"], MIXED),
            ("ФИО", ["барсук ада", "Tom O'Lynx", "Greta Lynx"], MIXED),
        ):
            shown = ["".join(f"‹{row}›{end}" for row, end in zip(rows, (*ends, ""))) for ends in others]
            for one, two in (("\n", "\r\n"), ("\r\n", "\r\n"), (r"\n", r"\r\n")):
                source = {"text": f"{rows[0]}{one}{rows[1]}{two}{rows[2]}", "label": label}
                self.shows([source], [text.replace("› ‹", " ") for text in shown])

    def test_a_range_of_a_repeat_ends_without_its_blanks(self):
        """Whatever sign of Unicode the blank beside the line end is, on either side of it."""
        for label, first, second in (("address", "22 Harbour", "Road"), ("ФИО", "Лось", "Демид"), ("phone", "29 555", "11 22")):
            shown = [f"‹{first}›{before}{end}{after}‹{second}›" for blank in BLANKS for end in ENDS for before, after in ((blank, ""), ("", blank), (blank, blank))]
            self.shows([{"text": f"{first} {second}", "label": label}], shown)

    def test_a_row_of_a_field_ends_without_its_blanks(self):
        for blank, end in product((*BLANKS, *"\x1c\x1d\x1e\x1f"), ENDS):
            for label, first, second in (("address", "22 Harbour Road", "Leeds"), ("ФИО", "Лось Демид", "Рысь Ада"), ("phone", "29 555 11 22", "33 555 11 22")):
                item = {"text": f"{blank}{first}{blank}{end}{blank}{second}{blank}", "label": label}
                shown = f"{blank}‹{first}›{blank}{end}{blank}‹{second}›{blank}"
                self.assertEqual(ask(finder.Finder(StandIn()), item), [shown], ascii(item))

    def test_a_part_of_an_address_is_no_repeat(self):
        for source in self.fields("address", "22 Harbour Road⏎Leeds⏎United Kingdom"):
            self.shows([source], ["Leeds", "22 Harbour Road", "United Kingdom", "22 Harbour Road\nLeeds", "Leeds United Kingdom"])

    def test_a_row_that_is_a_number_is_learned(self):
        """Whatever the label names. A row of words, an expiry or a sum is not."""
        for label, value, *others in (
            *(("phone", "505 141 412⏎600 700 800", "‹505 141 412›", "‹600 700 800›"), ("phone", "251 240⏎29 700 11 22", "‹251 240›")),
            *(("phone", "24.08.42⏎29 700 11 22", "‹24.08.42›"), ("card_number", "3782 822463 10005⏎12/27", "‹3782 822463 10005›", "12/27")),
            ("tax_id", "7707083893⏎ООО Ромашка", "‹7707083893›", "ООО Ромашка", "Ромашка"),
            ("social_security_number", "123-45-6789⏎Ohio", "‹123-45-6789›", "Ohio"),
            ("passport", "C01X00T47⏎Germany", "‹C01X00T47›", "Germany"),
            *(("passport", "4510 123456 issued 2019⏎Minsk", "‹4510 123456›", "issued"), ("birth_date", "12.03.1985 in Minsk⏎Leeds", "‹12.03.1985›")),
            ("account_number", "12345678⏎Barclays 20-00-00", "‹12345678›", "Barclays"),
            ("account_number", "4788 6033 7619⏎Barclays", "‹4788 6033 7619›"),
            ("contact_person", "Лось Лукьян⏎44 604 62 76", "‹44 604 62 76›"),
            ("address", "г. Минск, ул. Кленовая, д. 24⏎25 301 18 85", "‹25 301 18 85›"),
            ("ФИО", "Журавль Артём⏎4584 615918", "‹4584 615918›"),
            ("client_name", "Ada Harrow⏎05.07.1978", "‹05.07.1978›"),
            ("Паспорт", "4536 881085⏎18.01.1957", "‹4536 881085›", "‹18.01.1957›"),
            ("расчетный_счет", "76860411⏎4718 6931 6470 1406", "‹4718 6931 6470 1406›"),
            ("Номер счёта", "Barclays⏎GB82 WEST 1234 5698 7654 33", "‹GB82 WEST 1234 5698 7654 33›"),
            *(("phone", "29 700 11 22⏎Ромашка 4455667", "Ромашка ‹4455667›"), ("address", "22 Harbour Road⏎заказ 12345678", "заказ 12345678")),
            *(("address", "22 Harbour Road⏎150000", "150000", "370000 EUR"), ("ФИО", "Лось Лукьян⏎150000", "150000")),
        ):
            for source in self.fields(label, value):
                self.shows([source], others)

    def test_a_name_row_of_two_words_repeats_as_a_whole(self):
        """With its small letters, single letters and particles; one word of it alone counts by its capital."""
        for value, *others in (
            ("барсук ада⏎Greta Lynx", "‹барсук ада›", "‹барсук  ада›", "барсук", "‹Greta›"),
            *(("Рысь И⏎Tom Webb", "‹Рысь И›", "И"), ("Tom O'Lynx⏎Журавль Ада", "‹Tom O'Lynx›")),
            *(("Anna van der Berg⏎Лось Ада оглы", "‹Anna van der Berg›", "‹Лось Ада оглы›", "van der", "оглы"),),
            ("Лукьян Сыч⏎ведущий бухгалтер", "‹ведущий бухгалтер›", "бухгалтер", "ведущий мастер"),
            ("Лукьян Сыч⏎бухгалтер", "бухгалтер"),
        ):
            for source in self.fields("ФИО", value):
                self.shows([source], others)

    def test_a_name_row_of_another_field_by_a_word_a_model_found(self):
        for label, value, name in (
            *(("Номер телефона", "33 272 53 88⏎{}", "Журавль Вера"), ("card number", "4786 3334 9458 7337⏎{}", "Edith Webb")),
            *(("ИНН", "770708389312⏎{}", "Ковыль Вера"), ("address", "{}⏎22 Harbour Road⏎Leeds", "Edith Webb")),
        ):
            for source in self.fields(label, value.format(name)):
                self.shows([source], [f"‹{name}›"], joins=[name.split()[1]])
                self.shows([source], [f"‹{name}›"], joins=[name])
                self.shows([source], [name, name.split()[0]])  # no model found anything in it
        for source in self.fields("phone", "29 611 22 33⏎после обеда"):
            self.shows([source], ["после обеда"], joins=["Вера"])
        for source in self.fields("Phone", "33 272 53 88⏎anna lee"):
            self.shows([source], ["‹anna lee›"], joins=["lee"])  # small letters are enough inside the field

    def test_a_name_row_by_a_word_found_as_a_name_anywhere_in_the_request(self):
        """In whichever item, and whatever else the word is known as there."""
        for source in self.fields("Phone", "33 272 53 88⏎Ada Lynx"):
            for sources in ([source, "id Lynx today"], ["id Lynx today", source]):
                self.shows(sources, ["‹Ada Lynx›"], names=["Lynx"])
        for source in self.fields("Phone", "33 272 53 88⏎Ada Lynx"):
            for sources in ([source, {"text": "Lynx 5", "label": "address"}], [{"text": "Lynx", "label": "email"}, source]):
                self.shows(sources, ["‹Ada Lynx›"], joins=["Ada"])
        for source in self.fields("Phone", "33 272 53 88⏎Nina lee"):  # `lee` alone is no repeat, but it was found as a name
            for sources in ([source, "id lee today"], ["id lee today", source]):
                self.shows(sources, ["‹Nina lee›"], names=["lee"])

    def test_a_name_that_is_part_of_a_longer_address_counts_as_a_name(self):
        """Whoever found the name, a model or a rule. The models find nothing in the field and in the repeat."""
        blind = ["see Nina lee today", *("29 555 11 22%sNina lee" % View(end).rows for end in ENDS)]
        for source in self.fields("phone", "29 555 11 22⏎Nina lee"):
            for other, found in (
                *(({"text": "lee 5", "label": "address"}, {"names": ["lee"]}), ("to lee 5 today", {"names": ["lee"], "streets": ["lee 5"]})),
                ('fio="lee" 5, Leeds', {"streets": ['lee" 5, Leeds']}),
            ):
                for sources in ([source, other], [other, source]):
                    self.shows(sources, ["‹Nina lee›"], blind=blind, **found)

    def test_what_a_model_finds_in_a_row_is_learned_from_there(self):
        """The others are texts in which the stand-in finds nothing by itself."""
        street, name = "ул. Кирова, д. 12", "Ковалёв"
        blind = [f"see {street} today", f"see {name} today"]
        for source in self.fields("адрес", f"{street}⏎Минск"):
            self.shows([source], [f"‹{street}›"], streets=[street], blind=blind)
        for source in self.fields("phone", f"29 611 22 33⏎{name}"):
            self.shows([source], [f"‹{name}›"], joins=[name], blind=blind)


class Growth(unittest.TestCase):
    """What a text costs grows with the text, whatever was learned and however its lines are written."""

    def seconds(self, work, *given):
        spent = []
        for _ in range(2):
            start = time.perf_counter()
            work(*given)
            spent.append(time.perf_counter() - start)
        return min(spent)

    def test_a_row_is_given_once_however_many_repeats_it_is_in(self):
        def repeats_in(column, learned, row="Лось\n"):
            repeats, field, view = Repeats(), View(row * learned), View(row * column)
            repeats.learn(field, [(0, len(field.rows) - 1, "PERSON")])
            return [place for at in range(0, len(view.rows), 4000) for place in repeats.find(view, at, at + 4000)]

        for learned in (1, 200):
            self.assertLessEqual(len(repeats_in(5000, learned)), 5000 + 5000 * 5 // 4000 + 1)  # and one for each piece
        self.assertLess(self.seconds(repeats_in, 5000, 200), 10 * self.seconds(repeats_in, 5000, 2))
        few, many = (self.seconds(repeats_in, 30_000, learned, "Лось Демид Адамович\n") for learned in (200, 15_000))
        self.assertLess(many, 3 * few)

    def test_the_rules_take_time_as_the_text_is_long(self):
        def read(text):
            for step in steps(View(text)):
                list(step())

        for begin, line, size, times in (
            *(("\U0001f600 ", "тел. 291234567, ", 25_000, 16), ("", "тел. 291234567, ", 12_000, 8), ("", '\\n"', 12_000, 8)),
            *(("", "Имя;Телефон\n", 12_000, 8), ("", "тел. 1\n", 6_000, 8)),
            *(("тел. ", "12 ", 2_000, 16), ("тел. ", "234-56-78 ", 2_000, 16)),
        ):
            with self.subTest(begin=begin, line=line):
                short, long = (begin + line * (length // len(line)) for length in (size, times * size))
                self.assertLess(self.seconds(read, long), 2.2 * times * self.seconds(read, short))


if __name__ == "__main__":
    unittest.main()
