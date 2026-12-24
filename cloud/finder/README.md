# The finder

A small program that is given texts and answers where people's data stands in them: names, addresses, phones, e-mail, dates of birth, passports, personal, tax and insurance numbers, cards, IBAN and account numbers, in Russian and English. It finds; the gateway replaces. It has no network, no disk and no key, and nothing it writes holds a character of a request.

| File                                     | What it holds                                                                  |
| ---------------------------------------- | ------------------------------------------------------------------------------ |
| `finder.py`                              | the socket, the order of work, the caches, the check of the known texts        |
| `view.py`                                | the view of a text that is searched, and the way back to the text              |
| `rules.py`, `fields.json`                | the rules for numbers, the names of fields that say what stands in them        |
| `models.py`, `models.json`               | the two models: revisions, digests of source and built files, thresholds       |
| `places.py`                              | final ranges, addresses, initials, repeats                                     |
| `known.json`                             | the two known texts; the gateway reads this file too, and only this one        |
| `build.py`, `requirements-build.txt`     | how the models are built from their public sources; not for a company's server |
| `1ma-finder.service`, `requirements.txt` | how it runs                                                                    |
| `score.py`, `gate.json`                  | the quality gate                                                               |

## Contract

One connection to the Unix socket is one request: one line of JSON in, one line out.

```json
[{ "text": "Звонил Пётр Лось" }, { "text": "29 123 45 67", "label": "phone" }]
```

```json
{
  "status": "ok",
  "items": [
    { "sha256": "…", "places": [[7, 16, "PERSON"]] },
    { "sha256": "…", "places": [[0, 12, "PHONE"]] }
  ]
}
```

An item has `text` and may have:

- `label`: the key the value stood under, exactly as it was written. The finder alone decides what it means: letter case, `-`, spaces, quotes, `*`, `:` and split letters do not matter, and a label that is in `fields.json` makes the whole value hidden. Any other label, and any label longer than 64 characters, changes nothing. Plain `name` is not in the list: it is the name of a tool or a file far more often than of a person.
- `fresh: true`: never read from a cache and never written to it. The gateway sends both known texts so.
- `identifier: true`: a function name or a call id. Only what was found elsewhere in the request is hidden in it. It has no label and is not `fresh`.

The answer holds, for every item and in the same order:

- `sha256` of the UTF-16LE bytes of the mark (`identifier` or nothing), a zero character, the length of the label in UTF-16 units, a zero character, the label and the text;
- `places`: `[start, end, type]` in UTF-16 units as JavaScript counts them, the end excluded, in order and without overlap. When a range holds an escape of JSON, a fourth value says how it reads (`\u041b\u0435\u0432` is `Лев`).

| Status      | Meaning                                                                                               |
| ----------- | ----------------------------------------------------------------------------------------------------- |
| `ok`        | the only one with places                                                                              |
| `not ready` | there is no room for the request now, or 60 seconds have passed. Ask again: finished windows are kept |
| `broken`    | a model or the reading of a text failed; see below                                                    |
| `refused`   | the request breaks the contract; `why` is one of `json`, `list`, `item`, `text`, `label`, `mark`      |

`broken` after a model did not find its known text or raised an error: the finder ends, systemd starts it with empty caches. `broken` after the rules failed on a text of this request: only this request is not answered, the finder goes on.

Room is counted in characters of texts and labels, and every item counts 50 more, because an item without a text takes memory too. All requests that are being worked on have 1,600,000 together. A request of 600,000 characters can have 20,000 items; one that is larger than the whole room is never let in.

## Known texts

Each text of `known.json` holds a name that only one of the two models finds and no rule does. The finder looks for both before it opens its socket and again after the last window of every request, or when a request is given up at 60 seconds. The two are one piece of work that nothing interrupts, and only windows finished before it began may then enter the cache.

## Numbers

A number counts by its form alone, by its check digits, or by the word, the column heading or the field name beside it. A phone, a date of birth, a passport, a personal, tax, insurance or account number counts by its form beside its word. A card and an IBAN have no such word. Without a word, a column heading or a field name the check digits of a tax, personal or insurance number, a card or an IBAN must be right.

How the signs are read, the same in a sentence, a heading, a field name and a table:

