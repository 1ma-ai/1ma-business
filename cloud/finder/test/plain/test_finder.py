"""The finder with a stand-in for the models: contract, repeats, identifiers, caches, order of work, bound, end."""

import json
import statistics
import time
import unittest
from unittest import mock

import stand_in
from stand_in import FRESH, KNOWN, Running, StandIn, answer, cut16, finder

import rules


class Asks(unittest.TestCase):
    names, streets = (), ()

    @classmethod
    def setUpClass(cls):
        cls.finder = cls.enterClassContext(Running(names=cls.names, streets=cls.streets))

    def hidden(self, *items):
        """What is hidden in each item, as it stands in the text."""
        items = [{"text": item} if isinstance(item, str) else item for item in items]
        found = self.finder.places(*items)
        return [[cut16(item["text"], *place[:2]) for place in places] for item, places in zip(items, found)]


class Pieces(unittest.TestCase):
    def test_a_long_list_of_phones_is_read_in_pieces(self):
        """Another request waits for one piece at most, so none may hold much of the work, whichever rule does it."""
        text, read, pieces = "тел. 29 555 11 22, 33 555 33 44\n" * 4000, 0, []

        def part(*given, by=rules._part):
            nonlocal read
            read += 1
            return by(*given)

        request = finder.Request([finder.Item({"text": text})], lambda answer: None, lambda: None)
        with mock.patch.object(rules, "_part", part):
            for _ in finder.Finder(StandIn())._work(request):
                pieces.append(read)
                read = 0
        self.assertGreater(sum(pieces), 8000)
        self.assertLess(max(pieces), sum(pieces) / 8)


class Contract(Asks):
    names = ("Пётр Лось",)

    def test_answer(self):
        items = [{"text": "🙂 Звонил Пётр Лось"}, {"text": "291234567", "label": "phone"}, *FRESH]
        given = self.finder.places(*items)
        self.assertEqual(given[:2], [[(10, 19, "PERSON")], [(0, 9, "PHONE")]])
        for known, places in zip(KNOWN, given[2:]):
            start = known["text"].index(known["name"])
            self.assertEqual(places, [(start, start + len(known["name"]), "PERSON")])

    def test_half_of_a_character_pair_is_answered(self):
        self.assertEqual(self.finder.places("\ud83d Пётр Лось \ude00"), [[(2, 11, "PERSON")]])

    def test_everything_odd_is_refused_without_a_word_of_it(self):
        for given, why in [
            (b"{", "json"),
            (b'["\xff"]', "json"),
            (b"[" * 100_000, "json"),
            (b'[{"text":"' + b"a" * finder.LINE + b'"}]', "json"),
            ({}, "list"),
            ([], "list"),
            (["Лось"], "item"),
            ([{"text": "a", "Лось": 1}], "item"),
            ([{}], "text"),
            ([{"text": 1}], "text"),
            ([{"text": "a", "label": None}], "label"),
            ([{"text": "a", "label": ["phone"]}], "label"),
            ([{"text": "a", "fresh": False}], "mark"),
            ([{"text": "a", "identifier": 1}], "mark"),
            ([{"text": "a", "identifier": True, "label": "phone"}], "mark"),
            ([{"text": "a", "identifier": True, "fresh": True}], "mark"),
        ]:
            with self.subTest(why=why, given=str(given)[:60]):
                self.assertEqual(self.finder.ask(given), {"status": "refused", "why": why})

    def test_a_label_counts_in_every_spelling(self):
        for label in ("phone", "PHONE", " Телефон: ", "\ufeffphone\r\n", '"phone"', "**Телефон**", "домашний-телефон", "домашний\u202fтелефон", "домашний\u2212телефон", "домашний  телефон", "Домашнии\u0306_телефон"):
            self.assertEqual(self.hidden({"text": "29 123 45 67", "label": label}), [["29 123 45 67"]], label)

    def test_an_unlisted_label_changes_only_the_digest(self):
        for label in ("name", "", "phone\0", "\ud83d", "4", "phone" + " " * rules.LONGEST, "Лось" * 10_000):
            given = {"text": "291234567 паспорт 4509 123456", "label": label}
            self.assertEqual(self.hidden(given), [["4509 123456"]], label[:9])
        one, other = (self.finder.ask([{"label": a, "text": b}])["items"][0] for a, b in (("a", "bc"), ("ab", "c")))
        self.assertNotEqual(one["sha256"], other["sha256"])

    def test_a_label_reveals_a_value_and_plain_name_is_no_label(self):
        self.assertEqual(self.hidden({"text": "Лукьян", "label": "fio"}, "ничего"), [["Лукьян"], []])
        self.assertEqual(self.hidden("291234567"), [[]])
        self.assertNotIn("name", rules.FIELDS)
        self.assertEqual(self.hidden('{"name": "Лукьян", "fio": "Демид"} Лукьян Демид'), [["Демид", "Демид"]])


