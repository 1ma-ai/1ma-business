# Personal spaces

Run `/opt/company/service/bin/node /opt/company/service/cloud/people/people.mjs`
as root or connect as `1ma-entry` to `/run/1ma-people.sock`. Write one JSON
line (up to 4096 characters including newline) on stdin or the socket. Read one
JSON line. A failure has an `error` field. Keep requests and replies out of
command arguments and logs.

| verb         | other fields                                | reply fields                                   |
| ------------ | ------------------------------------------- | ---------------------------------------------- |
| admin (root) | user, name                                  | slug, invite                                   |
| admin (root) | clear set to true, and slug of the next one | none                                           |
| redeem       | invite                                      | slug, code, session for the administrator only |
| list         | session                                     | admin, people, key                             |
| add          | session, name                               | slug, invite                                   |
| link         | session, slug, standing                     | slug, invite                                   |
| remove       | session, slug                               | none                                           |
| open         | session                                     | slug, code of the administrator                |
| key          | session, key                                | none                                           |

In `list` a person is the registry's entry with `slug` and `standing`: `invited`
(nobody has used their last link yet), `joined` or `removed`. Whoever is being removed
stays what they were until all their access has ended. `key` is the gateway's `/state`, or null while the
gateway does not answer. The verb `key` hands a new AI key to the gateway, which
checks it with the vendor for up to minutes; the helper holds no lock meanwhile
and keeps nothing. Then it locks the registry, reads the session again and only
now lets the gateway save the key. Its own failures are `Key refused` and `Limit reached`.

A link or session that is no good is denied before the helper takes a lock.
`link` also finishes adding a person whose first start failed. It ends the
person's sign-ins. `standing` is what the sender saw in the list: when it is no
longer so, `link` refuses with `Changed` and changes nothing.

Only one administrator can hold the Team session. `user` is their Telegram account,
and the place belongs to it: calling admin again for that account performs the same
reset as link, and for any other it is refused with `Another person`. The registry
keeps the account beside `admin`; no answer has it. Dates are Unix milliseconds.

A handover is `clear`, then the enrollment of the next one in Telegram, then admin
with their account. `clear` ends the Team session and an unused link, and settles in
the same change of the registry who comes next: the person `slug`, who has to have
a 1ma (else `Unknown person`), or with no slug a new one, for whom there has to be
room (else `Full`). Either refusal changes nothing. Whoever had the place stays an
employee. Their 1ma goes with their own account and with no other: admin finds it by
the account, and answers `Another person` when slug and account do not fit. After
`clear` nobody has the place until admin; `clear` can be repeated meanwhile, with
another slug too.

