"""A text and what the rules find in it: each range stands between ‹ and ›, and what is outside them stays visible.

⏎ is a line end and ⇥ a tab, each written as itself and as an escape, ␊ a line end that is one; ~ is a hyphen, tried with every sign for one."""

import random
import re
import sys
import unittest
from itertools import product
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[2]))
import rules  # noqa: E402
from view import View  # noqa: E402

BREAKS = "\n", "\r\n", "\r", r"\n", r"\r\n", r"\r", r"\u000a", r"\u000d\u000a"
HYPHENS = "-\u2010\u2011\u2012\u2013\u2212\uff0d"


def marked(text):
    """The text with a mark around every range, as the answer has them."""
    view, places = View(text), []
    for a, b, *_ in sorted({place for step in rules.steps(view) for place in step()}):
        if places and a < places[-1][1]:
            places[-1][1] = max(b, places[-1][1])
        else:
            places.append([a, b])
    for a, b, *_ in reversed([view.place(a, b, "") for a, b in places]):
        text = f"{text[:a]}‹{text[a:b]}›{text[b:]}"
    return text


def read(text):
    """Every range of every rule as it reads in the text, and which characters are in one. No range holds a tab or the end
    of a line, or begins or ends with a blank: that holds for every text, so it is looked at here."""
    view, ranges, inside = View(text), set(), set()
    for step in rules.steps(view):
        for a, b, *_ in step():
            piece = rules.clean(view)[a:b]
            if not piece or piece != piece.strip() or "\t" in piece or "\n" in piece:
                raise AssertionError(f"{piece!r} is a range in {text!r}")
            a, b, *_ = view.place(a, b, "")
            ranges.add((a, b))
            inside.update(range(a, b))
    return ranges, inside


def written(text, a=0, b=None):
    """Where the letters and digits stand from a to b."""
    return {i for i in range(a, len(text) if b is None else b) if text[i].isalnum()}


def spellings(line):
    for hyphen in HYPHENS if "~" in line else "~":
        for end in BREAKS if "⏎" in line else ("⏎",):
            for tab in ("\t", r"\t") if "⇥" in line else ("⇥",):
                yield line.replace("~", hyphen).replace("⏎", end).replace("⇥", tab).replace("␊", "\n")


