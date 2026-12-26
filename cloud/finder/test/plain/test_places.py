"""Final ranges without a model: what a name and an address take with them, and what they leave."""

import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[2]))
from places import final, join  # noqa: E402
from view import View  # noqa: E402

BREAKS = ("\n", "\r\n", "\t", "\r", "\f", "\u2028", r"\n", r"\r\n", r"\t", r"\r", r"\f", r"\u000a", r"\u2028")


def hidden(text, *found, kind="PERSON"):
    view, names, at = View(text), [], 0
    for value in found:
        at = view.seen.index(value, at)
        names.append((at, at + len(value), kind))
        at += len(value)
    return [text[a:b] for a, b, *_ in (view.place(*place) for place in final(view, names, []))]


class Names(unittest.TestCase):
    def test_a_name_is_widened_to_whole_words(self):
        self.assertEqual(hidden("(Петрова-Лось)", "етрова-Ло"), ["Петрова-Лось"])
        self.assertEqual(hidden("file_Петров_1.pdf", "file_Петров"[5:]), ["Петров"])

    def test_signs_are_no_part_of_a_name(self):
        """The models return them now and then, beside a name and alone."""
        self.assertEqual(hidden("«Гайфуллин» - Зотова.", "«Гайфуллин»", "-", "Зотова."), ["Гайфуллин", "Зотова"])

    def test_initials_go_with_their_name(self):
        for text, name, whole in [
            ("для И. С. Петрова", "Петрова", "И. С. Петрова"),
            ("Петров И.С., директор", "Петров", "Петров И.С."),
            ("Whitlock, G. (sales)", "Whitlock", "Whitlock, G."),
            ("P. S. Кристине", "Кристине", "Кристине"),
        ]:
            self.assertEqual(hidden(text, name), [whole])

    def test_people_in_a_list_stay_apart(self):
        for people in (
            ["И. Иванов", "П. Петров", "С. Сидоров"],
            ["И. И. Иванов", "П. П. Петров"],
            ["J. Smith", "B. Jones", "K. Brown"],
            ["Иванов", "П. Петров"],
            ["Иванов И. И.", "Петров П. П."],
        ):
            surnames = [next(w for w in p.split() if len(w) > 2) for p in people]
            self.assertEqual(hidden(", ".join(people), *surnames), people)
            whole = [value.rstrip(".") for value in hidden(", ".join(people), *people)]
            self.assertEqual(whole, [person.rstrip(".") for person in people])
        self.assertEqual(hidden("Иванов\tП. Петров", "Иванов", "Петров"), ["Иванов", "П. Петров"])
        for people in (["Иванов И. И.", "Петров П. П.", "Сидоров С. С."], ["Whitlock, G.", "Drummond, K.", "Sallow, R."]):
            surnames = [re.match(r"\w+", person)[0] for person in people]
            for between in ("\n", "\r\n", "\t", r"\n", r"\r\n", r"\t", "\u2028", "\f"):
                self.assertEqual(hidden(between.join(people), *surnames), people, ascii(between))
        self.assertEqual(hidden("И. Иванов П. Петров", "Иванов", "Петров"), ["И. Иванов", "П. Петров"])

    def test_a_break_of_a_row_ends_a_name_and_an_address(self):
        """As itself and as an escape: one a row, whatever the models gave."""
        streets = ["ул. Сурганова, д. 5, кв. 7", "ул. Кирова, д. 12, кв. 3", "14 Mill Lane, Flat 7"]
        for sign in BREAKS:
            for rows, words, kind in (
                (["Ковалёв Артём", "Лисицкая Марина", "Anna Weber"], r"\w+", "PERSON"),
                (streets, r"ул\. \w+|\d+|Mill|Lane", "ADDRESS"),
            ):
                text = sign.join(rows)
                view = View(text)
                tokens = join(view.rows, [(*m.span(), kind) for m in re.finditer(words, view.rows)])
                self.assertEqual([text[a:b] for a, b, *_ in (view.place(*p) for p in final(view, tokens, []))], rows, ascii(sign))
            for text, street in [
                ("ул. Лесная, д. 5{}150000 руб. оплачено", "ул. Лесная, д. 5"),
                ("ул. Лесная, д. 5,{}Минск, 150000", "ул. Лесная, д. 5"),
                ("Итого 150000{}Минск, ул. Лесная, 5", "ул. Лесная, 5"),
                ("Итого 150000,{}ул. Лесная, 5", "ул. Лесная, 5"),
                ("ул. Лесная, 5{}кв. 12 продана", "ул. Лесная, 5"),
                ("ул. Лесная, 5, кв.{}12 продано", "ул. Лесная, 5"),
                ("14 Mill Lane{}Leeds LS1 4AP", "14 Mill Lane"),
            ]:
                self.assertEqual(hidden(text.format(sign), street, kind="ADDRESS"), [street], ascii((text, sign)))