The registry and link hashes in `/var/lib/1ma-people` survive in-place recovery.
`/var/lib/1ma-names/names.json` says who is here for
[the company files](../team/README.md#who-asks). Every change of the registry writes it
first, from what the registry will say. If the change is cut off in between, the next one
puts it right.
The helper takes a shared nonblocking lock on the backup directory, except for
remove and key. Changes to the registry and links use a separate short directory lock.
Whoever completes a removal holds a lock of that person in `/run/1ma-removals`, so
one process at a time stops them, and they cannot come back before it is through.
Operations other than list, remove and key run one at a time. The next one waits
for its turn before it takes the backup lock, so it holds up no backup and no
update. Whatever an operation waits for once it has its turn has a limit
(`limits` in `people.mjs`), 195 seconds together. The wait for the turn is what
is left of the unit's five minutes with 10 seconds to spare: 95 seconds.
Eight at once, the most the entrance sends, take 5 to 15 seconds each; if they
are all slow, the last one is told to try again.

Who asks on the socket keeps their side of it open until the answer comes. Its
end means that the sender has gone: an operation that still waits for its turn
is then not carried out, and one that has begun is finished. The entry ends it
when the browser's request ends; Caddy notices a connection that was lost
without a word after a minute.

With the backup lock held exclusively, root can run `pause` to close the doors
and hold intake, turns and automations. A busy reply restores the switches.
`putback` and the sweep restore the originals from `/var/lib/1ma-backup/held.json`
before opening each door. A new pause keeps any outstanding originals.

The boot and daily sweep completes unfinished transitions. Removals are also
completed every minute (`1ma-people-removals.timer`). That run needs no turn, starts
nobody's 1ma and reloads no addresses, because a reload closes everybody's
WebSockets; with no removal to complete it only reads the registry. Each step that
stops something has 15 seconds (`step` in `people.mjs`): one that takes longer is
repeated by the next run and holds up neither the other steps nor other people. After
them the removal waits as long for the lock beside the names, so that what the company
files had begun for this person is done. The last write of a removal waits up to 10 seconds (`limits.finish`) for the registry; a
removal that misses it is completed by the next run. Only then is a person `removed` in
`list`, and nobody is erased before that.

An interrupted operation can leave a person active without a recoverable invite, and an answer
that the entry held when it stopped is lost, whether or not its operation was
finished. Use link (or admin for the administrator) to issue a fresh one.

The helper acts only on registry entries of the form it writes itself, whose
number no other entry holds. Any other entry is left in the file and unused, and
the sweep ends as failed.

While a person's server runs, their agent can stop any process with their uid
and look at the server through its `/proc` entry. Run such a process only
inside the unit's namespaces and with a time limit, as `api` in `people.mjs`
does. After the unit is stopped this does not matter.

Homes are mounted at `/var/lib/1ma-homes`, an XFS image: its quotas need no
module outside Ubuntu's base kernel package. The [nightly backup](../backup/README.md)
reads each home as its owner in a separate unit without network access or company files.
Removed people's homes are included until erasure begins.
Each uid gets at most one twenty-fourth of the initially available blocks and
inodes. The company files are on the same image and get up to a quarter of it. The initial limits are in `limits`. The drill uses a 1 GiB image and
a 512 MiB memory maximum so the unit reaches its own cap before the slice.

## The person's 1ma

The unit runs `service.mjs person <home>` from the release that
`/opt/company/people` leads to ([release transaction](../provision/README.md#release-transaction)). Each start puts back what the
product needs: the address and ports, sign-in required, updates off, idle sessions closed
after five minutes, and the company's model, which it waits for up to a
minute. The first start also turns the plugins a company does not use off and
makes the company's agent the default; each of these is remembered once it
worked and never repeated.
Everything else belongs to the person. A setting that cannot be applied is
logged and does not stop the server. The only check that stops it is an
anonymous request that is not refused.

Once it is ready, each start also brings the plugin of [the company files](../team/README.md), and nobody waits
for it. bb builds a plugin in the plugin's own folder and a release is read-only, so the person gets
a copy, `data/1ma-plugins/<release>/1ma-team`, about 42 MB of their share. A start of the same release
installs nothing; another release brings its own copy and deletes the older ones. The next start
repeats what failed.

`/company` and `/company-text` are the company's files, read-only. No program in them starts, and
Python does not import what lies beside a script (`PYTHONSAFEPATH`).

The journal of `1ma-person@<slug>` has only fixed lines that start with `1ma:`.
The server's own output is dropped, because it can quote the person's chats.

`install` writes two files that everybody's 1ma can read: `/etc/1ma-people/host`
from `/etc/1ma-proxy.json`, and `/etc/1ma-people/limit.json` with only the token
limits of the bots' `proxy.json`.

A new link (`link` or `admin`) shuts the door, stops the server, deletes its
local token and the HTTP tokens of its plugins, starts it, ends every sign-in,
checks that none is left and opens the door. Chats stay. Whoever used a
plugin's HTTP token has to take the new one from 1ma. A link in place of `data`
or of a folder between it and such a token refuses the new link, and the server
stays stopped until an operator removes that link. A new link ends sign-ins; it
does not clean a 1ma that somebody else has programmed, for example with a
plugin that lets them in again.

To stop a renewed server and delete its tokens may take 30 seconds. An operation
waits up to 90 seconds for a new or renewed server, then up to 30 for its
sign-ins to end. Backups and updates wait for no more than the 195 seconds of
`limits`. People who are already active are never waited for.

`access.mjs` is what the helper runs in a person's unit, `tokens.mjs` what it
runs as the person while that unit is stopped, and `agent` starts their
OpenCode. `test/person.sh` prepares a disposable GitHub machine for
`test/person.mjs`, which proves this and the entrance with two people, the real
bundle, a certificate authority of its own and a model stand-in. `drill.sh`
tests the space alone, with `test/standin.mjs` in place of the server.

## The entrance

`cloud/web/install` starts `1ma-web.service`: Caddy on port 443, the only part of
the people's side that the internet reaches. The company server does not run it
yet; until `/etc/1ma-web` exists the helper leaves it alone.

The helper writes `/etc/1ma-web/Caddyfile` from the registry on every change of
people and in the boot and daily sweep. Everybody who may run gets one block:
`https://<slug>.<host>` leads to their door. The address of a removed person
shows one page, "Your access has ended", until their files are erased. `<host>`
has `/join` and `/team`; everything else there and the internal paths of a
person's 1ma answer 404. Both addresses also pass the page files, `/_pages/*`;
any other name there is 404. A request for any other host under one of these
certificates gets Caddy's empty 200 and reaches nobody.
Caddy gets a certificate for exactly the names in the file, over port 443, and
keeps it in `/var/lib/1ma-web`. A wildcard block would need a wildcard
certificate, which only a DNS challenge gives.

Caddy checks a new file before it replaces the old one. When a reload fails,
Caddy keeps the addresses it has, a new link is refused, but the old access has
already ended, a removal still counts (its door is already shut), and the next
sweep repeats the reload. If Caddy starts anew before that, it reads the newer
checked file. A reload closes the open WebSockets of everybody; bb connects
again by itself. Caddy writes no log, because its lines could hold addresses.

To a person's 1ma, a request from the entrance is a browser with that person's
sign-in cookie or nobody. This is everything bb reads to decide who asks:

| Input                                                                              | At the entrance                                                                                 |
| ---------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------- |
| `Cookie` (`bb_session_…`), a pairing code in the body of `/access/pairings/redeem` | passes: the person's own sign-in                                                                |
| `Authorization`: local token, device token, host key                               | dropped                                                                                         |
| `X-Bb-Plugin-Caller`, `X-Bb-Plugin-Token`, `X-Bb-Enrollment`                       | dropped with everything that begins with `X-Bb-`, so a mark that a later bb adds is dropped too |
| `X-Bb-Tunnel-Marker` with `X-Bb-Gate-*`                                            | dropped; no value is valid here, because a person's 1ma has no tunnel                           |
| `X-Bb-Cli`, `X-Bb-Caller-Thread`, `X-Bb-Caller-Thread-Token`                       | dropped: they name an agent as the author                                                       |
| `X-Bb-App-Surface`                                                                 | dropped: the only one bb's own page sends (`apps/app/src/lib/app-surface.ts`), a label for logs |
| `?token=` (a plugin's HTTP token), `?wsTicket=` (a device's WebSocket ticket)      | dropped from the address, so a plugin's page cannot use these two names                         |
| `X-Forwarded-For`, `-Host`, `-Proto`                                               | overwritten by Caddy                                                                            |
| `Host`                                                                             | the person's own address, or the request does not get here                                      |
| `Origin`                                                                           | passes: bb only refuses by it                                                                   |
| `DPoP`                                                                             | passes: proves nothing without a device token or a ticket                                       |
| `/internal*`, `/install.sh`                                                        | 404: for machines, not for a browser                                                            |

A plugin's route that asks for no sign-in, such as a webhook, stays open to everybody.

### The join page and the Team page

`cloud/web/entry.mjs` runs as `1ma-entry` behind `/run/1ma-entry.sock`, which
only Caddy can open. It answers with the pages (`page.mjs`) and passes what their
buttons ask to `/run/1ma-people.sock`. It has no storage, no network and no other
socket. systemd holds the socket, so requests wait while the process starts anew.
`install` writes the company's name for it to `/etc/1ma-people/company`.

The pages are drawn by the app's own parts: `cloud/web/pages/build.mjs` takes
them and the theme from the pinned `core` when the bundle is built, and names
each file by its content, so a browser keeps it for a year. `page.mjs` reads the
files when the service starts. Pages and answers are never kept.
`test/compare.mjs` compares the parts with the same parts inside the running app.

The token of a link stands after `#`, so it comes only with the button "Open".
Opening a page asks the helper nothing. A POST needs the exact `Origin` of
`<host>`, because everybody's 1ma is the same site for the browser. The Team
session is the cookie `__Host-team`, and it lasts as long as in the helper: 30 days.
A new link names the `standing` of the row that was pressed; anything but the
three values is denied. At most eight requests are with the helper at once: each
is a process, and has its place until that process ends.

That one person's page cannot act in another person's 1ma rests on bb: their
addresses are one site for the browser, so it sends the cookie, and bb refuses
the foreign origin.

## The person's model key

Every person who may run has one pair of files: the key in `/run/1ma-keys/<slug>`,
which only their unit sees, and `/run/1ma-model-people/<SHA-256 of the key>` with
their slug, which only the gateway's group can read. Adding a person, a new link
and the sweep complete the pair and drop any other mapping of that person. No
call to the gateway is needed, and it may be stopped meanwhile. Removing and
erasing a person deletes every mapping with their slug before the removal counts
as finished. Both folders are gone after a reboot; the boot sweep issues new keys.

After 30 days the sweep removes the name, home and account. The next successful
nightly cleanup erases the personal backups. The slug stays in the registry and
usage rows, and in records for the last 14 days with copies. Files and messages
shared in company folders and chats stay with the company. Downloads, sent or
quoted material and data held by the model provider remain outside this erase.
The storage provider keeps daily snapshots for about a week.
