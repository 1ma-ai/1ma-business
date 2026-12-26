# Company files

`1ma-team.service` is the only writer of the company folder. People and their agents read it as
`/company`; every change goes through the socket `/run/1ma-team/sock`. The page and the agents'
command are the plugin [`1ma-team`](../../plugins/1ma-team/README.md).

`install` runs once, at the first boot of a company server, after `cloud/people/install`, which makes
the disk, the group `1ma-people` and the names file. An update brings new programs and units and
restarts the service, but makes no mounts or users.

A person's unit (`cloud/people/1ma-person@.service`) binds `files/` as `/company` and `text/` as
`/company-text`, both read-only and `noexec`, and `/run/1ma-team`. Their directories exist without the
service: while it is down or has never run, a person's 1ma starts and works, and the command and the page
answer "Company files are unavailable. Try again later."

## On disk

`/srv/company`, owned by `1ma-team`, readable for the group `1ma-people`. It is a folder of the image
that holds the homes, mounted so that no program in it starts (`noexec`), and may take up to a quarter
of that image:

| Place            | What it holds                                                           |
| ---------------- | ----------------------------------------------------------------------- |
| `files/`         | what people see                                                         |
| `text/`          | the text of documents, seen by people's agents as `/company-text`       |
| `versions/`      | `<file id>/<number>`, a hard link to every version, the present one too |
| `incoming/`      | changes being made; emptied at every start                              |
| `journal.sqlite` | files, versions, rights and one journal row for every change            |
| `dump`           | private journal snapshot for the current or last copy                   |
| `copying`        | lock shared by the snapshot request and the upload                      |
| `erased.json`    | file ids and acceptance times, kept across journal restores             |

A change is made under one lock, after the last check of the person, the folder's rights and the
version. Its rows are kept as `pending` before the first visible step, with where something leaves
and where it appears. The visible step is one rename. After a crash that rename decides: visible is
completed, anything else is taken back. That removes an entry in `versions/` only if this very change
made it (`made`): the entry of a moved file was there before.

The rights unit is a top folder. It stands on every file, folder and journal row in it. A top
folder follows its entry in `rights.json`, then its `rights` row, otherwise nobody may open it.
Root writes `rights.json` beside `names.json` under the same lock, with entries such as
`{"<unit>":{"who":[1,2]}}` or `{"<unit>":"everyone"}`. Only active numbers count. The unit
creates an empty file only before the first journal. A later missing or broken file stops requests.
Root lists live top folders with `GET /rights` and requests immediate application with
`POST /rights?unit=…`. The service checks independently every second.
A reduction restricts every directory in both trees and exchanges them for new directories.
If space runs out, new names wait until replacement succeeds. Old open files retain their bytes.
A closed folder keeps its top names through renames and trash. Between different units where
either is restricted, moving a folder returns `apart`. Moving a file requires access to both places
and the current `from` label. The named version becomes version 1 of a new file, with its own text
copy. Its journal row names the original in `old_item`. The original goes to its own trash with all
its versions. An interruption between these changes leaves both files in place.
Undo and restore never cross that boundary.
Files directly in the company folder belong to the unit `root`, which is always open. All of this
holds for `text/` too.