class Repeats(Asks):
    names = ("Пётр Лось", "Лось", "директор Петров", "Лев", "Li", "ЖУК", "витьке савельеву", "Матвеи\u0306", "Матвей", "Whitlock", "ибо", "CARD")
    streets = ("ул. Лесная", "5/2, кв. 7")

    def test_what_is_found_once_is_hidden_everywhere(self):
        for texts, expected in [
            # Where the stand-in finds the name, and where it stands as the finder alone sees it.
            (["Пришёл директор Петров", "петров директор. Петров_договор.pdf Петрова"], [["директор Петров"], ["Петров"]]),
            (["директор Петров", "Наш директор ушёл"], [["директор Петров"], []]),
            (["директор Петров", "И. С. Петров и Петров И.С., P. S. Петров"], [["директор Петров"], ["И. С. Петров", "Петров И.С.", "Петров"]]),
            (["Лев", "Лев_1 лев Левый"], [["Лев"], ["Лев"]]),
            (["Li", "x-Li li Lin"], [["Li"], ["Li"]]),
            (["ЖУК", "ЖУК.txt жук"], [["ЖУК"], ["ЖУК"]]),
            (["витьке савельеву", "савельеву_витьке"], [["витьке савельеву"], ["савельеву", "витьке"]]),
            (["ибо", "ибо_1 ибо-2"], [["ибо"], []]),
            (["CARD", "[[CARD_1]] CARD_1"], [["CARD"], ["CARD"]]),
            (["Whitlock", "Whitlock, G. and G. Whitlock"], [["Whitlock"], ["Whitlock, G", "G. Whitlock"]]),
        ]:
            with self.subTest(texts=texts):
                found = [[v.rstrip(".") for v in item] for item in self.hidden(*texts)]
                self.assertEqual(found, [[v.rstrip(".") for v in item] for item in expected])

    def test_numbers_repeat_from_six_digits(self):
        self.assertEqual(
            self.hidden("паспорт 4509 123456", "4509 рублей, 4509 123456"), [["4509 123456"], ["4509 123456"]]
        )
        self.assertEqual(self.hidden({"text": "12345", "label": "phone"}, "12345"), [["12345"], []])
        self.assertEqual(self.hidden({"text": "123456", "label": "phone"}, "№123456"), [["123456"], ["123456"]])

    def test_a_repeat_that_begins_inside_another_is_hidden_too(self):
        def number(value):
            return {"text": value, "label": "phone"}

        for learned, text in [
            ([number("123456 789012"), number("789012 345678")], "123456 789012 345678"),
            ([{"text": "ул. Лесная, 5", "label": "адрес"}, {"text": "5, кв. 12", "label": "адрес"}], "ул. Лесная, 5, кв. 12"),
            ([{"text": "Анна ван Берг", "label": "фио"}, {"text": "Берг де Лонг", "label": "фио"}], "Анна ван Берг де Лонг"),
        ]:
            self.assertEqual(self.hidden(*learned, f"итог {text} и")[-1], [text])
            for shift in range(len(text) + 2):  # over the end of a piece
                before = "x" * (finder.STRETCH - shift) + " "
                self.assertEqual(self.hidden(*learned, before + text)[-1], [text], shift)

    def test_people_one_a_line_stay_apart_as_repeats(self):
        people = ["Иванов И. И.", "Петров П. П.", "Сидоров С. С."]
        learned = [{"text": person.split()[0], "label": "фио"} for person in people]
        for between in ("\n", "\r\n", "\t", r"\n", r"\r\n", r"\t"):
            self.assertEqual(self.hidden(*learned, between.join(people))[-1], people, ascii(between))

    def test_a_heading_in_the_first_row_counts_to_the_last(self):
        rows = ["| ФИО | Тел | Сумма |", "|---|---|---|"] + [f"| Демид | 29{i:07} | {i}00000 |" for i in range(400)]
        self.assertEqual(self.hidden("\n".join(rows))[0][-2:], ["Демид", "290000399"])

    def test_a_table_of_200_rows_with_its_word_in_the_first(self):
        numbers = [f"{4500 + i} {123456 + 7 * i}" for i in range(200)]
        rows = [f"| {i} | {number} |" for i, number in enumerate(numbers)]
        heading, no_heading = "| Код | Паспорт |\n|---|---|\n", "| Код | Остаток |\n|---|---|\n"
        for asked in ("cold", "warm"):
            self.assertEqual(self.hidden(heading + "\n".join(rows)), [numbers], asked)
            self.assertEqual(self.hidden(no_heading + "\n".join(rows)), [[]], asked)

    def test_a_house_number_reads_without_its_escape(self):
        text = r'{\"note\":\"Склад: ул. Лесная, д. 5\/2, кв. 7\"}'
        places = self.finder.places(text)[0]
        self.assertEqual([place[2:] for place in places], [("ADDRESS", "ул. Лесная, д. 5/2, кв. 7")])
        self.assertEqual(cut16(text, *places[0][:2]), r"ул. Лесная, д. 5\/2, кв. 7")

    def test_escapes_are_read_as_json_reads_them(self):
        text = r'{\"fio\":\"\u041b\u0435\u0432\",\"path\":\"C:\\\\new\\\\\u041b\u0435\u0432\",\"n\":\"5\/2\"}'
        given = self.finder.places(text)[0]
        self.assertEqual([place[3] for place in given], ["Лев", "Лев"])
        self.assertEqual(self.finder.places(r"\nЛев\n")[0], [(2, 5, "PERSON")])
        self.assertEqual(self.finder.places(r"\\nЛев")[0], [])  # a backslash and the word nЛев
        self.assertEqual(self.finder.places("Лев", r"Стр. 1\fЛев\bЛев")[1], [(8, 11, "PERSON"), (13, 16, "PERSON")])
        for sign in "\x1c\x1d\x1e":  # no line break of a table, and no space
            for written in (sign, f"\\u{ord(sign):04x}"):
                self.assertEqual(self.finder.places(f"Тел;Сумма\\n1{written}234567;5"), [[(11, 18 + len(written), "PHONE", f"1{sign}234567")[: 3 + (written != sign)]]])

    def test_a_split_letter_keeps_its_characters(self):
        self.assertEqual(self.finder.places("Матвеи\u0306", "Матвей.txt"), [[(0, 7, "PERSON")], [(0, 6, "PERSON")]])

    def test_the_known_names_never_repeat(self):
        text = f"{stand_in.RU.split()[0]} и {stand_in.EN.split()[1]}"
        self.assertEqual(self.finder.places(text, *FRESH)[0], [])

    def test_a_piece_of_the_repeat_pass_may_end_inside_a_word(self):
        for shift in range(12):
            text = "x" * (finder.STRETCH - shift) + " Лось вЛось Лось"
            self.assertEqual(self.hidden(text), [["Лось", "Лось"]])

    def test_many_names_cost_no_more_than_few(self):
        def seconds(count):
            letters = "абвгдежзик"
            names = ["Ы" + "".join(letters[int(d)] for d in f"{i:04}") for i in range(count)]
            text = " ".join(names[i % count] for i in range(70_000))  # 420,000 characters
            items = [{"text": names[i % count], "label": "фио"} for i in range(2000)]
            request, spent = json.dumps([*items, {"text": text}], ensure_ascii=False).encode(), []
            for _ in range(6):
                start = time.perf_counter()
                given = self.finder.ask(request)
                spent.append(time.perf_counter() - start)
                self.assertEqual(len(given["items"][-1]["places"]), 70_000)
            self.assertLess(spent[0], 60)
            return statistics.median(spent[1:])  # what the models find is known by then: the rest is the repeats

        self.assertLess(seconds(2000), 2 * seconds(20))