class Addresses(unittest.TestCase):
    def test_completion_at_the_edges_of_model_pieces(self):
        for text, pieces in [
            ("Flat 4/6, 42 Flint Rd", ["42 Flint Rd"]),
            ("Unit 9A, 81 Ash Walk", ["81 Ash Walk"]),
            ("Studio 8, 24 Pine Mews", ["24 Pine Mews"]),
            ("Room 21, 61 Cotton Lane", ["61 Cotton Lane"]),
            ("Suite #7, 14B Cliff St", ["14B Cliff St"]),
            ("Apt. 5C, 41 Clay St", ["41 Clay St"]),
            ("Apartment 7C, 43 Mint Ave", ["7C, 43 Mint Ave"]),
            ("42 Flint Rd, Salem, OR 97301-2004", ["42 Flint Rd, Salem, OR"]),
            ("82 Ash Way, Buffalo, New York 14202", ["82 Ash Way, Buffalo"]),
            ("12 Holly Ln, Reno, NV 89501-3028", ["12 Holly Ln, Reno, NV 89501"]),
            ("45 Cotton Rd, York YO1 8AB", ["45 Cotton Rd, York YO1"]),
            ("15 Fern Walk, Bath ba1 6rg", ["15 Fern Walk"]),
            ("12 Stone St, Exeter eX48Hu", ["12 Stone St, Exeter"]),
            ("Orlov Ave 51, bldg. 7, apt. 43", ["Orlov Ave 51", "7, apt. 43"]),
            ("Ozernaya St 12, kv. 33", ["Ozernaya St 12", "33"]),
            ("ул. Еловая, д. 4, каб. 23Б", ["ул. Еловая, д. 4"]),
            ("ул. Заречная, д. 8, комн. №12", ["ул. Заречная, д. 8"]),
            ("ул. Летняя, д. 7, кабинет 18", ["ул. Летняя, д. 7, кабинет"]),
            ("Липовый б-р, 4", ["б-р, 4"]),
            ("2-й Верхне-Лесной пер., д. 27", ["д. 27"]),
        ]:
            with self.subTest(text=text):
                self.assertEqual(hidden(text, *pieces, kind="ADDRESS"), [text])
        for sign in BREAKS:
            self.assertEqual(hidden(f"Room 8,{sign}42 Flint Rd{sign}OR 97301", "42 Flint Rd", kind="ADDRESS"), ["42 Flint Rd"])
        for end in ("York 12500", "York 12500 items", "New York 12500", "fee 12000", "York, in 12500 units"):
            self.assertEqual(hidden(f"Order 6, 42 Flint Rd, {end}", "42 Flint Rd", kind="ADDRESS"), ["42 Flint Rd"])
        self.assertEqual(hidden("ул. Еловая, д. 4, каб. 7, 150000 руб.", "ул. Еловая, д. 4", kind="ADDRESS"), ["ул. Еловая, д. 4, каб. 7"])

    def test_pieces_become_the_whole_address(self):
        for text, pieces, whole in [
            ("Живёт: ул. Лесная, д. 5, кв. 12.", ["Лесная", "5"], "Лесная, д. 5, кв. 12"),
            ("ул. Лесная, 5/2, корп. 3", ["ул. Лесная", "5/2"], "ул. Лесная, 5/2, корп. 3"),
            ("220030, г. Минск, ул. Лесная, 5", ["ул. Лесная, 5"], "220030, г. Минск, ул. Лесная, 5"),
            ("ул. Лесная, 5, Минск, 220030", ["ул. Лесная, 5"], "ул. Лесная, 5, Минск, 220030"),
            ("at 14 Mill Lane, Leeds LS1 4AP, UK", ["14 Mill Lane"], "14 Mill Lane, Leeds LS1 4AP"),
            ("at 14 Mill Lane, Dover, DE 19901.", ["14 Mill Lane"], "14 Mill Lane, Dover, DE 19901"),
        ]:
            self.assertEqual(hidden(text, *pieces, kind="ADDRESS"), [whole])
        self.assertEqual(hidden("220030, Минск\nул. Лесная, 5", "ул. Лесная, 5", kind="ADDRESS"), ["ул. Лесная, 5"])

    def test_a_city_or_a_number_alone_stays(self):
        for text in ("Минск", "Leeds", "220030", "Заказ 220030 на 15 000"):
            self.assertEqual(hidden(text, text.split()[-1], kind="ADDRESS"), [])

    def test_a_number_of_six_digits_far_from_an_address_stays(self):
        self.assertEqual(hidden("ул. Лесная, 5; заказ 220030", "ул. Лесная, 5", kind="ADDRESS"), ["ул. Лесная, 5"])


if __name__ == "__main__":
    unittest.main()