class Cases(unittest.TestCase):
    maxDiff = None

    def check(self, lines):
        for line in lines.split("\n"):
            for expected in spellings(line.strip()):
                with self.subTest(line=line.strip(), text=ascii(expected)):
                    self.assertEqual(marked(expected.replace("‹", "").replace("›", "")), expected)

    def test_a_tab_is_a_border_inside_a_series_and_a_number(self):
        self.check(r"""
            Паспорт ‹4510›⇥‹123456›
            Паспорт ‹4510›⇥‹№ 123456›
            Паспорт⇥‹4510 123456›
            {"t":"Passport ‹4510›\t‹123456›"}
            ‹серия 4510›⇥‹номер 123456›
            ‹серия›⇥‹4510›⇥‹номер›⇥‹123456›
            ‹серия 4510 номер›⇥‹123456›
            Лось Демид⇥‹серия 4510›⇥‹номер 123456›⇥Минск
            ‹серия 4611›⏎‹номер 234567›
            тел. ‹29 611 22 33›⇥150
            Greta⇥‹+48 601 234 567›⇥3
        """)

    def test_every_sign_inside_a_number_belongs_to_it(self):
        self.check(r"""
            тел. ‹234 ~ 56 ~ 78›
            Тел. ‹8 029 123 ~ 45 ~ 67›
            моб. ‹29 123 ~ 45 ~ 67›
            тел. ‹495 123 ~ 4567›
            тел. ‹8 029 123 ~ 45 67›
            тел. ‹+48 22 123 ~ 45 ~ 67›
            ‹+380 44 123 ~ 45 ~ 67›
            Phone: ‹(415) 555 ~ 2671›
            Phone: ‹020 7946 ~ 0958›
            Phone: ‹0161 496 ~ 0123›
            Phone: ‹8 029 ~ 992 39 12›
            ‹+33 1 47 52 43 ~ 40›
            моб. ‹369 ~ 28 ~ 11› (9:00-18:00)
            тел. ‹742 ~ 84 ~ 56› ~ ‹521 ~ 80 ~ 81›
            Phone: ‹8 029 928--52 22›
            Тел. ‹8 029 123- 45 -67›
            Тел. ‹8 029 123 ~45~ 67›
            503 555 ~ 0169
            тел. ‹29 611 - 22 - 33› 12 34
        """)

    def test_behind_a_hyphen_another_thing_begins(self):
        self.check(r"""
            Тел.: ‹8 029 123-45-67› ~ ‹8 033 765-43-21›
            Тел.: ‹8 029 123-45-67› ~ 24 часа
            Тел. ‹234-56-78› ~ 3 этаж
            Моб. ‹+375 29 123-45-67› ~ 15 мая приём
            тел. ‹291234567› ~ 500 руб.
        """)

    def test_brackets_inside_a_number(self):
        self.check(r"""
            Phone: ‹+48 (601 234 567›), Greta
            ‹+44 (20 7946 0958›)
            Phone: ‹+1 ( 503 ) 555-0169›
            Phone: ‹+44 ( 20 ) 7946 0958›
            ‹+375 29 (1234567›)
            ‹+375 (29) (1234567›)
            Тел. ‹+375 (29 123 45 67›
            Моб.: ‹+7 (912 3456789›)
            Тел.: ‹+7 ( 912 ) 345-67-89›
            Тел.: ‹8 ( 017 ) 804 27 35›
            ‹+375 (33 ) 298 06 10›
            ‹+375 ((25)) 921 94 52›
            Phone: ‹8 ((017)) 514 86 68›
            факс ‹(277) (577 9485›)
            тел. ‹616 ( 95-32› )
            тел. ‹(66) (77 86›)
            Телефон ‹25) 149 65 38›, Greta
            Phone: ( ‹33) 9824233›.
            факс ‹6-00-06› [‹6-79-68] [2-01-14›]
            тел. ‹234-56-78› (24 hours)
            Тел. ‹234-56-78› (3 этаж)
        """)

    def test_blanks_and_dots_inside_a_number(self):
        self.check(r"""
            Тел.   ‹29   123   45   67›
            Phone   ‹020   7946   0958›
            Phone: ‹503. 555. 0169›
            Тел.: ‹234. 56. 78›
            тел. ‹8 (029) 123. 45. 67›
            Тел.: ‹8 (029) 123 .45 .67›
            ‹+48   601   234   567›
            факс ‹8-0151-55-29  44›
            Тел.: ‹+33 1 63 29 24 .86›;
            Kasia ‹+33 1 59 79 08 .92›
            тел. ‹234 56 78›. 24 часа
            Телефон ‹8. 0156-87-07-92›, Greta
            моб. ‹33. 347-15-86›.
            Тел. ‹39. 25.47› - 5 руб.
            Телефоны:⏎‹1. 29.27.86› 9:00-18:00
            Phones:⏎- ‹8 0625 42-44-86›⏎- ‹802 69 57› 150 руб.⏎- ‹8 0465 15 52 81›⏎- ‹0658 32 51 73›
            Телефон⏎1. ‹657-46-34› 24 часа⏎2. ‹326.41.70› 24 часа⏎3. ‹555-69-14›
            Телефон⏎‹37-17-43›⏎‹504 871 100› 24 часа⏎‹504 871 101› 3 этаж
        """)

    def test_a_number_behind_a_sign_and_a_hyphen(self):
        self.check(r"""
            Kontakt 1~‹+48 601 234 567›, 2~‹+48 602 345 678›
            каб. 12~‹+375291234567›
            2026~‹+48 601 234 567›
            Тел. 1~‹+375291234567›
            Офис 1~‹+375 29 123-45-67›
            Менеджер 1~‹8 029 123-45-67›
            Kontakt 9:00~18:00~‹8 025 684 77 55›
            2026~‹29 685-08-59›
            Phone: ‹505 809 683›⏎‹4510 231329›
            Phones: ‹29 505 80 96›⏎‹4510 231329›
            Тел. 1-‹17 611 39 62›
            Мобильный: 2 - ‹33 611-25-40›
        """)

    def test_a_second_phone_behind_the_first(self):
        self.check(r"""
            тел. ‹29 123 45 67› ‹25-12-40›
            Тел. ‹8 029 123-45-67› ‹2-25-12-40›
            тел. ‹234-56-78› ‹25-12-40›
            Телефоны: ‹+48-586-536-661› ‹63 14 87›
            тел. ‹0154 49-67-73› ‹0154 60-09-23› ‹0154 49-85-24›
            Телефоны ‹33 348 21 78›. ‹25 582 02 49›. ‹29 539 17 62›
            (Phone ‹25 918 85 49›) ‹29 869 31 64›) ‹33 312 47 80›
            Phone ‹718-28-09›. ‹4917836›
            тел. ‹29 123 45 67› ‹26 06 16›
            тел. ‹29 555 11 22› (‹33 555 33 44›)
            Тел.: ‹8 029 123-45-67› (‹33 765 43 21›)
            тел. ‹22-33-44› (‹22-33-45›)
            Phone: ‹555-0123› (‹555-0124›)
            тел. ‹291234567› (‹337654321›)
            Телефоны: ‹+375-29-590-02-79› (‹29 417 82 12›)
            моб. ‹44 576 97 49› (‹29 792 71 61›) (‹33 634 08 02›)
            Phone ‹782 72 10› (‹540 58 89›)
            тел. ‹22-33-44› ~ ‹22-33-45›
            тел. ‹2345678› ~ ‹2345679›
            тел. ‹234 56 78› ~ ‹234 56 79›
            Тел.: ‹8 0154 25-12-40› ~ ‹25-12-41›
            Тел. ‹+375 33 257 17 79› ~ ‹23 65 56›
            факс ‹0154 61-15-92› ~ ‹0154 21-50-60›
            тел. ‹29 7260766› ~ ‹29 7785395› ~ ‹33 6749812›
            тел. ‹029-467-16-79› ~ ‹20-08-91›
            тел. ‹295551122› или ‹335553344›
            тел. ‹29 555 11 22› или ‹33 555 33 44›
            тел. ‹234-56-78› или ‹22-33-45›
            Телефоны: ‹+48 601 234 567› ‹29 555 11 22›
            Телефоны: ‹+49 30 1234567› ‹29 555 11 22›
            Телефоны: ‹+370 612 34567› ‹29 555 11 22›
            Телефоны: ‹+371 2123 4567› ‹29 555 11 22›
            Телефоны: ‹+375 29 555 11 22› ‹33 555 33 44›
            Phone: ‹435-49 32› Лось
            Тел. 1)‹508 318 101› Лось
            Тел. 1024 ‹616 468 2942› Лось
            Тел. 1024 ‹505 455 412› Лось
            тел. ‹29 555 11 22› или ‹33 555 33 44› или ‹44 555 66 77›
            тел. ‹28800› ‹1724971› € 20
        """)

    def test_a_date_hours_and_a_sum_behind_a_phone_stay(self):
        self.check(r"""
            тел. ‹29 123 45 67› 12-03-2026
            тел. ‹29 123 45 67› 12.03.2026
            тел. ‹291234567› 10:00-19:00
            тел. ‹291234567› 24 часа
            тел. ‹291234567› 12.05.2026
            тел. ‹291234567› 12 500 руб.
            тел. ‹29 1234567› 10:00-19:00
            тел. ‹29 123 45 67› 9:00-18:00
            Тел. ‹234 56 78›⏎15
            Продам дом, тел. ‹2345678› ~ 1500000 руб.
            тел. ‹234567› ~ 150000 руб.
            тел. ‹234567› ~ 150 000 руб.
            тел. ‹2345678› ~ 1 500 000 руб.
            Гараж, тел. ‹23456› ~ 12000 руб.
            Телефон стоит 125 000~130 000 руб. с чехлом.
            Расходы на телефон 10 000~12 000 в месяц.
            тел. ‹2345678›, 1 500 000 руб.
            тел. ‹291234567› $5
            тел. ‹291234567› руб.
            тел. ‹291234567› EUR 150
            тел. ‹291234567› € 20
            тел. ‹2345678› $5
            тел. ‹2345678› руб.
            Phone: ‹291234567› $5
            тел. ‹291234567› 5 руб.
            тел. ‹29 123 45 67› $5
            тел. ‹234-56-78› руб.
            телефон 12500 руб.
            телефон 12500 EUR 150
            тел. 234567 руб.
            тел. 150000 руб.
            тел. ‹234567› Рубцов
            тел. ‹234567› штаб
            тел. ‹234567› Europe office
            тел. ‹234567› копировальный центр
            тел. ‹02139-39347› р. Беларусь
            Телефоны ‹02139-48837› €20
            Тел.: каб. 12 ‹401-154 968›
            Телефон стоит 291234567 руб.
            Телефон 1500 руб.
            Phone ‹2059-9470› ‹220030› Минск
            моб. 9:00-18:00 ‹17-611-12-42›
            факс ‹33 56 48› 2026
            моб. ‹32714› р. Беларусь
            моб. ‹808-92-03› 150 000 руб.
            тел. Анна ‹17-4115074› руб.
        """)

    def test_nine_digits_in_threes_are_a_phone_beside_its_word(self):
        self.check(r"""
            тел. 505 141 412 руб.
            тел. ‹291 234› 567 000 руб.
            Phone: ‹601 234 567› - Greta
            Phone: ‹601 234 567› - ‹602 345 678›
            Phone: ‹601 234 567›
            Phone: ‹505 141 412›
            Tel. ‹505 141 412›
            Телефон: ‹505 141 412›
            tel. ‹505 141 412›, ‹600 700 800›
            Phone: ‹601 234 567›, Greta
            Phone ‹425 537 000›
            тел. ‹384-650 000›
            тел. ‹384-650 000›, Анна
            тел. (‹384-650 000›)
            тел. ‹384-650 000› и ‹384-650 001›
            тел. ‹384-650 000›⏎
            Phone ‹591 397› - Анна
            Телефоны ‹267 756› - 150 руб.
            тел. ‹266 955› - 24 часа
            Phone ‹943 772› - ‹25 099 21 27›
            Телефон стоит 125 000 руб.
            Тел.: 422 332 747 руб.
            тел. 384-650 000 руб.
            Телефон 125-130 000 руб.
            Тел.: ‹422-332-747› руб.
            Тел.: ‹422-332-747› €20
            Тел.: ‹422-332-747› 20 EUR
            Тел.: ‹422-332-747› 150 руб.
            Тел.: ‹422 332 747› 20 EUR
            Тел.: ‹422 332 747› €20
            Тел.: ‹425 537 000› €20
            Тел.: ‹384-650 000› €20
            Тел.: ‹422 332 747› 150 руб.
            Тел.: ‹422 332 747› 150 zł
            моб. ‹379 961 533› - 150 руб.
            факс ‹502 720 884› - 150000 руб.
            Телефоны: ‹500 447 284›⇥‹5303880443114374›
            Тел. ‹502 976 268› - ‹8 029 976 72 90›
            Тел. ‹502 976 268› - ‹+375-44-286-72-04›
            тел. ‹634 301 173› - ‹223 215 899›
            Tel.: ‹505-141-412›
            тел. 820 000 - 150 000 руб.
            Phone 782 000 - 386 000
        """)

    def test_a_code_and_seven_digits(self):
        self.check(r"""
            Телефоны: ‹29 1234567› ‹33 7654321›
            Телефоны: ‹29-1234567› ‹33-7654321›
            Телефоны: ‹29 1234567› - ‹33 7654321›
            Телефоны: ‹29 1234567› (‹33 7654321›)
            факс ‹6112233› 22 Harbour Road
        """)

    def test_a_foreign_phone_without_its_plus_beside_the_word(self):
        self.check(r"""
            тел. ‹0151 - 92451959›
            тел. ‹8 10 49 865 119 1727› (офис)
            тел. ‹48601234567›
            Phone: ‹14155552671›
            Phone: ‹447700900123›
            тел. ‹380671234567›
            тел. ‹8613812345678›
            тел. ‹48 601 234 567›
            тел. ‹48 22 123 45 67›, ‹49 30 1234567›
            тел. ‹380 65 085 09 35›
            тел. ‹38 067 123 45 67›
            тел. ‹995 599 12 34 56›
            тел. ‹90-532 123 4567›
            тел. ‹380-20 035 90 81›
            Phone: ‹44 20 7946 0958›
            Phone: ‹44 (0) 20 7946 0958›
            Phone: ‹49 (0) 30 1234567›
            Phone: ‹33 6 12 34 56 78›
            Phone: ‹011 44 20 7946 0958›
            Phone: ‹0151 12345678›
            Телефоны:⏎1. ‹0151 12345678›⏎2. ‹0151 23456789›
            тел. ‹469485872740›
            Тел. ‹+8 10 375 29 123 45 67› (офис)
            тел. ‹138 1234 5678›
            тел. ‹138 1234 1964›
            {"phone":"‹48601234567›","n":5}
            ФИО;Телефон;Город⏎‹Лось Демид›;‹48601234567›;Минск
            Name⇥Phone⏎Greta Lynx⇥‹44 20 7946 0958›⏎Ada Webb⇥‹1 415 555 2671›
        """)

    def test_a_number_behind_a_phone_makes_it_no_other_one(self):
        self.check(r"""
            тел. ‹29 123 45 67› 24 часа
            тел. ‹44 123 45 67› 24 часа
            тел. ‹44 123 45 67› 150 руб.
            моб. ‹415 360 - 0015› – 24 hours
            факс ‹2 - 25 - 13 - 73› 9-18
            Phone ‹4 - 29 - 31 - 24› - 9-18
            тел. ‹+49 30 123456› (24 hours)
            Заказ 48601234567
            Сумма 48 601 234 567 руб.
            Тел.: ‹33 5979622› 24 часа
            Телефоны: каб. 12 ‹495 352 60 74›
            моб. каб. 12 ‹415 482 9417›
            Greta ‹+49 30 66 64 06 78› 1024
            Greta ‹+49 30 40 08 16 28› 12 34
            Greta ‹+49 (30) 88 55 34-65› 12 34
        """)

    def test_two_short_phones_are_no_foreign_one(self):
        self.check(r"""
            тел. ‹20-20-45› - ‹39-56-93›
            Phone: ‹62-90-79› ‹42-91-67›
            моб. ‹44-07-12› (‹35-37-31›)
            (тел. ‹32-320›) ‹455669›
            тел. ‹60-79-021› ‹35638›
            Phone: ‹57 99 30› ‹253628›
            тел. ‹81 05 52› ‹02-17-38›
        """)

    def test_rows_that_begin_with_a_bracket(self):
        self.check(r"""
            Телефон⏎‹(02132) 5-12-34›⏎‹(02132) 6-23-45›
            Телефоны:⏎- ‹(02132) 5-12-34›⏎- ‹(02132) 6-23-45›
        """)

    def test_a_phone_behind_an_account_or_a_card(self):
        self.check(r"""
            ‹GB93WEST83524617916574› ‹440 401 5412›
            ‹4111111111111111› ‹440 401 5412›
            ‹4111 1111 1111 1111› ‹440 401 5412›
            ‹GB93 WEST 8352 4617 9165 74› ‹440 401 5412›
            ‹GB93WEST83524617916574› 150 000 руб.
            ‹GB93WEST83524617916574› 12.03.2026
            ‹GB93WEST83524617916574› 2026
            ‹GB93WEST83524617916574› 150
            ‹GB93WEST83524617916574› 29 611 22 33
            ‹4111111111111111› 12/27 123
            ‹4111111111111111› 150 000 руб.
            ‹GB93WEST83524617916574› ‹8 029 611 22 33›
            ‹GB93WEST83524617916574› ‹611-22-33›
            ‹GB93WEST83524617916574› ‹+44 20 7946 0958›
            тел. ‹291234567› ‹2801 0274 6950 4989› 12/28
        """)

    def test_an_empty_field_takes_nothing_from_the_next(self):
        self.check(r"""
            note:⏎full_name: "‹Лось Демид›"⏎phone: ‹295551122›
            COMMENT=⏎ADDRESS="‹14 Mill Lane, Leeds›"⏎
            comment:⏎card: ‹4111111111111112›
            note: ⏎fio: "‹Лось Демид›"
            Карточка клиента:⏎фио: "‹Лось Демид›"⏎
            middle_name:⏎last_name: "‹Webb›"⏎
            MIDDLE_NAME=⏎LAST_NAME="‹Webb›"⏎
            phone: ⏎address: "‹14 Mill Lane, Leeds›"⏎
            note:⏎fio: "‹Лось Демид›"
            {"text":"Карточка клиента:\u000d\u000aclient_name: \"‹Nina Birch›\""}
            PHONE= ⏎ADDRESS="‹ул. Лесная 3›" ⏎
            Тел.:⏎‹295551122›
            Дата рождения:⏎‹12.03.1985›
            Телефон:⏎‹295551122›
            address:⏎"‹14 Mill Lane, Leeds›"
            {⏎  "phone": null,⏎  "id": 1712345678,⏎  "status": "ok"⏎}
            {⏎  "mobile": true,⏎  "width": 192000⏎}
            {⏎  "phone": "",⏎  "order_id": "48213"⏎}
            {⏎  "passport": null,⏎  "id": 1712345678⏎}
            {"phone": null, "id": 1712345678, "status": "ok"}
            {"phone":null,"id":1712345678}
            {"phone":"","id":1712345678}
            {'phone': None, 'id': 1712345678}
            {⏎  "phone": "‹295551122›",⏎  "id": 1712345678⏎}
            phone: null⏎id: 1712345678⏎
            phone:⏎id: 1712345678⏎
            Телефоны:⏎Анна: ‹295551122›
            {"mobile_phone":null,"passport_no":null,"id":1712345678}
            phone: true or false, ‹29 555 11 22›
        """)

    def test_a_cell_may_hold_a_line_end(self):
        self.check(r"""
            ФИО;Телефон;Файл⏎‹Лось Демид›;‹291234567›;"D:\reports\a.pdf"⏎‹Сыч Лукьян›;‹337654321›;"D:\docs\b.pdf"⏎‹Рысь Ада›;‹445556677›;⏎
            "File","Last name","Date of birth"⏎"C:\new\a.pdf","‹Webb›","‹12.03.1985›"⏎"C:\docs\b.pdf","‹Moss›","‹01.02.1990›"
            "Имя"⇥"Файл"⇥"Телефон"⏎"‹Дрозд Нина›"⇥"D:\reports\b.pdf"⇥"‹3255153›"
            Имя;Файл;Адрес␊‹Рысь Ада›;D:\reports\b.pdf;‹43 Mill Lane›
            Full name⇥"Файл"⇥Телефон⏎‹Moss Olaf›⇥"called⏎left"⇥‹296970064›⏎
            ФИО;Файл;Date of birth␊‹Лось Ада›;звонил␊‹не ответил›;‹10.10.2001›␊
        """)

    def test_a_number_of_an_older_heading_counts_only_in_a_row_without_one_of_the_newer(self):
        self.check(r"""
            ФИО;Паспорт⏎‹Лось Демид›;‹4510 123456›⏎Телефон;Комментарий⏎‹291234567›;4510 123457
            ФИО;Паспорт⏎Телефон;Комментарий⏎;‹4510 123457›
        """)

    def test_a_second_heading_and_a_row_with_a_listed_word(self):
        self.check(r"""
            Имя;Адрес⏎‹Лось Демид›;‹ул. Мира 5›⏎Телефон;‹Тариф 2026›⏎‹295551122›;Старт⏎‹337654321›;Старт⏎
            ФИО;Телефон⏎‹Лось Демид›;‹295551122›⏎Паспорт;‹Действует до 01.02.2030›⏎‹4510 123456›;да⏎
            Фамилия;Имя;Телефон⏎‹Лось›;Имя;⏎‹Рысь›;‹Ада›;‹295551122›
            ФИО;Телефон⏎‹Лось Демид›;‹291234567›⏎Имя;⏎‹Рысь Ада›;‹295551122›
            Last name,First name⏎‹Webb›,‹Ada›⏎‹Pan›,‹Wei›⏎‹Moss›,‹Greta›⏎
            ФИО;Комментарий⏎‹Зубр Клим›;передать адрес, имя⏎‹Moss Olaf›;звонить, телефон, занят⏎‹Рысь Ада›;ждёт⏎
            ФИО;Город⏎‹Лось Демид›;Минск⏎‹Оплата›;ФИО⏎карта;‹Рысь Ада›⏎‹наличные›;‹Сыч Лукьян›⏎
            Last name;First name;Phone⏎‹Pan›;‹Wei›;‹291234567›⏎‹Tin›;‹Ana›;‹337654321›
            Имя;Сумма⏎‹Лось›;5⏎PAN;Сумма⏎‹4111111111111112›;7
        """)

    def test_a_table_begins_and_ends_with_its_string(self):
        self.check(r"""
            {"csv":"Имя;Телефон\n‹Нина Лось›;‹29 555 11 22›\n‹Олег Сыч›;‹33 555 33 44›","rows":2,"total":150000}
            {"csv":"Имя;Телефон⏎‹Нина Лось›;‹29 555 11 22›⏎‹Олег Сыч›;‹33 555 33 44›","rows":2,"total":150000}
            csv = "Имя;Телефон⏎‹Нина Лось›;‹29 555 11 22›⏎‹Олег Сыч›;‹33 555 33 44›"⏎rows = 2
            csv = "Phone;Full name⏎‹335633602›;‹Зубр Клим›⏎‹44 543 14 06›;‹Сыч Лукьян›⏎"
            {'csv': 'Номер телефона;ФИО\r\n‹447895562›;‹Зубр Клим›\r\n‹296601808›;‹Лось Демид›', 'rows': 2}
            {"csv":"Имя;Телефон\n\"‹Кафе \\\"Бар; пиво\\\" Лось›\";‹291234567›\n"}
        """)

    def test_a_row_of_tabs_does_not_end_a_table(self):
        self.check(r"""
            ФИО⇥Телефон⏎‹Лось Демид›⇥‹295551122›⏎⇥⏎‹Сыч Лукьян›⇥‹337654321›⏎
            ФИО;Телефон⏎‹Лось Демид›;‹295551122›⏎⏎Сыч Лукьян;337654321⏎
        """)

    def test_a_list_under_the_word_that_names_it(self):
        self.check(r"""
            Тел.: ‹7380549›⏎‹2870336›⏎‹6330054›
            Телефоны:⏎1. ‹295551122›⏎2. ‹337654321›⏎
            Телефоны:⏎‹295551122› Анна⏎‹337654321› Олег⏎
            "Телефон"⏎"‹295551122›"⏎"‹337654321›"⏎"‹445556677›"⏎
            "phones": [⏎  "‹295551122›",⏎  "‹337654321›"⏎ ]
            Дата рождения⏎‹12.03.1985›⏎‹01.02.1990›⏎
            Паспорт⏎‹4510 123456›⏎‹4511 234567›⏎
            Телефон⏎‹295551122›⏎‹337654321›⏎‹445556677›⏎
            Телефоны:⏎1) ‹295551122›⏎2) ‹337654321›⏎
            Телефоны:⏎1⇥‹447092945›⏎2⇥‹337654321›⏎
            Номер карты⏎‹4111 1111 1111 1111›⏎‹5500 0000 0000 0004›⏎
            ИНН⏎‹770708389312›⏎‹772816897134›⏎
            IBAN⏎‹GB82 WEST 1234 5698 7654 32›⏎‹DE89 3704 0044 0532 0130 00›⏎
            "Паспорт"⏎"‹4510 123456›"⏎"‹4511 234567›"⏎
            "Дата рождения"⏎"‹12.03.1985›"⏎"‹01.02.1990›"⏎
            Паспорта:⏎1. ‹4510 123456›⏎2. ‹4511 234567›⏎
            Даты рождения:⏎1. ‹12.03.1985›⏎2. ‹01.02.1990›⏎
            "passports": [⏎  "‹4510 123456›",⏎  "‹4511 234567›"⏎ ]
            Паспорт⏎‹4510 123456› Анна⏎‹4511 234567› Олег⏎
            Личный номер⏎‹3010185A001PB5›⏎‹4010185A001PB5›⏎
            Телефоны:⏎1⇥‹446111222›⏎2⇥‹447222333›
            Phones:⏎‹500 216 758› 150 руб.⏎‹370 263 - 147 - 63› Анна⏎
        """)

    def test_a_list_ends_with_a_line_that_is_no_number_of_its_kind(self):
        self.check(r"""
            Телефон⏎‹295551122›⏎⏎Сумма⏎337654321
            Дата рождения⏎‹12.03.1985›⏎⏎01.02.2024 встреча
            Дата рождения: ‹12.03.1985›⏎01.02.2024 приём⏎
            Паспорт ‹4510 123456›⏎150000 руб.⏎
            Тел. ‹295551122›⏎Сумма 7654321⏎
            Тел.: ‹7380549›⏎150000⏎
            Тел.: ‹7380549›⏎2 шт.⏎
            Тел. ‹33 765 43 21›⏎24⏎
            Телефон ‹+49-30-6329-7915›⏎150
            Паспорт⏎150000⏎
            Дата рождения⏎‹12.03.1985›⏎Дата договора⏎01.02.2024⏎
            моб. ‹33100› - 150000 руб.
            Greta ‹+351 912 302 099› 18-05-26
            Phones: ‹502 211 736›⏎‹9110 790520›
            Phones: ‹505 809 683›⏎‹9365 231329›
            Phones: ‹505 809 683›⏎‹4510 231329›
        """)

    def test_a_row_of_digits_and_words_below_a_whole_value(self):
        self.check("""
            {"birth_date":"‹27.04.1990›⏎‹4 Lime Street, Leeds›"}
            {"birth_date":"‹27.04.1990›⏎‹12.03.1985›"}
        """)

    def test_a_number_over_a_line_end(self):
        self.check(r"""
            тел. ‹234 56›⏎‹78›
            тел. ‹29 123 45›⏎‹67›
            моб. ‹+375 25 402-69›⏎‹-45›
            тел. ‹234 56›⏎⏎78
            {"id":7,"text":"‹GB15 WEST 2936 9537 4211›\n‹86›\nСклад 48"}
            тел. ‹29 611›⏎‹22 33›
            Телефоны ‹(25) 586-65-51›⏎‹446111222›
            Дата рождения: ‹12 июля 1993›⏎года
        """)