class Rows(unittest.TestCase):
    """Behind a line break or a tab stands another person, whether it is written as itself or as an escape."""

    def setUp(self):
        words = "Ковалёв|Артём|Лисицкая|Марина|Дроздов|Илья|Anna|Weber|John|Smith", r"ул\. (?:Сурганова|Кирова)|(?<=[дв]\. )\d+"
        self.finder = self.enterContext(Running(joins=words))

    def hidden(self, *items):
        items = [{"text": item} if isinstance(item, str) else item for item in items]
        found = self.finder.places(*items)
        return [[cut16(item["text"], *place[:2]) for place in places] for item, places in zip(items, found)]

    def test_a_range_ends_with_its_row(self):
        streets = ["ул. Сурганова, д. 5, кв. 7", "ул. Кирова, д. 12, кв. 3"]
        for sign in ("\n", "\r\n", "\t", r"\n", r"\r\n", r"\t"):
            with self.subTest(sign=ascii(sign)):
                for people in (["Ковалёв Артём", "Лисицкая Марина", "Дроздов Илья"], ["Anna Weber", "John Smith"]):
                    self.assertEqual(self.hidden('{"employees":"%s"}' % sign.join(people)), [people])
                self.assertEqual(self.hidden('{"sites":"%s"}' % sign.join(streets)), [streets])
                self.assertEqual(self.hidden(f"{streets[0]}{sign}150000 руб. оплачено"), [streets[:1]])
                self.assertEqual(self.hidden(f"Итого 150000{sign}Минск, {streets[0]}"), [streets[:1]])
                learned = {"text": "Иванов П.", "label": "фио"}, {"text": "Петров", "label": "фио"}
                self.assertEqual(self.hidden(*learned, f"Иванов{sign}П. Петров")[-1], ["Иванов", "П. Петров"])

    def test_a_labelled_value_is_hidden_row_by_row(self):
        for sign in ("\n", "\r\n", "\t", r"\n", r"\r\n", r"\t"):
            with self.subTest(sign=ascii(sign)):
                for label, rows in [
                    ("фио", ["Демид Лось", "Лукьян Сыч"]),
                    ("phone", ["29 123 45 67", "29 765 43 21"]),
                    ("адрес", ["г. Минск", "ул. Лесная, 5"]),
                    ("адрес", ["ул. Лесная", "5"]),
                ]:
                    self.assertEqual(self.hidden({"text": sign.join(rows) + sign, "label": label}), [rows])
                    if "\\" in sign:
                        self.assertEqual(self.hidden('{"%s":"%s"}' % (label, sign.join(rows))), [rows])

    def test_a_row_of_a_field_is_not_learned_by_itself(self):
        """In its place every row is hidden; elsewhere the field counts as a whole, or by what else was found in it. The
        second time everything comes from the cache."""
        house, city, land = "22 Harbour Road", "Leeds", "United Kingdom"
        for sign in ("\n", "\r\n", r"\n", r"\r\n", r"\u000a", r"\u000d\u000a"):
            for field in (lambda label, rows: '{"%s":"%s"}' % (label, sign.join(rows)), lambda label, rows: {"text": sign.join(rows), "label": label}):
                for cache in ("cold", "warm"):
                    with self.subTest(sign=ascii(sign), field=field("a", ["b"]), cache=cache):
                        rows = [house, city, land]
                        others = ["Leeds office", "sent to the United Kingdom", f"Ship to {house}, {city}, {land}", f"{city}\n{land}"]
                        self.assertEqual(self.hidden(field("address", rows), *others), [rows, [], [], [], []])
                        for end in ("\n", "\r\n", r"\n", r"\u000d\u000a"):
                            self.assertEqual(self.hidden(field("address", rows), f"To: {end.join(rows)}{end}Total"), [rows, rows])
                        self.assertEqual(self.hidden(field("address", [house, "150000"]), "Total 150000 EUR"), [[house, "150000"], []])
                        people = ["Лукьян Сыч", "ведущий бухгалтер"]
                        others = ["Пишет бухгалтер", "ведущий мастер", "Сыч уехал", "Лукьяну и Лукьян"]
                        self.assertEqual(self.hidden(field("фио", people), *others), [people, [], [], ["Сыч"], ["Лукьян"]])
                        # What a model or a rule finds in a row is learned from there: nothing else is hidden in an identifier.
                        rows = ["ул. Кирова, д. 12", "Минск"]
                        others = [{"text": row, "identifier": True} for row in rows]
                        self.assertEqual(self.hidden(field("адрес", rows), *others), [rows, rows[:1], []])
                        rows, other = ["29 611 22 33", "Ковалёв"], {"text": "Ковалёв, бухгалтер", "identifier": True}
                        self.assertEqual(self.hidden(field("phone", rows), other), [rows, rows[1:]])
                        phones = ["29 611 22 33", "29 700 11 22"]
                        self.assertEqual(self.hidden(field("phone", phones), *(f"id {p}" for p in phones)), [phones, phones[:1], phones[1:]])

    def test_a_part_of_a_number_is_not_learned_by_itself(self):
        for _ in ("cold", "warm"):
            for sign in ("\n", r"\n"):
                texts = f"Паспорт 4510{sign}123456", "Total 123456 EUR", f"итог 4510{sign}123456 и всё"
                self.assertEqual(self.hidden(*texts), [["4510", "123456"], [], ["4510", "123456"]])

    def test_a_number_ends_with_its_line(self):
        for sign in ("\n", "\r\n", r"\n", r"\r\n"):
            with self.subTest(sign=ascii(sign)):
                self.assertEqual(self.hidden(f"тел. 29 123 45 67{sign}12 500 рублей"), [["29 123 45 67"]])
                self.assertEqual(self.hidden(f"+49 30 1234567{sign}17 коробок"), [["+49 30 1234567"]])


