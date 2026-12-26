# Company VM backups

The verified company bundle installs these scripts under `/opt/1ma-backup` on Ubuntu 24.04 with the distribution restic package. The [controller](../controller/README.md) creates a separate Storage Box sub-account per generation, stores both random passwords in its private database and sends the profile through pinned SSH stdin. The installer writes `/etc/1ma-backup.env` and the host pin in `/etc/1ma-backup.hosts` as root, mode 0600. It initializes a [restic SFTP repository](https://restic.readthedocs.io/en/v0.16.4/030_preparing_a_new_repo.html#sftp) relative to that account's home. SSH asks the private helper for the password. Diagnostics and command arguments carry no passwords.

## Nightly copy

Run `systemctl start 1ma-backup` as root. The systemd timer schedules it daily. The three paths in `paths.json` cover the service home (including the server database, plugin data and attachments), private worker homes and workspaces, and proxy state (including the vendor key and usage ledger). Keep all three trees private to their trusted services. Release files, worker payloads, top-level caches, temporary writes, sockets and SQLite sidecars stay out. Provisioning supplies software, machine identity, worker credentials and managed configuration including the matching proxy policy and bot token on a replacement VM.

Each [SQLite online backup](https://sqlite.org/backup.html) captures a consistent database while the service runs. Different databases and ordinary files can reflect different instants. A matched pre-update snapshot still needs the controller to quiesce writers. Allow local disk space for a full private staging copy.

The snapshot records the VM hostname. [Retention](https://restic.readthedocs.io/en/v0.16.4/060_forget.html) groups by the nightly tag so changing staging paths and replacing a VM do not reset the 14-day policy. Only a published company copy, a verified registry and successful cleanup (including a silent error channel from prune) replace `/var/lib/1ma-backup/last-success` with Unix seconds. A nonzero exit emits a fixed code.

The service holds a shared lock on its state directory. It saves the registry separately, verifies it by reading it back and publishes the first night record before expiring older copies. Link hashes and certificates stay out. Each home then streams directly to restic as a tar archive under its own account, with no excluded paths. Sockets and SQLite's shared-memory index stay out. New link and Remove remain available.

`homes.json` records attempts and the last complete copy of each home. The service tries the least recently attempted home first and retries failed homes once at the end. A failed home keeps its last good copy. The journal identifies it by slug and reason. A final night record includes newly saved homes. Only company IDs with readable night records are offered for recovery. A record and its home entries carry the respective release commit times.

People marked `erasing` in the verified registry leave `homes.json` before the first record. Cleanup forgets every snapshot with their exact personal tag, including IDs in retained records. Those records remain readable.
Cleanup requires silent error channels from its inventories, forgets and `prune --max-unused 0`. After cleanup the service marks each person whose home and account are gone `erased` before updating `last-success`. A failed cleanup or incomplete erasure leaves that timestamp unchanged. Other homes are still copied and pending erasures are tried again the next night.

Restoring an empty, stopped home temporarily raises its installed space and file limits by one eighth for XFS reservations and resets them on exit, so repeat an interrupted restore from the start before starting the home.

## Recovery on the current VM

Use the [owner operations](../../plugins/1ma-cloud/README.md). `recover-data` runs under systemd with the state directory locked exclusively. A newer release's copy is refused before services stop. Personal homes stay in place. The recovery stops the health timer and any running probe, blocks automatic service starts across reboots, stops the server and proxy and moves current trees into `/var/lib/1ma-backup/previous`. Allow room for the old and restored trees together. After verification and before publication the recovery sets the Bots intake gate and expires pending outward cards in one transaction on the restored copy, and creates the file `unproven` in the same directory. While it is there, the server lets messages go on, or sends the administrator a link, only if the person enrolled with the bot is the administrator of the company's people registry, which stays in place. Otherwise it answers `confirm_responsible`; follow the [owner's steps](../../plugins/1ma-cloud/README.md#backup-and-recovery). The match, or a new enrollment through `change-responsible`, removes the file. Never delete it by hand. A rollback does the same. Only healthy service starts release the saved trees. The health timer starts again even on failure.

Recovery and rollback keep the current proxy usage database and its SQLite journal when present. This retains spend recorded since the snapshot. Other databases and the vendor key return to their copy time.

A failure before publication puts the complete live trees back and restarts the services. The command still reports failure, and `unproven` can stay: the bot answers meanwhile, and `resume` clears the file or answers `confirm_responsible`. A copy whose intake cannot be held is refused before publication. Retry with a verified snapshot. With `update.json` present the night, recovery and offline restore refuse. The next update uses its source release to finish returning the company and the named homes. It reads every home checkpoint through to the end and verifies the company copy before emptying any home. A failure leaves the record in place.

On a repeated recovery, each original directory already in `previous` stays there. The corresponding partial replacement is discarded and each remaining original moves once. A successful retry of manual recovery retains the saved directories for inspection until an administrator archives them. Recheck access and external actions with the owner before resuming.

## Offline restore primitive

Fence the old VM. Provision the same release, accounts and managed configuration. Keep `company.service` and `1ma-proxy.service` stopped and the timer disabled throughout recovery. Run `restore latest /` as root, or supply an unambiguous snapshot ID prefix and an existing target root. Use a fresh target with absent or empty data directories on the same filesystem as its backup state directory.

Recovery resolves the full snapshot ID before fetching, verifies the restored contents in private staging and checks the services again before publishing the three directories. As in a recovery, messages stay paused and the file `unproven` waits for `resume`. The target's `/var/lib/1ma-backup/restored-from` contains JSON fields `snapshot` and `time` (Unix seconds). If recovery fails, keep services stopped and inspect the target before retrying. Publication is atomic per directory only.

A [failed upload](https://manpages.ubuntu.com/manpages/noble/man1/restic-backup.1.html) can leave a partial snapshot. Recovery checks the staged entry count as well as running restic verification. The night record identifies the successful upload even if a later upload failed.
