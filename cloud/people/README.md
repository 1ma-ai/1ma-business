# Personal spaces

Run `/opt/company/service/bin/node /opt/company/service/cloud/people/people.mjs`
as root or connect as `1ma-entry` to `/run/1ma-people.sock`. Write one JSON
line (up to 4096 characters including newline) on stdin or the socket. Read one
JSON line. A failure has an `error` field. Keep requests and replies out of
command arguments and logs.

| verb         | other fields                                                | reply fields                                   |
| ------------ | ----------------------------------------------------------- | ---------------------------------------------- |
| admin (root) | name for a new administrator or slug for an existing person | slug, invite                                   |
| admin (root) | clear set to true before a handover                         | none                                           |
| redeem       | invite                                                      | slug, code, session for the administrator only |
| list         | session                                                     | admin, people                                  |
| add          | session, name                                               | slug, invite                                   |
| link         | session, slug                                               | slug, invite                                   |
| remove       | session, slug                                               | none                                           |

Only one administrator can hold the Team session. Calling admin again for that
person performs the same reset as link. The entrance must finish enrollment
before calling admin after a handover. Dates are Unix milliseconds.

The registry and link hashes in `/var/lib/1ma-people` survive in-place recovery.
The helper takes a shared nonblocking lock on the backup directory, except for
remove. Changes to the registry and links use a separate short directory lock.
The boot and daily sweep completes unfinished transitions. An interrupted
operation can leave a person active without a recoverable invite. Use link
(or admin for the administrator) to issue a fresh one.

While a person's server runs, their agent can stop any process with their uid
and look at the server through its `/proc` entry. Run such a process only
inside the unit's namespaces and with a time limit, as `api` in `people.mjs`
does. After the unit is stopped this does not matter.

Homes are mounted at `/var/lib/1ma-homes`, an XFS image: its quotas need no
module outside Ubuntu's base kernel package. Stage a copy outside that mount
under `/var/lib/1ma-staging` as the person's uid, preserving symbolic links.
Each uid gets at most one sixteenth of the initially available blocks and
inodes. The initial limits are in `limits`. The drill uses a 1 GiB image and
a 512 MiB memory maximum so the unit reaches its own cap before the slice.

The person API in `standin.mjs` and the model key files under `/run/1ma-keys`
are temporary. The drill supplies the gateway on host loopback. Backup erasure
returns false until the backup package implements it, so local deletion leaves
the record in `erasing`.