class Identifiers(Asks):
    names = ("Petrov", "Anna_Weber")

    def test_only_what_was_found_elsewhere_is_hidden(self):
        name = {"text": "crm_Petrov_get", "identifier": True}
        self.assertEqual(self.hidden("Ask Petrov", name), [["Petrov"], ["Petrov"]])
        for text in ("4111111111111111", "Anna_Weber", "phone_375291234567"):
            self.assertEqual(self.hidden({"text": text, "identifier": True}), [[]])
            self.assertNotEqual(self.hidden(text), [[]])

    def test_the_digest_tells_an_identifier_from_a_text(self):
        plain, marked = (self.finder.ask([{"text": "a", **mark}]) for mark in ({}, {"identifier": True}))
        self.assertNotEqual(plain["items"][0]["sha256"], marked["items"][0]["sha256"])


def item(text, **marks):
    return finder.Item({"text": text, **marks})


class Work(unittest.TestCase):
    """The work itself, without the socket: what is computed, in which order, what is kept."""

    def setUp(self):
        self.models = StandIn(names=["Лось"])
        self.finder = finder.Finder(self.models)
        self.order = []

    def add(self, name, *texts, **marks):
        request = finder.Request([item(t, **marks) for t in texts], lambda _: self.order.append(name), lambda: None)
        self.finder.add(request)
        return request

    def run_all(self):
        """Works until nothing waits."""

        class Empty(Exception):
            pass

        class Condition(type(self.finder.more)):
            def wait(self, timeout=None):
                raise Empty

        self.finder.more = Condition()
        with self.assertRaises(Empty):
            self.finder.run()

    def new_windows(self):
        new = [w for w in self.models.windows if w not in [k["text"] for k in KNOWN]]
        self.models.windows.clear()
        return new

    def test_windows_cover_the_text_and_share_a_part(self):
        for text in ("", "a b", "слово " * 1000, "x" * 5000, " " * 5000):
            pieces = list(finder.windows(text))
            self.assertEqual((pieces[0][0], pieces[-1][1]), (0, len(text)))
            for (_, end), (start, _) in zip(pieces, pieces[1:]):
                self.assertEqual(end - start, finder.SHARED)
            self.assertLessEqual(max(b - a for a, b in pieces), finder.WINDOW)

    def test_only_what_is_missing_is_computed(self):
        text = " ".join(f"слово{i}" for i in range(1000))
        self.add("first", text)
        self.run_all()
        whole = len(self.new_windows())
        self.assertGreater(whole, 5)
        self.add("again", text)
        self.add("longer", text + " и ещё немного")
        self.run_all()
        self.assertEqual(len(self.new_windows()), 1)

    def test_two_askers_share_a_window(self):
        self.add("one", "Лось")
        self.add("two", "Лось")
        self.run_all()
        self.assertEqual(self.new_windows(), ["Лось"])

    def test_what_was_found_stays_when_a_request_is_given_up(self):
        text = " ".join(f"слово{i}" for i in range(3000))
        whole = len(list(finder.windows(text)))
        given_up = self.add("given up", text)
        find = self.models.find

        def until_three(window):
            if len(self.models.windows) == 3:
                given_up.given_up = True
            return find(window)

        self.models.find = until_three
        self.run_all()
        self.assertEqual((self.order, len(self.new_windows())), ([], 4))
        self.models.find = find
        self.add("again", text)
        self.run_all()
        self.assertEqual((self.order, len(self.new_windows())), (["again"], whole - 4))

    def test_fresh_and_identifier_leave_nothing_behind(self):
        for marks in ({"fresh": True}, {"identifier": True}):
            self.add("a", "Лось +375291234567", **marks)
            self.run_all()
            self.assertFalse(self.finder.windows.found or self.finder.rules.found)
        self.add("a", "Лось")
        self.run_all()
        self.new_windows()
        for _ in range(2):  # and what is kept is not read for it
            self.add("a", "Лось", fresh=True)
            self.run_all()
            self.assertEqual(self.new_windows(), ["Лось"])

    def test_nothing_comes_between_the_two_known_texts(self):
        """They are looked for one right after the other, whoever waits."""
        find, first, down = self.models.find, KNOWN[0]["text"], False

        def fails_after_the_first(window):
            nonlocal down
            places = [] if down and window != KNOWN[1]["text"] else find(window)
            down = window == first
            return places

        self.models.find = fails_after_the_first
        with mock.patch.object(finder, "TURN", 0):
            for n in range(5):
                self.add(n, f"Лось {n}", " ".join(f"слово{n}{i}" for i in range(500)))
            self.run_all()
        self.assertEqual(len(self.order), 5)
        names = [self.finder.windows.name(f"Лось {n}") for n in range(5)]
        self.assertEqual([self.finder.windows.get(name) for name in names], [((0, 4, "PERSON"),)] * 5)

    def test_the_least_used_goes_first(self):
        cache = finder.Cache(room=5)
        cache.put("a", [(0, 1, "PERSON")])
        cache.put("b", [])
        cache.put("c", [])
        cache.get("a")
        cache.put("d", [(0, 1, "PERSON")])
        self.assertEqual(list(cache.found), ["c", "a", "d"])

    def test_short_requests_do_not_wait_for_files(self):
        self.models.seconds = 0.002
        files = [" ".join(f"файл{n}слово{i}" for i in range(4000)) for n in range(3)]
        for n, text in enumerate(files):
            self.add(f"file {n}", text)
        for n in range(15):
            self.add(f"short {n}", f"короткое {n}")
        self.run_all()
        self.assertEqual({name.split()[0] for name in self.order[:15]}, {"short"})

    def test_many_small_items_are_no_short_request(self):
        self.add("oldest", "слово " * 1000)
        self.add("many", *[""] * 500)
        self.add("short", "короткое")
        with mock.patch.object(finder, "TURN", 0):
            self.run_all()
        self.assertLess(self.order.index("short"), self.order.index("many"))

    def test_a_file_takes_a_quarter_of_the_time_not_of_the_turns(self):
        """A window of a file takes far longer than any piece of a short request."""
        find, read = self.models.find, 0

        def slow_when_long(window):
            nonlocal read
            read += "файл" in window
            time.sleep(0.06 if "файл" in window else 0.01)
            return find(window)

        self.models.find = slow_when_long
        self.add("file", " ".join(f"файл{i}" for i in range(6000)))
        for n in range(15):
            self.add(n, f"короткое {n}")
        self.finder.waiting[-1].answer = lambda _: self.assertLess(read, 10)
        with mock.patch.object(finder, "TURN", 0):
            self.run_all()
        self.assertGreater(read, 40)

    def test_the_oldest_is_not_starved(self):
        self.models.seconds = 0.03
        self.add("file", " ".join(f"слово{i}" for i in range(1500)))
        find, count = self.models.find, 0

        def one_more(window):  # another short request arrives with every window
            nonlocal count
            if "file" not in self.order and count < 400:
                self.add(f"short {count}", f"короткое {count}")
            count += 1
            return find(window)

        self.models.find = one_more
        self.run_all()
        self.assertLess(self.order.index("file"), 100)

    def test_a_model_that_stops_leaves_nothing_in_the_cache(self):
        """Both work when the request begins and until its first window is read."""
        find, known = self.models.find, [k["text"] for k in KNOWN]
        self.models.find = lambda w: find(w) if set(self.models.windows) <= {*known} else []
        self.add("a", " ".join(f"слово{i}" for i in range(1000)))
        with self.assertRaises(finder.Broken):
            self.finder.run()
        self.assertEqual((self.order, len(self.finder.windows.found)), ([], 0))


