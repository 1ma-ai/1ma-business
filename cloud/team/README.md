# Company files

`1ma-team.service` is the only writer of the company folder. People and their agents read it as
`/company`; every change goes through the socket `/run/1ma-team/sock`. The page and the agents'
command are the plugin [`1ma-team`](../../plugins/1ma-team/README.md).

Nothing on a company server uses this yet: the units' place in the installation, the programs that
read documents, the names file, and `/company` and `/company-text` in a person's space come with the
next change.

## On disk

`/srv/company`, owned by `1ma-team`, readable for the group `1ma-people`:

| Place            | What it holds                                                           |
| ---------------- | ----------------------------------------------------------------------- |
| `files/`         | what people see                                                         |
| `text/`          | the text of documents, seen by people's agents as `/company-text`       |
| `versions/`      | `<file id>/<number>`, a hard link to every version, the present one too |
| `incoming/`      | changes being made; emptied at every start                              |
| `journal.sqlite` | files, versions, rights and one journal row for every change            |

A change is made under one lock, after the last check of the person, the folder's rights and the
version. Its rows are kept as `pending` before the first visible step. The visible step is one
rename. After a crash that rename decides: visible is completed, anything else is undone.

The rights unit is a top folder. It stands on every file, folder and journal row in it. A top
folder without a row in `rights` is closed: its directories become `0700` at the next start.
Files directly in the company folder belong to the unit `root`, which is always open. All of this
holds for `text/` too.

Deleting frees nothing: the trash and old versions stay. A save is refused while less than 1 GB
or 1,000 files would be left, so deleting always works.

## The text of documents

The text of `<path>` is `text/<path>/text.txt`. Its first line names the file, its version, the first
eight signs of the version's SHA-256 and the day it was saved. Then follow the pages, slides or
sheets, each under a line such as `== Page 3 ==`; in Excel every row carries its sheet, row and
columns. Word has no page numbers of its own, so there the headings name the place.

A line that starts with `!! ` says what is missing. Only the service writes such lines, one for each
gap, so a program can count them:

| Line                              | Meaning                                                             |
| --------------------------------- | ------------------------------------------------------------------- |
| `!! not ready yet`                | the file is saved and waits to be read                              |
| `!! Text not readable`            | no text: a scan, a password, a broken file, a limit, another format |
| `!! page not readable`            | this page is a scan; its number is also in the second line          |
| `!! no saved value in some cells` | formulas without a result, `[no saved value]` at each cell          |

| Read by       | Formats                                                       |
| ------------- | ------------------------------------------------------------- |
| pandoc        | `docx`, `docm`, `pptx`, `pptm`                                |
| calamine      | `xlsx`, `xlsm`, `xls`                                         |
| poppler       | `pdf`                                                         |
| catdoc        | `doc`                                                         |
| agents, as is | `txt md csv tsv json xml html svg eml log yaml`: no copy here |

What a reader of the copy should know: a picture inside a document is `[picture]`, and in `doc` and `xls`
it leaves no trace. Headers and footers of Word are left out. Raised and lowered digits are `89⁹⁰` and
`H₂O`, other raised text is `^(a)`, lowered `_(a)`. A percentage is a fraction (`0.2`). A cell with an
error is empty in `xls`, and so is a formula that was never calculated: there it is the same as one whose
result is an empty text. A PDF page with fewer than 200 letters under a picture of 10 square inches or
more counts as a scan; a small photograph on a page with more text than that is not noticed.

The numbers that Word puts in front of paragraphs by itself, headings included, stand in the copy of a
`docx` or `docm` as Word shows them: `2.1.3`, `(а)`, `Article IV.`. The reader counts them by the rules
in the file: numbers, Latin letters, Russian ones up to `щ`, Roman numerals. Where it is not certain, the
paragraph stays as pandoc gives it, a line of a plain list or no sign at all: other kinds of numbers
(`First`, `1st`, Chinese ones), a list whose rules are missing or broken, a document whose text or rules
take more than 16 MB unpacked, and footnotes, endnotes and bullets. After `щ` a paragraph has no number at all. A paragraph whose deletion is tracked has no number
and is not counted, as if the change were accepted. A hidden paragraph is in the copy and is counted.
Every text box counts for itself. A `doc` still has only the numbers typed by hand.

