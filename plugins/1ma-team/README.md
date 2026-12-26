# Company files

The page **Company files** and the command `1ma files` for the service in
[`cloud/team`](../../cloud/team/README.md). The plugin decides nothing: every rule and right is
checked by the service. It is useful only on a company server, where
[every person's 1ma](../../cloud/people/README.md#the-persons-1ma) installs it by itself.

| Command                                             | What it does                                                        |
| --------------------------------------------------- | ------------------------------------------------------------------- |
| `1ma files get <path>`                              | copies a file into the current folder, prints its version           |
| `1ma files put <copy> <path> [--from <version>]`    | saves; replacing needs the version `get` printed                    |
| `1ma files rm <path>`                               | moves a file or folder to the trash                                 |
| `1ma files mv <path> <new path> [--from <version>]` | renames or moves; with `--from` only that version                   |
| `1ma files undo --since <time>`                     | takes back all that this person and their agents changed since then |
| `1ma files undo --run <number>`                     | takes back one earlier undo and nothing else                        |
| `1ma files undo --skipped <number> [--page <n>]`    | shows what that undo did not take back; changes nothing             |

The command reads and writes files where the person's 1ma server runs, not on another machine
connected to it. `get` copies under a name of its own, `.company-file-…`, and puts the whole copy in
place with a hard link, so it never replaces or removes a file it did not make. In a folder whose
disk has no hard links it copies nothing and answers with the system's error, such as `EPERM`.

`undo` asks the service until everything is done, prints the command that takes the undo itself back and
lists what was not taken back and why, 200 at a time; the last line is the command that shows the next ones.
If it is cut off, the same command goes on.

Agents get one instruction about the folder and the text of its documents (`strings.ts`).

On the page, rename files and folders, move files, restore versions and undo a deletion or restore from Trash.

A document without readable text says "Text not readable" on its row. While the service still reads
one of the open folder, the page looks again every 5 seconds.

On the first install the page is added to the person's sidebar. Whoever hides it keeps it hidden.

## How an upload travels

The page sends a file as it is, with the header `content-type: application/json`. bb refuses other
types on a signed-in route, because a foreign site can send those without asking the browser first;
the header is only that check, nobody reads the body as JSON. If bb ever does, the test
`cloud/team/test/page.mjs` fails with 100 MB of random bytes. The way out is then a route that may
declare its own content type, or the file in pieces as JSON.