Deleting frees nothing by itself: the trash and old versions stay for a while (see "How long things are
kept"). So there is a reserve of 1 GB and 1,000 files (directories and copies count too):

| Change                                              | Must leave of it |
| --------------------------------------------------- | ---------------- |
| a save, a new folder                                | all              |
| an earlier version, a move, from the trash, an undo | half             |
| a delete                                            | nothing          |

A full folder that refuses saves can still be put in order, and that never takes the room a delete
needs. An undo needs half, also where it only deletes. What is announced is files, directories and
copies, not rows of the journal: one change may pass the mark by those, and the next one is refused.

A move is one rename, id and versions stay, and what is in a folder goes with it, also what is in
the trash there. The text copy leaves first and arrives last, so it is missing for a moment and
never wrong; only another ending is read again. What returns from the trash is built aside from
links to its versions and appears by one rename. A folder that becomes a top folder is open to the
same people as the one it leaves.

## Copy and recovery

Root runs one copy at a time. Hold a shared flock on `copying` before `POST /copy`
through the end of the upload. The service settles interrupted changes and starts
a read transaction under the writer lock. Saves can continue during the dump.
Use `dump` only after a 200 response. Then copy the current registry, names,
rights and `erased.json`, and upload the dump and versions. Cleanup skips a round while the lock
is held. An exclusive holder makes the request return `busy`.

Recovery requires an offline operator check of current access against the copy.
Keep sessions and sign-in stopped until recovery succeeds. With the service stopped,
install the dump as the journal without stale SQLite sidecars, restore `versions/`,
retain current access decisions and `erased.json` and create `restoring`. At startup the service checks
every version's size and SHA-256 before discarding extra versions. It reapplies erasures and rebuilds the
contents of both mounted directories with current permissions and removes the mark
on success. A remaining mark means recovery is incomplete. Documents are read again
in the background.

## Permanent erasure

Only uid 0 can call `GET /erase?item=<id>` and `POST /erase`. Preview each file separately.
Select files linked by a move together because an older copy may hold the file under either id.
GET returns `item`, `path`, `trash`, `versions` (number, time, size), `others` and a token.
Each other file shares content or a move across rights. Its `equal` pairs give the selected
and other version numbers, in that order. A folder or unknown id returns `missing`.

POST a JSON object mapping each selected id to its preview token. A copy or cleanup in
progress returns `busy`. A stale token returns `changed` before any file is accepted.
On interruption or 503 repeat the same request. The service records accepted ids in
`erased.json`, including earlier ids from moves that have already left the trash.
It finishes interrupted work on startup. A marked start requires this file.

A 200 from POST means the selected files, text copies, versions, journal entries,
undo entries and local dump are gone.
Other files stay, including identical copies. A reader already at work discards its result
and releases its stage when it ends (up to 90 seconds) or at the next start. External
backups can retain the content for about three weeks.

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

pandoc and calamine come with the bundle (`papers` fetches them, with pandoc's source and licence),
calamine is loaded inside the reader. poppler and catdoc are
Ubuntu's packages; the tests ran with `poppler-utils` 24.02.0-1ubuntu9.11 and `catdoc` 1:0.95-5build1.
The socket has no start limit (`TriggerLimitIntervalSec=0`): with one, systemd would shut it for good
when many short documents follow each other.

The table `text` is the queue. A save puts `!! not ready yet` in place before the file changes, so a
copy never shows the text of another version. Everything in `text/` can be deleted at any time: the next
start reads the documents again. While a save or an earlier version is cut off, the waiting copy may
already name the version that was coming. One that was not readable stays so until it is saved again.
Leave the directory itself in place, people's spaces hold it.

## Who asks

The caller's number is their uid minus 20000, as the kernel reports it. The names file
`/var/lib/1ma-names/names.json`, written by [the people helper](../people/README.md), says who that is:

```json
{ "7": { "name": "Anna", "state": "active", "since": "any value, new at every activation" } }
```

Anyone who is not `active` gets nothing. Every call also needs the same `since` as when its request
came in. That is checked under a shared lock on `/var/lib/1ma-names/lock`, held while a change is
made or while what a list, a file or a check answers with is selected; the bytes of a file already
selected still go out.

The group `1ma-people` opens the folder and the socket. A person's processes have it from their unit
(`SupplementaryGroups`); their account is not in it.

A removal first replaces the names file: from then on the service refuses this person, and that waits
for no lock. Then it closes their address and stops their 1ma with every process of theirs, so nothing
keeps a folder open. Then it takes the lock alone and
releases it: a change that had begun before is done by then. Only after that does the list say
`removed`. The lock file is never replaced.

## Calls

HTTP on the socket. A request has one minute. A person has two at work and 14 waiting, counted from
the moment they connect.

| Call                                      | Answer                                                         |
| ----------------------------------------- | -------------------------------------------------------------- |
| `GET /list?path&after`                    | `items`, and `next` for the following page of 1,000            |
| `GET /file?path`                          | the bytes, with the header `version`                           |
| `POST /check` `[{path, size}]`            | `files`: for each `{}` or the refusal that saving it would get |
| `PUT /file?path&from&op&chat`             | `version`; `from` is the version it replaces                   |
| `POST /folder?path&op&chat`               | `{}`                                                           |
| `DELETE /item?path&op&chat`               | `item`: id of the file or folder moved to the trash            |
| `GET /versions?path`                      | `versions` of a file, the newest first                         |
| `POST /restore?path&version&from&op&chat` | `version`: the old content is the next version                 |
| `POST /move?path&to&from&op&chat`         | `{}`; `to` is the whole new path, missing folders are made     |
| `GET /trash?after`                        | `items` with deleted `path`, last 30 days newest first, `next` |
| `POST /untrash?item&op&chat`              | `path`, where it is now                                        |
| `POST /undo?since&run&op&chat`            | how far the undo is, see below; `since` or `run`, not both     |
| `GET /undo?run`                           | the same for the undo with this number; it only reads          |

A check takes at most 100 files and 512 KB of list; more is refused with `size`. The page cuts a
choice by the same two bounds (`limits.ts` there, `PIECE` in `team.py` here). Read into memory, the
worst list of that size takes 13 MB (measured), so eight at work take about 105 MB of the unit's 256
MB.

`op` is one id for everything a person does at once, `chat` is a note for the journal and decides
nothing. A refusal is `409` with a `code`: `who`, `missing`, `exists` (with the present version, its
size, time and author), `taken`, `name`, `type`, `archive`, `skipped`, `size`, `full`, `cut`, `op`,
`time`, `run`, `call`. A fault is `503` with `unavailable`; the log names the place in the code, never a
file.

`from` is what the person saw at that place: the version of a file, or of a folder as `/list` gives
it. File labels include the number, the first eight hex digits of the id and the first eight
of the content hash so a reused number after recovery can be distinguished.
A move without it takes the current version unless it crosses rights. What comes back from
the trash goes to its folder, or to the nearest one above that is still there.

A restricted top row has `locked` and `canOpen`. Inside, `/list` includes the names in `people`.
A row of `/list` has `text`: `waiting`, `unreadable`, or nothing for a file that has its text or
needs none.

Names and types are closed by `names.py` and `refused.json`. Files that agents load by themselves
are among them; check that list again whenever the version of an agent changes.

## Undoing many changes

`POST /undo` takes back what one person and their agents changed since a moment (with its time zone, at
most 30 days ago), and nothing that anybody else did. The first call writes down what that is: every
file and folder with a journal row of this person since then, and its state before the first of them.
What happens after that call is not part of it, also when it finds nothing: the same moment then stays
empty. A moment that is still to come is refused. A call ends after 200 changes, never in the middle of
a file (one that needs three may make it 202), and says how many files and folders are `left`; the same
call goes on until there is a time in `finished`, and from then on answers the same. `finished` as
`since` takes back only what is changed later; after the clock of the machine was set back, note a new
time instead.

The answer's `run` is its number. `POST /undo?run` takes back that undo and nothing else, for the same
person and as long: whatever anybody changed since, this person's other chats too, stays and is named.
It is an undo with a number of its own.

To undo a move across rights, the original returns before the new file leaves. If the original
cannot return, both stay and `skipped` names the new file once with the reason.

Each file is brought to its state by the ordinary changes that are missing: its place, then its content,
compared by SHA-256. What was in the trash lies there again with its old content and its old place, or,
if its old folder is in the trash too, where it stood last; what lay in a deleted folder is then an entry
of its own. Of two that had one name only one can get it; the other is named. An undo
ends only when everything is at its state or named in `skipped`, with the path the person knew:

| Code      | Why it was left                                                                       |
| --------- | ------------------------------------------------------------------------------------- |
| `changed` | somebody else changed it since, or something in the folder; or anybody after the call |
| `gone`    | its folder was deleted and did not come back                                          |
| `taken`   | something else has its name                                                           |
| `filled`  | a new folder that still has something in it                                           |
| `missing` | not open to this person, or gone                                                      |

Codes of `names.py` are possible too. An undo that was cut off or refused with `full` stays half done
until the same call comes again; the refusal says how many are `left`. 3,000 files, all moved and a
third of them overwritten, took 11 seconds in 21 calls on a GitHub runner, the longest 0.8.

## How long things are kept

`clean.py`, a thread of the service, one hour after its start and then daily; a change that finds no room
wakes it. Everything stays for 30 days. After that:

| What                                               | Leaves                                                                   |
| -------------------------------------------------- | ------------------------------------------------------------------------ |
| something in the trash, with all that is in it     | always                                                                   |
| a version that was replaced and has 100 newer ones | always                                                                   |
| any other version that was replaced                | while more than 80 % of the folder is in use, the longest replaced first |
| an undo, finished or not                           | always; its number is not known any more                                 |
| the present version, one in the `cited` table      | never; the folders of a cited one stay with it                           |

The days of a version count from the moment the next one replaced it: a file from March that was
overwritten yesterday comes back. What an unfinished undo needs waits until that undo is 30 days old. The
journal keeps its rows. If everything in a full folder is younger, only a larger limit helps.

Rows leave first, at most 1,000 in one hold of the lock, and are noted in `gone`; then the files are
unlinked. After a crash the next start unlinks the rest, so there is never a version without its file.
What leaves is read by a second connection beside the work: with 300,000 versions the longest hold was
0.2 seconds.

## Tests

`pnpm run test:scripts` runs the tests in `test/`; they kill the store at every step of every change.
`test/drill.sh` needs a disposable VM: the units, a disk with quotas, employees as OS users, an invented
company of a hundred documents (`test/company.py`), Word's numbers (`test/word_numbers.py`: made-up
contracts, and files of Word itself in `test/word-numbers/`), and the page in a real 1ma. The job
`company-files` of `ci.yml` runs it.