`1ma-read.socket` starts one `1ma-read@.service` for each document, one at a time, the newest file
first. It runs as the user `1ma-read` and gets the open file and nothing else: no network, no other
files, no place to write, 1 GB of memory and 60 seconds. The service takes at most 20 MB from it and
checks what it says. A document that ends its reader is tried once more after an hour of quiet. If the
socket or a program is missing, files wait and the log says so once a minute.

pandoc and calamine come with the bundle, calamine is loaded inside the reader. poppler and catdoc are
Ubuntu's packages; the tests ran with `poppler-utils` 24.02.0-1ubuntu9.11 and `catdoc` 1:0.95-5build1.
The socket has no start limit (`TriggerLimitIntervalSec=0`): with one, systemd would shut it for good
when many short documents follow each other.

The table `text` is the queue. A save puts `!! not ready yet` in place before the file changes, so a
copy never shows the text of another version. Everything in `text/` can be deleted at any time: the
next start reads the documents again. One that was not readable stays so until it is saved again.
Leave the directory itself in place, people's spaces hold it.

## Who asks

The caller's number is their uid minus 20000, as the kernel reports it. The controller's names
file `/var/lib/1ma-names/names.json` says who that is:

```json
{ "7": { "name": "Anna", "state": "active", "since": "any value, new at every activation" } }
```

Anyone who is not `active` gets nothing. Every call also needs the same `since` as when its request
came in. That is checked under a shared lock on `/var/lib/1ma-names/lock`, held while a change is
made or while what a list, a file or a check answers with is selected; the bytes of a file already
selected still go out. Whoever removes a person takes that lock alone, replaces the names file and
releases it; after that nothing of this person takes effect and nothing more is selected for them.
The lock file is never replaced.

## Calls

HTTP on the socket. A request has one minute. A person has two at work and 14 waiting, counted from
the moment they connect.

| Call                           | Answer                                                         |
| ------------------------------ | -------------------------------------------------------------- |
| `GET /list?path&after`         | `items`, and `next` for the following page of 1,000            |
| `GET /file?path`               | the bytes, with the header `version`                           |
| `POST /check` `[{path, size}]` | `files`: for each `{}` or the refusal that saving it would get |
| `PUT /file?path&from&op&chat`  | `version`; `from` is the version it replaces                   |
| `POST /folder?path&op&chat`    | `{}`                                                           |
| `DELETE /item?path&op&chat`    | `{}`; the file or folder is in the trash                       |

A check takes at most 100 files and 512 KB of list; more is refused with `size`. The page cuts a
choice by the same two bounds (`limits.ts` there, `PIECE` in `team.py` here). Read into memory, the
worst list of that size takes 13 MB (measured), so eight at work take about 105 MB of the unit's 256
MB.

`op` is one id for everything a person does at once, `chat` is a note for the journal and decides
nothing. A refusal is `409` with a `code`: `who`, `missing`, `exists` (with the present version, its
size, time and author), `taken`, `name`, `type`, `archive`, `skipped`, `size`, `full`, `cut`, `op`,
`call`. A fault is `503` with `unavailable`; the log names the place in the code, never a file.

A row of `/list` has `text`: `waiting`, `unreadable`, or nothing for a file that has its text or
needs none.

Names and types are closed by `names.py` and `refused.json`. Files that agents load by themselves
are among them; check that list again whenever the version of an agent changes.

## Tests

`pnpm run test:scripts` runs the tests in `test/`. `test/drill.sh` needs a disposable VM: the units, a
disk with quotas, employees as OS users, an invented company of a hundred documents (`test/company.py`),
Word's numbers (`test/word_numbers.py`: made-up contracts, and files of Word itself in
`test/word-numbers/`), and the page in a real 1ma. The job `company-files` of `ci.yml` runs it.
