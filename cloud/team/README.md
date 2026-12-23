# Company files

`1ma-team.service` is the only writer of the company folder. People and their agents read it as
`/company`; every change goes through the socket `/run/1ma-team/sock`. The page and the agents'
command are the plugin [`1ma-team`](../../plugins/1ma-team/README.md).

Nothing on a company server uses this yet: the unit's place in the installation, the names file
and `/company` in a person's space come with the next change.

## On disk

`/srv/company`, owned by `1ma-team`, readable for the group `1ma-people`:

| Place            | What it holds                                                           |
| ---------------- | ----------------------------------------------------------------------- |
| `files/`         | what people see                                                         |
| `versions/`      | `<file id>/<number>`, a hard link to every version, the present one too |
| `incoming/`      | changes being made; emptied at every start                              |
| `journal.sqlite` | files, versions, rights and one journal row for every change            |

A change is made under one lock, after the last check of the person, the folder's rights and the
version. Its rows are kept as `pending` before the first visible step. The visible step is one
rename. After a crash that rename decides: visible is completed, anything else is undone.

The rights unit is a top folder. It stands on every file, folder and journal row in it. A top
folder without a row in `rights` is closed: its directories become `0700` at the next start.
Files directly in the company folder belong to the unit `root`, which is always open.

Deleting frees nothing: the trash and old versions stay. A save is refused while less than 1 GB
or 1,000 files would be left, so deleting always works.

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

Names and types are closed by `names.py` and `refused.json`. Files that agents load by themselves
are among them; check that list again whenever the version of an agent changes.

## Tests

`pnpm run test:scripts` runs the tests in `test/`. `test/drill.sh` needs a disposable VM: the unit,
a disk with quotas, employees as OS users, and the page in a real 1ma. The job `company-files` of
`ci.yml` runs it.