class End(unittest.TestCase):
    def test_no_socket_when_a_model_is_dead_at_the_start(self):
        for known in KNOWN:
            with Running(blind=[known["text"]]) as f:
                self.assertEqual(f.process.wait(10), 1)
                self.assertEqual(f.written(), "finder: broken at start\n")
                self.assertRaises(OSError, f.connect, [])

    def test_a_model_that_stops_ends_the_finder_and_the_name_is_found_after(self):
        text = [{"text": "Пришёл Лось"}]
        with Running(names=["Лось"], dies_after=2) as f:
            self.assertEqual(f.ask(text), {"status": "broken"})
            self.assertEqual(f.process.wait(10), 1)
        with Running(names=["Лось"]) as f:
            self.assertEqual(f.places(*text), [[(7, 11, "PERSON")]])

    def test_the_known_texts_are_never_answered_from_a_cache(self):
        with Running(dies_after=6) as f:  # two at the start, four for the first request
            self.assertEqual(f.places(*FRESH)[0][0][2], "PERSON")
            self.assertEqual(f.places(*FRESH)[1][0][2], "PERSON")
            self.assertEqual(f.ask(FRESH), {"status": "broken"})

    def test_a_model_that_raises_is_broken_and_its_words_are_not_written(self):
        with Running(names=["Лось"], raises_at="Planted") as f:
            self.assertEqual(f.ask([{"text": "Лось Planted"}]), {"status": "broken"})
            self.assertEqual(f.process.wait(10), 1)
            self.assertRegex(f.written(), r"\Afinder: ready\nfinder: broken ValueError stand_in.py \d+\n\Z")

    def test_everybody_who_waits_hears_it(self):
        with Running(names=["Лось"], dies_after=5, seconds=0.2) as f:
            asks = [f.connect([{"text": f"Лось {i}"}]) for i in range(6)]
            answers = [answer(s)["status"] for s in asks]
            self.assertEqual(answers.count("broken"), 6 - answers.count("ok"))
            self.assertGreaterEqual(answers.count("broken"), 3)

    def test_no_memory_is_no_fault_of_a_text(self):
        with self.assertRaises(MemoryError), finder.reading():
            raise MemoryError

    def test_a_text_that_cannot_be_read_breaks_only_its_own_request(self):
        for where in ("View", "named", "steps", "a step", "a place of a step", "a later place of a step", "final", "find", "place"):
            with self.subTest(where), Running(names=["Лось"], fails_in=where, seconds=0.05) as f:
                planted = [{"text": "Лось Planted", "label": "phone"}]
                before, asked, after = (f.connect(r) for r in ([{"text": "Лось 1"}], planted, [{"text": "Лось 2"}]))
                self.assertEqual([answer(s)["status"] for s in (before, asked, after)], ["ok", "broken", "ok"])
                self.assertEqual(f.ask(planted), {"status": "broken"})  # asked again
                self.assertEqual(f.places("Лось 3"), [[(0, 4, "PERSON")]])
                self.assertRegex(f.written(), r"\Afinder: ready\n(finder: broken ValueError stand_in.py \d+\n){2}\Z")


