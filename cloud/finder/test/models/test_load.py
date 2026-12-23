"""Many people at once: how long each waits, and how much memory it takes."""

import json
import re
import threading
import time
import unittest
from pathlib import Path

from real import Real
from stand_in import FRESH, answer, finder

VNNI = re.search("avx512_vnni|avx_vnni", Path("/proc/cpuinfo").read_text())
SHORT = 10 if VNNI else 15  # seconds
AGENT = 45_200  # characters of the pinned agent's own text: instructions and tools (counted in README.md)
FILE = 50 * 1024  # bytes, as the measurement counted a file: about 30,000 characters of Russian
MEMORY = 900_000_000  # bytes
PEOPLE = 24
WORDS = "the agent reads a file, runs the command and shows what has changed; open it again when a line is missing "


def body(size, name, cyrillic=False):
    """Invented text of this size in bytes that repeats nothing, with a link in every line and a person at the end."""
    word = "строка описывает работу склада и сроки поставки, см. https://example.com/part" if cyrillic else WORDS
    lines, left, own = [], size - len(name.encode()) - 1, sum(map(ord, name))
    while left > 0:
        lines.append(f"{own}-{len(lines)} {word}\n"[:left])
        left -= len(lines[-1].encode())
    return "".join(lines) + " " + name


SYSTEM = body(AGENT, "x")


ITEMS = [{"text": SYSTEM[i : i + 113]} for i in range(0, AGENT, 113)]  # tools come as many small values


def small(person):
    """As much as one of 24 may ask at the bound, in the smallest values a request has: each with the name of its field."""
    left, items = finder.HELD // PEOPLE, []
    items.append({"text": f"Please write to Bernard {chr(97 + person)} today."})
    left -= finder.ITEM + len(items[0]["text"])
    while left:
        text, label = f"{person:02}{len(items):05}", "amount"
        size = finder.ITEM + len(text) + len(label)
        if left < 2 * size:
            text = text.ljust(left - finder.ITEM - len(label))
            size = left
        items.append({"text": text, "label": label})
        left -= size
    return items


class Load(Real):
    def setUp(self):
        self.asked = {}

    def ask(self, name, request):
        """Keeps when the answer came, and what it was."""
        start = time.monotonic()
        given = answer(self.finder.connect(request))
        self.asked[name] = given, time.monotonic() - start, time.monotonic()

    def ask_until_ok(self, name, request, tries=3):
        """Asks again as the agent does: what was found stays, so each try goes on from there."""
        while (name not in self.asked or self.asked[name][0]["status"] != "ok") and tries:
            self.ask(name, request)
            tries -= 1
        self.assertEqual(self.asked[name][0]["status"], "ok")

    def together(self, requests):
        threads = [threading.Thread(target=self.ask, args=one) for one in requests]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

    def test_1_short_requests_beside_three_files(self):
        start = time.monotonic()
        self.ask("agent", [{"text": SYSTEM}])
        print("the agent's own text, cold:", round(time.monotonic() - start, 1), "s")
        files, short = {}, {}
        for name in ("Ярослав Кудряшов", "Лариса Белова", "Игорь Стрельников"):
            files[name] = [{"text": SYSTEM}, {"text": body(FILE, name, cyrillic=True)}, *FRESH]
        for n in range(15):
            short[n] = [{"text": SYSTEM}, {"text": f"Note {n}: please write to Bernard Holloway today."}, *FRESH]
        self.together([*files.items(), *short.items()])
        slowest = max(self.asked[name][1] for name in short)
        print("slowest short:", round(slowest, 1), "s; limit", SHORT, "s")
        print("files:", [(self.asked[name][0]["status"], round(self.asked[name][1], 1)) for name in files])
        first_file = min(self.asked[name][2] for name in files)
        for name in short:
            given, seconds, at = self.asked[name]
            self.assertEqual(given["status"], "ok")
            self.assertEqual(len(given["items"][1]["places"]), 1)
            self.assertLess(seconds, SHORT)
            self.assertLess(at, first_file)
        for name, request in files.items():
            self.ask_until_ok(name, request, tries=2)
            self.assertTrue(self.asked[name][0]["items"][1]["places"])

    def test_2_the_known_texts_cost_little(self):
        for n in range(5):
            self.ask(n, FRESH)
        seconds = sorted(seconds for _, seconds, _ in self.asked.values())[2]
        print("the two known texts:", round(1000 * seconds), "ms")
        self.assertLess(seconds, 1)

    def test_3_the_bound_reached_by_24_people(self):
        requests = [(n, small(n)) for n in range(PEOPLE)]
        print(PEOPLE, "people at the bound:", sum(len(items) for _, items in requests), "items")
        all_of_them = threading.Thread(target=self.together, args=(requests,))
        all_of_them.start()
        self.finder.until_full()
        self.assertEqual(self.finder.ask([{"text": "a"}]), {"status": "not ready"})
        all_of_them.join()
        self.assertEqual([self.asked[n][0]["status"] for n in range(PEOPLE)], ["ok"] * PEOPLE)
        print("slowest:", round(max(seconds for _, seconds, _ in self.asked.values()), 1), "s")
        self.memory()

    def test_4_24_people_with_the_agents_text(self):
        """All are let in: as many as this fit under the bound together, each with room for a message."""
        self.ask_until_ok("agent", ITEMS)
        room = finder.HELD // PEOPLE - sum(finder.ITEM + len(item["text"]) for item in ITEMS) - finder.ITEM
        print("room for each one's own message:", room, "characters")
        self.together([(n, [*ITEMS, {"text": body(room, f"Bernard {chr(97 + n)}")}]) for n in range(PEOPLE)])
        self.assertEqual([self.asked[n][0]["status"] for n in range(PEOPLE)], ["ok"] * PEOPLE)
        self.memory()

    def memory(self):
        peak = self.finder.most_memory()
        print("most memory:", peak // 1_000_000, "MB")
        self.assertLess(peak, MEMORY)


if __name__ == "__main__":
    unittest.main()