- Every space of Unicode (category Zs) counts as a space; the hyphens, the en dash, the figure dash and the minus sign (U+2212) count as a hyphen. The long dash (U+2014, U+2015) is a sign of the sentence: no number holds one.
- A tab is the border of a cell: no number holds one. A series and a number in two cells are two ranges.
- One line end, as itself or as an escape, counts as a space: a word and its number may stand on two lines, and a number may go on in the next line. Then each line has a range of its own, because no range holds a line end. This only adds to what each line gives by itself. A number that is whole above the line end does not go on below it (digits that begin with a country's code are not whole if there are nine or more and the phones of that country have more, or if those below make them as many), and a field with nothing behind its name, or with `null`, `true`, `false`, `""`, `[]` or `{}`, takes nothing from the next field. In a value that a field names a line end is read as a space and as nothing, because it may stand inside a word or a number.
- An empty line is the end of a paragraph: nothing is looked for over it.

What the rules take:

- Behind the word for a phone all groups of digits of the line are read together. Of all ways to part them the one counts whose parts look most like phones, prices, ranges, dates, hours and cards; the numbers behind this choice stand in `_part` and are set by the tests alone. So a hyphen with spaces around it may stand inside a phone (`29 611 - 22 - 33`) or before a price (`29 611 22 33 - 500 руб.`). A sum, a year or a count (`24 часа`, `15 мая`) behind a phone that is whole is no part of it, unless the two together are as long as the phones of the country whose code they begin with. A long row is read sixty groups at a time, on from its last phone, so its time grows with its length.
- In a list below the word the number of a line (`1. `, `1) `, or with a tab) and a hyphen are no part of the phone behind them, and each line may write its phone in its own way. A line that holds only a number is a phone if the word would make it one; behind a phone on the line of the word a round sum of six digits or fewer (`150000`) is none; behind the first phone any other line of another form is none, unless its number is as long as the phones of the country whose code it begins with. A digit that is glued to the phone or stands before a hyphen may be its code and is hidden with it, and so is a mobile code with a dot before seven digits (`25. 938 90 32`).
- A foreign phone may stand beside the word without its plus (`48 601 234 567`, `44 (0) 20 7946 0958`) or behind the digits for a call abroad (`00`, `011`, `8 10`): it counts if it has as many digits as the phones of the country its code names and is not written like two phones of this country (`20-20-45 39-56-93`). The word counts for each phone of a list too, in the line and below it. A price, a range of prices and a date with a year of four digits are no phone; `25-12-40` right behind the word is one. Three groups of three digits are a phone right beside the word, and a sum elsewhere or before a currency.
- A number with check digits is tried at every place, so digits in front of it do not matter. If two such numbers share digits, both are hidden. A phone with its prefix right behind a card or an IBAN is one too.
- In a table a line may hold a listed word and still be a row (`card` as a way to pay). It is only a row if another of its cells holds the number its column names, and no other words. Else it is read as both, a row and a heading: what is found in it is hidden, and the columns above it go on together with its own. If a listed word stands where the column names a person, the columns above become older ones: they still name people and addresses, and numbers in a row where the newer ones find none.
- A cell between quotes may hold a line end, as itself or as an escape. A table in a string of JSON or of a program begins and ends with the string.
- Below a line that is a word for a number and nothing else, each line that is such a number counts, down to the first that is not.
- A field of several rows is hidden row by row. In the rest of the request it counts as a whole, whatever blanks stand between its words, or by a number or a name that was found in a row. A row counts there too if it is a number itself, or a name of two or more words: by the field's name, or by a word of it that is in a name found anywhere in the request. Another row alone does not count.

What they leave, as decided: groups of digits that could be any numbers when no word stands beside them (`234 56 78`, `29 555 11 22`, `1 415 555 2671`); a number, or a word and its number, over more than one line end; a phone with dots written like a date (`25.12.40`); nine digits in threes before a currency (`601 234 567 руб.`), which are read as a sum; in a list whose lines have other words behind the phones, a line with words of its own but without a number or a hyphen that writes its phone in another way than the first; a name below a line that only says `ФИО` or `Name`, unless a model finds it.

- Tax number of a person in Belarus: resolution of the tax ministry of 31 December 2003 No. 127 (national register 8/10603), points 16–20 and appendices 2 and 3, [as printed](<https://pravo.by/pdf/2004-38/2004-38(010-043).pdf>). Its example 1 gives the printed check digit. Its example 2 does not: the printed terms add up to 950, not to the printed 936, so the digit is 4 and not 1. Do not test with it. The regulation mixes Latin letters with Cyrillic ones that look the same; the rule takes both.
- Personal number in Belarus: the last digit is the sum of the characters before it with the weights 7, 3, 1 in turn (A is 10, Z is 35), by the remainder of ten: the rule of travel documents (ICAO 9303, part 3). No page of an authority with this rule could be opened. Two open programs hold it, each with its own tests: [one](https://github.com/kirit0s/belarus-passport-personal-number-validator/blob/df48c3c/src/index.ts) and [another](https://github.com/aquahitt/by-data-tools/blob/6793675/src/core/checkDigit.ts), which names the act of the interior ministry of 18 October 2011 No. 345.
- Insurance number in Russia: numbers up to 001-001-998 have no check digits, so they count only beside their word, under their column heading or behind their field name.
- Insurance number in Belarus: it is the identification number of the passport, by the [rules of individual accounting](https://ssf.gov.by/uploads/folderForLinks/pravila-v-redaktsii-psm-945-ot-30122022.pdf) (resolution of the Council of Ministers No. 837 in the version of 30 December 2022 No. 945) and the page of the fund [for the insured](https://ssf.gov.by/ru/zastrax-litsu-ru/). People without such a number get one from the fund. So one rule serves both numbers. The site of the fund did not answer while this was written: its words are known from search results only.

## On the server

- The program lies in `/opt/1ma-finder` with `python/` (a virtual environment with `requirements.txt`, installed with `--no-deps --require-hashes`) and `models/`, where it looks for the weights: `ru/` and `en/`, four files each. The socket is `/run/1ma-finder/finder.sock`, for the user and the group `1ma-finder`.
- onnxruntime reports about the machine and the models to its maker unless `ORT_DISABLE_TELEMETRY` is set before it is imported; `models.py` sets it. In the unit there is no network anyway.
- `MemoryMax=900M` is 944 million bytes; the test allows 900 million.
- `Restart=always` does not help after five failures within ten seconds: systemd then gives up, and the health check has to start the unit again.

## Tests

- `test/plain`: without models, a stand-in takes their place. They run in the repository's `check` through `scripts/lib/finder.test.mjs`, or one file at a time with `python3 -B`.
- `test/models`: `FINDER_MODELS=<directory> python -B test/models/test_texts.py`. Without the directory they fail.
- `test/unit`: as root on a machine that is thrown away. A drop-in starts `probe.py` in the finder's place, so its attempts to reach the network and to write a file are made inside the unit; the same program outside the unit succeeds in both.
- The load test uses 45,200 characters for the agent's own text. These are upper bounds worked out from the source of the pinned agent (OpenCode 2.6.4), not a count of a real request: at most 23,000 for the tools with their schemas, 4,200 for `execute`, about 8,000 for the instructions, and 10,000 allowed for ours and the list of skills.

All people in the tests are invented.

## The gate

```sh
python -B score.py <directory of a set> <directory of the models> <file for the misses>
```

A set is `ru.txt`, `en.txt` and `kinds.json`. A text begins with a line `=== id | kind`; a value is written `{{TYPE:value}}` when it must be hidden and `{{TYPE?:value}}` when it may be. `kinds.json` has four lists of rows with `id`, `lang`, `start`, `end` (characters of the text without marks) and `value`:

| List        | One row for              | More fields                                                            |
| ----------- | ------------------------ | ---------------------------------------------------------------------- |
| `labels`    | every name               | `kind`; `counts`: `N` (all names), `O` (ordinary full names); `o_form` |
| `addresses` | every address            | `postcode`; `may_stay`: ranges of the value that count as neither      |
| `numbers`   | every number             | `type` (as in the mark), `format`, `place`, `may_stay`                 |
| `stay`      | what must not be changed | `kind`                                                                 |

A value is judged by its runs of letters and digits: every run must be hidden whole. The scorer first compares the set with the composition in `gate.json` and refuses another one before anything is asked. It also refuses a set in which an id stands twice in one language, a row has a place outside its text or does not stand on a mark of its type, a row of `numbers` has no `type`, two rows of a list share a character, a row of `stay` shares a character with a mark, `may_stay` is not a list of `[start, end]` inside the value of an address or a number or leaves nothing to judge, a clean text has a mark, or a mark that must be hidden has no row. Then every text is one request to a finder of its own. It prints `PASSED` or `REFUSED`, the reasons and the counts, without a word of the texts; the misses go into the file, each with the language and the id of its text.