class Bound(unittest.TestCase):
    def test_what_passes_the_bound_is_not_ready_and_is_answered_later(self):
        with Running(seconds=0.5) as f:  # a window and the two known texts: nothing is answered before 1.5 s
            half = finder.HELD // 2 - finder.ITEM
            two = [f.connect([{"text": ("слово " * half)[:half]}]) for _ in range(2)]
            f.until_full()
            self.assertEqual(f.ask([{"text": "a"}]), {"status": "not ready"})
            self.assertEqual([answer(s)["status"] for s in two], ["ok", "ok"])
            self.assertEqual(f.ask([{"text": "a"}])["status"], "ok")

    def test_an_asker_that_leaves_frees_its_place(self):
        with Running(seconds=0.1) as f:  # it alone would take a minute
            text = " ".join(f"word{i}" for i in range(200_000))[: finder.HELD - finder.ITEM]
            asker, other = f.connect([{"text": text}]), [{"text": "a " * 400_000}]
            f.until_full()
            self.assertEqual(f.ask(other), {"status": "not ready"})
            asker.close()
            until = time.monotonic() + 15
            while (status := f.ask(other)["status"]) == "not ready" and time.monotonic() < until:
                time.sleep(0.5)
            self.assertEqual(status, "ok")

    def test_an_item_and_its_label_count_beside_its_text(self):
        with Running() as f:
            most = finder.HELD // finder.ITEM
            for request in (
                [{"text": ""}] * (most + 1),
                [{"text": "ab"}] * most,
                [{"text": "", "label": "x" * finder.HELD}],
                [{"text": "x" * finder.HELD}],
            ):
                self.assertEqual(f.ask(request), {"status": "not ready"})
            self.assertEqual(f.ask([{"text": "a " * 300_000}, *[{"text": ""}] * 19_000])["status"], "ok")  # the longest there is

    def test_items_without_a_text_do_not_fill_the_memory(self):
        with Running() as f:
            f.ask(FRESH)
            before, line = f.most_memory(), b'[{"text":""}' + b',{"text":""}' * 690_000 + b"]"
            self.assertLess(len(line), finder.LINE)
            self.assertEqual(f.ask(line), {"status": "not ready"})
            self.assertLess(f.most_memory() - before, 60_000_000)


class Written(Asks):
    names = ("Лосьплантед", "Planted")

    def test_nothing_of_a_request_is_written(self):
        for given in (b'[{"text":"Planted', [{"text": "a", "Planted": 1}], [{"text": "Planted 375291234567"}]):
            self.finder.ask(given)
        self.finder.places("Лосьплантед", {"text": "Planted", "label": "fio"})
        self.assertEqual(self.finder.written(), "finder: ready\n")


if __name__ == "__main__":
    unittest.main()