PHONES = """234-56-78|234 56 78|2345678|234 - 56 - 78|29 123 45 67|29 123-45-67|291234567|29 1234567|(029) 123-45-67|029 123 45 67
    |8 029 123-45-67|8 029 123 45 67|8 (029) 123 45 67|+375 29 123-45-67|+375 (29) 123 45 67|+375291234567|375 29 123 45 67|0212 12-34-56
    |8 0212 12 34 56|601 234 567|601-234-567|+48 601 234 567|020 7946 0958|+44 20 7946 0958|07700 900123|(212) 555-0143|+1 212 555 0143
    |8 10 375 29 123 45 67|8 10 48 601 234 567|011 44 20 7946 0958"""
PHONES = [phone.strip() for phone in PHONES.split("|")]
# With the code of the country and no plus, in the groups that part of a phone of this country may have too.
FOREIGN = """375 291 234 567|375-291-234-567|375 29 12 34 567|375 291 23 45 67|380 673 456 789|380 67 345 67 89|370 600 123 45|371 291 234 56
    |351 912 345 678|359 888 123 456|420 601 234 567|30 691 234 5678|49 151 234 56789|90 532 123 45 67|20 100 12 34 567"""
FOREIGN = [phone.strip() for phone in FOREIGN.split("|")]
WHOLE = "234-56-78", "504 297 573", "601 234 567", "29 123 45 67", "44 123 45 67", "33 765 43 21", "029 123 45 67", "912 345 67 89", "8 029 123 45 67", "375 48 42"
BEHIND = {
    "a sum": " 500 руб.| 150 USD| 45 BYN| 12 500 руб.| - 500 руб.| - 12 500 руб.| (500 руб.)| €20| 20 EUR| 5 руб.|, 500 руб.| 24 шт.",
    "a currency alone": " руб.| BYN| USD| €| zł",
    "a count": " 24 часа| (24 часа)| - 24 часа| 3 этаж| 12 мест| 2 человека| (24 hours)| 5 дней| 15 мин.",
    "hours": " 9:00-18:00| 17:00| (9:00-18:00)| - 17:00| - 17:00 BYN 150| 17:00 150 руб.",
    "a date": " 12.03.2026| 12-03-2026| - 12.03.2026| 2026| 15 мая",
    "a name": " Анна| - Анна| (Анна)|, Анна",
    "words": " часы работы 9:00-18:00| часто занят| days only| места есть| Мин. заказ 500 руб.| этаж 3| дни приёма: пн| min. 2 os.",
}
# What is read otherwise, because the same signs also write something else.
OTHERWISE = {
    *product(["601 234 567"], BEHIND["a currency alone"].split("|")),  # a sum of nine digits
    *product(["234 56 78"], (" 24 часа", " 12 мест", " 15 мин.", " 15 мая")),  # `212 34 56 78 дней нет` is a phone of nine
    ("601-234-567", " 2026"),  # `234-567 2026` is a phone of America
}

LABELLED = [
    *(("fio", "Лось Демид"), ("address", "ул. Садовая, 12"), ("phone", "29 555 11 22"), ("card", "4111 1111 1111 1112")),
    *(("passport", "4510 123456"), ("birth_date", "27.04.1990"), ("iban", "GB82 WEST 1234 5698 7654 33"), ("inn", "770708389312")),
    *(("snils", "112-233-445 96"), ("account_number", "40817810099910004312"), ("personal_number", "3270490A015PB7")),
    *(("email", "petrov@example.com"),),
]
LONG = "7" * 4301


class Crossed(unittest.TestCase):
    """Not single lines but every spelling with everything that may stand beside it. A table lists what it may not find."""

    maxDiff = None

    def none(self, wrong):
        self.assertEqual((len(wrong), wrong[:25]), (0, []))

    def test_what_stands_behind_a_phone_is_no_part_of_it(self):
        wrong = []
        for word, phone, (what, ones) in product(("Тел. ", "Phone: "), PHONES, BEHIND.items()):
            for behind in ones.split("|"):
                if (phone, behind) in OTHERWISE:
                    continue
                text = f"{word}{phone}{behind}"
                a, b = len(word), len(word) + len(phone)
                ranges, inside = read(text)
                if not any(text[x:y].strip("()") == phone.strip("()") for x, y in ranges) or inside & written(text, b) or written(text, a, b) - inside:
                    wrong.append((what, text, [text[x:y] for x, y in sorted(ranges)]))
        self.none(wrong)

    def test_the_place_in_a_list_is_no_part_of_a_phone(self):
        """In lists of two spellings, whichever comes first. What is glued to the phone or stands before a hyphen may be its code.
        `Phones:` over a phone is a field too, and its value is hidden whole, `1)234-56-78`. Below a phone and a word a
        line of its own that begins with no sign of a list and is written otherwise is let go."""
        wrong = []
        for sign, (one, two) in product(("{}. ", "{}) ", "{})", "{}\t", "{}.\t", "- ", ""), product(PHONES, PHONES[::3])):
            for tail, (one, two) in (("", (one, two)), (" Анна", (two, one)))[: 2 if sign else 1]:
                rows = [f"{sign.format(i)}{phone}{tail}" for i, phone in enumerate((one, two), 1)]
                text = "Телефоны:\n" + "\n".join(rows)
                _, inside = read(text)
                phones, at = set(), 0
                for phone in (one, two):
                    at = text.index(phone, at)
                    phones |= written(text, at, at + len(phone))
                    at += len(phone)
                more = inside & (written(text) - phones) - ({text.index("1)")} if sign == "{})" else set())
                if phones - inside or more:
                    wrong.append((text, "visible" if phones - inside else "more"))
        self.none(wrong)

    def test_a_line_end_in_a_phone_hides_what_a_blank_does(self):
        wrong = []
        for word, phone, end in product(("Тел. ", "Phone: ", "Телефон "), PHONES + FOREIGN, ("\n", "\r\n", " \n", r"\n")):
            for m in re.finditer(r"(?<=\d)[ )-]+(?=[(]?\d)", phone):
                for sign in {" ", m.group().rstrip(" ") or " "}:
                    twin, text = (f"{word}{phone[: m.start()]}{sign}{by}{phone[m.end() :]}, Анна" for by in (" ", end))
                    count = [sum(text[i].isdigit() for i in read(text)[1]) for text in (twin, text)]
                    if count[1] < count[0]:
                        wrong.append((text, *count))
        self.none(wrong)

    def test_what_stands_below_a_phone_that_is_whole_is_another_thing(self):
        wrong = []
        for word, phone, below, end in product(("Тел. ", "Phone: "), WHOLE, ("24 часа", "2026", "150 000 руб.", "40817810099910004312"), ("\n", r"\n")):
            text = f"{word}{phone}{end}{below}"
            _, inside = read(text)
            digits = written(text, len(word), len(word) + len(phone))
            if digits - inside or below[0] != "4" and inside & written(text, len(text) - len(below)):
                wrong.append((text, "".join(text[i] for i in sorted(inside))))
        self.none(wrong)

    def test_a_row_of_numbers_before_a_sum_holds_a_phone(self):
        wrong = []
        for word, code, (rest, least) in product(("Тел. ", "Phone: ", "Phones:\n1. "), ("351", "375", "380"), (("150", 12), ("817 150", 9))):
            text = f"{word}{code} 532 690 {rest} руб."
            if len(written(text) & read(text)[1]) < least:
                wrong.append(text)
        for word, behind in product(("Тел. ", "Phone: "), ("Анна", "Минск", "часа", "кв.")):
            for number, hidden in (("370 126 - 232", 11), ("371 234 - 567", 11), ("504 871 - 100", 9)):  # as long as a phone of that country, or a count
                text = f"{word}{number} - 24 {behind}"
                if len(written(text) & read(text)[1]) != hidden:
                    wrong.append(text)
        self.none(wrong)

    def test_a_line_that_holds_only_a_phone_below_a_phone(self):
        alone = "508-890-917", "508 890 917", "508890917", "495 123 45 67", "(495) 123-45-67", "234-56-78", "287033", "508-890-000", "508-890-917.", "2) 508-890-917"
        others = "150 000 шт.", "508 890 917 кг", "508 890 917 руб.", "4111 1111 1111 1112", "2026", "12.03.2026"  # more than a number, or no phone
        wrong = []
        for word, first, end, more in product(("Phones: ", "Тел. ", "Телефоны:\n"), ("8 950 347 00 42", "+375 29 123 45 67", "123-45-67"), ("\n", "\r\n", r"\n"), (False, True)):
            for below in alone + others:
                text = f"{word}{first}{end}{below}" + f"{end}8 950 347 00 44" * more
                at = len(word) + len(first) + len(end)
                here, inside = written(text, at + 2 * below.startswith("2) "), at + len(below)), read(text)[1]
                if here - inside if below in alone else here & inside:
                    wrong.append((text, below in alone))
        self.none(wrong)

    def test_a_blank_a_tab_and_a_line_end_anywhere_in_a_phone(self):
        """No range begins or ends with one, and none begins with a digit whose plus or bracket is left outside on its line."""
        wrong = []
        for word, phone, sign in product(("Тел.:", "Phone: ", ""), (one for one in PHONES if one[0] in "+("), (" ", "\t", "\n", "\r\n", r"\t", r"\n")):
            for i in range(len(phone) + 1):
                text = f"{word}{phone[:i]}{sign}{phone[i:]}"
                for a, b in read(text)[0]:
                    if a and text[a].isdigit() and text[a - 1] in "+(" and (text[a - 1] == "+" or ")" in text[a:b]):
                        wrong.append((text, text[a:b]))
        self.none(wrong)

    def test_the_blanks_between_a_name_and_its_value(self):
        """None, one or more of them, also a tab, are the same; so is a line end in front of a value between quotes."""
        wrong = []
        for (name, value), before, after in product(LABELLED, ("", " ", "  ", "\t"), ("", " ", "  ", "    ", "\t", " \t ")):
            texts = [f'{{"n": 5, "{name}"{before}:{after}"{value}", "status": "ok"}}', f'{name}{before}={after}"{value}"\nstatus = "ok"']
            texts += [f'"{name}"{before}:{after}\n{after}"{value}"\n']
            if before or after:
                texts += [f'{{"n": 5, "id": 17, "{name}"{before}:{after}{empty}, "id": 1712345678}}' for empty in ("null", '""', "[]", "{}", "false")]
            if name not in ("fio", "address", "card", "iban"):  # without quotes these two count by their check digits
                texts += [f"{name}{before}:{after}{value}\nstatus: ok"]
            for text in texts:
                _, inside = read(text)
                a = text.find(value) if value in text else len(text)
                if inside != set(range(a, min(a + len(value), len(text)))):
                    wrong.append((text, "".join(text[i] for i in sorted(inside))))
        self.none(wrong)

    def test_one_line_end_between_a_name_and_its_sign_and_no_empty_line(self):
        wrong = []
        for (name, value), sign, blank, end in product(LABELLED[:2], ":=", ("", " ", "\t"), BREAKS):
            for quote, many in product(("", '"'), (0, 1, 2, 3)):
                text = f'{quote}{name}{quote}{blank}{(end + blank) * many}{sign} "{value}"'
                _, inside = read(text)
                a = text.index(value)
                if inside != (set(range(a, a + len(value))) if many < 2 else set()):
                    wrong.append((text, "".join(text[i] for i in sorted(inside))))
        self.none(wrong)

    def test_a_line_end_anywhere_in_a_value_with_its_name(self):
        wrong = []
        for (name, value), end in product(LABELLED, ("\n", "\r\n", " \n", r"\n")):
            for i in range(1, len(value)):
                text = f'{{"n":17,"{name}":"{value[:i]}{end}{value[i:]}","status":1}}'
                a = text.index(value[:i] + end)
                b = a + len(value) + len(end)
                all_of_it = written(text, a, b) - ({b - len(value) + i - 1} if end[0] == "\\" else set())
                _, inside = read(text)
                if all_of_it - inside or inside - set(range(a, b)):
                    wrong.append((text, "".join(text[i] for i in sorted(all_of_it - inside))))
        self.none(wrong)

    def test_a_listed_word_in_any_cell_of_a_table(self):
        """It may make the row a heading, a row or both: the names and phones of every row stay found."""
        wrong = []
        heads, people = ("ФИО", "Телефон", "Комментарий", "Город"), ("Лось Демид", "Рысь Ада", "Сыч Лукьян")
        for sign, columns, listed in product(";\t|", (heads, heads[::2], heads[::3], heads[::-1]), ("ФИО", "Телефон", "Оплата", "Адрес", "Карта", "Паспорт")):
            free = [i for i, head in enumerate(columns) if head in heads[2:]]
            for at, where in product(free, range(3)):
                rows = []
                for i, name in enumerate(people):
                    row = [{"ФИО": name, "Телефон": f"29555112{i}", "Комментарий": "обычный текст", "Город": "Минск"}[head] for head in columns]
                    if i == where:
                        row[at] = listed
                    rows.append(sign.join(row))
                text = "\n".join([sign.join(columns), *rows])
                _, inside = read(text)
                values = [text.index(value) for value in (*people, "295551120", "295551121", "295551122") if value in text]
                if any(not written(text, a, a + 9) <= inside for a in values):
                    wrong.append(text)
        self.none(wrong)

    def test_a_long_row_of_phones(self):
        """However many there are, each is found. Of `234 56 78 234 56 78` only all digits: it may be parted elsewhere too."""
        for phone, many in product(("234 56 78", "29 123 45 67", "2345678", "601 234 567", "8 029 123-45-67", "+375 (29) 123-45-67"), (14, 15, 16, 20, 29, 30, 31, 59, 60, 61, 300)):
            text = "Телефоны: " + " ".join([phone] * many)
            ranges, inside = read(text)
            self.assertEqual(written(text, 10) - inside, set(), (phone, many))
            if phone != "234 56 78":
                self.assertEqual(len(ranges), many, (phone, many))

    def test_a_run_of_digits_of_any_length(self):
        """Python reads no number of more than 4,300 digits, and nothing in a text may ask it to."""
        names = [f"{name}{sign}" for name, _ in LABELLED for sign in (": ", '="')]
        for word, before, after in product(["", "Phone: ", "Телефоны:\n", "Паспорт ", "Sum: ", *names], ("", "1-", "1 - ", "5.", "31 ", "+", "(", "1. ", "12 500 - "), ("", "-5", " 000", " руб.", "\n567")):
            text = f"{word}{before}{LONG}{after}"
            with self.subTest(word=word, before=before, after=after):
                read(text)

    def test_texts_put_together_at_random(self):
        """Nothing raises, and no range is one that `read` refuses."""
        rng = random.Random(24)
        words = ["Тел. ", "Phone: ", "Паспорт", "ФИО", '"card":', "IBAN ", "Сумма", "Дата рождения ", "phone=", "Анна", "Телефон", "Адрес", "null", "17:00", " - 17:00 BYN ", "руб.", "BYN", "24 часа"]
        signs = [" ", " ", "\n", "\t", "; ", ";", " - ", "-", "+", "(", ") ", ", ", '"', ":", "1. ", "2) ", "|", "  ", ".", "\r\n", r"\n", r"\t"]
        values = [*PHONES, *(value for _, value in LABELLED), "150", "12 500", "8 10", "00", "5", "31", "2026", LONG]
        for _ in range(4000):
            text = "".join(rng.choice(rng.choice((words, signs, signs, values))) for _ in range(rng.randint(2, 14)))
            with self.subTest(text=ascii(text)):
                read(text)


if __name__ == "__main__":
    unittest.main()
