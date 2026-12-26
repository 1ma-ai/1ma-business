# Company controller

Run the controller inside the same Linux environment as the owner's 1ma so they share loopback. Agents must be unprivileged, with no sudo, access to the controller account or write access to installed code and binaries. Use a dedicated hosting project with the controller as its only writer. Require a stable outbound IPv4 address, Linux x86-64, OpenSSH, OpenSSL, curl, xz, and the [WP1 host tools](../bundle/README.md). Install the [owner plugin](../../plugins/1ma-cloud/README.md) first, also at an update: it accepts only the states and alerts it knows.

## Installation

For both installation and updates, start in a trusted root shell. Clone a fresh copy under a root-owned directory and check out the approved full commit SHA. Never run an installer handed over in an agent's checkout. The installer checks ownership and permissions on its source files and every ancestor before copying, but cannot protect itself against edits before it starts. From that checkout run the installer with the actual egress address, unprivileged 1ma account and absolute CLI path. The installer does not need sudo or systemd.

```sh
umask 077
checkout=$(mktemp -d /root/control.XXXXXXXX)
gh repo clone 1ma-ai/1ma-business "$checkout" -- --no-checkout
cd "$checkout"
git checkout --detach "$approved_sha"
test "$(git rev-parse HEAD)" = "$approved_sha" || exit 1
cloud/controller/install "$egress_ipv4" "$service_user" "$cli"
```

By default the installer downloads the official Node 24 and GitHub CLI Linux archives and checks pinned SHA256 digests before extracting the binaries into /opt/1ma-control/bin. The CLI is used for promotion and shipped to company servers to verify attestations. To supply administrator-managed standalone binaries instead, append the absolute paths to Node 24 and gh, in that order. Each binary and its parent directories must be root-owned with no symlinks or group or other writes. Node must support node:sqlite.

Enter the hosting key at the hidden prompt. Repeating the command updates and restarts the controller without rotating keys or resetting the cap. The installer waits for an authenticated list response before running the settings commands as the 1ma user. Only the loopback URL and a scoped token go to 1ma. Infrastructure credentials stay under /var/lib/1ma-control, mode 0700. The hosting token also manages DNS in that project. Persist this directory and the installation across environment restarts.

## Backup storage

Use a dedicated Storage Box in the controller's project. The [Hetzner API](https://docs.hetzner.cloud/reference/hetzner) accepts the same read/write project token at `https://api.hetzner.com/v1`. Before setting a release, add `storage` to the private config with numeric `id` and `hostKey` containing the independently verified OpenSSH Ed25519 public key for port 23 (algorithm and base64 only). Confirm the same pin for sub-accounts. Enable SSH Support and External Reachability for the main account and authorize the controller's `/var/lib/1ma-control/storage-key.pub` on it. Keep the private key only on the controller. [Storage Box SSH](https://docs.hetzner.com/storage/storage-box/access/access-ssh-rsync-borg/) is needed to remove a directory after deleting its sub-account. Reserve the `company-<generation>` names exclusively for this controller. Do not rename or move them.

The controller reserves both passwords before submitting the sub-account request, then records its ID, username and host before installing the VM. Back up the private controller state separately. The seven-day power-off window keeps these records and the repository intact. On expiry the controller verifies the VM identity and power state and deletes the server first. Then it checks the account and directory against the generation, revokes the account and removes only that directory through pinned SSH. Without SSH Support and External Reachability on the main account the directory stays and the order remains in removal. Use the same storage configuration until all generations are retired.

**Gate B checklist**. Enable a snapshot plan on the main Storage Box. Verify a snapshot exists and the company sub-account cannot remove it. Check recovery of the controller state from a separate backup before relying on VM backups.

## Startup

Have the environment's startup run `/opt/1ma-control/start` once as root at boot. It drops privileges to 1ma-control, takes an exclusive lock and supervises the controller in the foreground, restarting it five seconds after an exit. A host with systemd can use a thin unit with the same command as ExecStart. The installer starts it for the current session and logs to /opt/1ma-control/controller.log. To stop it manually, run `/opt/1ma-control/start stop` as root.

## Release

A fresh installation cannot buy until a release is promoted. Configure the GitHub CLI under the controller account with a fine-grained token for `1ma-ai/1ma-business` only. Grant **Actions → Read-only** for workflow runs and artifacts and **Contents → Read-only** for the checkout. Set up storage, a whole domain as a primary DNS zone in the same project, policy and canary in private config.json and restart the controller. Example fields with illustrative prices and an inert endpoint follow.

```json
{
  "zone": "setup.example",
  "policy": {
    "provider": "Example",
    "endpoint": "https://model.example/v1/chat/completions",
    "model": "example",
    "context": 8192,
    "input": 100,
    "output": 300,
    "limit": 100000000
  }
}
```

Input and output prices are nanodollars per token. Limit is monthly nanodollars. Follow the [proxy contract](../proxy/README.md) for maximum combined context and provider billing. The model key stays on the company VM. The controller checks the policy using the proxy code. The runtime checks the pins at startup. Agents cannot change the cap.

For each release run `1ma cloud promote <run-id>` from an owner task. The controller checks that the specified run is a successful main push of ci.yml, selects its head SHA and downloads company-linux-x64. It computes both SHA256 digests locally. The trust check comes from verifying each subject against the GitHub attestation, workflow, ref and source SHA, running the service inventory check and matching the worker digest against the manifest inside the verified service. There is no independent digest feed. A different build for an already stored commit is refused. GitHub keeps the artifact of a main run for one day and every promotion downloads it, so once it is gone a revision that is not in the release store is promoted after a rerun of its whole run, while a revision that is in the store cannot be promoted again (its rerun is a different build) and its code returns as a new commit on main whose run is promoted.

The files of a server's first boot come from the controller itself and everything else from the promoted build. The build's manifest has a digest of its own copy of these files, and `create` answers `no_release` unless it equals the controller's. After an update of the controller, promote the build of the same commit first. If the promoted build is the newer one, update the controller.

After verification the controller records the selected pins in SQLite. They take effect immediately for new orders and updates and override any legacy `release` in config.json on restart. Promotion and rollout exclude each other. Use `1ma cloud rollout` to apply the selected build.

## Contract and recovery

POST /v1 on loopback with a bearer token. JSON contains op (list) or op and company (status, delete, restore). Create also needs requestId, cents and the approved international phone number. Status for an absent company quotes a German CX33 with IPv4, monthly net euro cents. The agent asks the owner in 1ma before purchase or deletion. The API does not authenticate that conversation. The controller enforces the cap (default 5), fresh price check, idempotency and seven-day restore window even if an agent skips the question.

SQLite retains request IDs after removal. The controller checks that both German locations have the same total price and reserves the order before purchase. Only a definite refusal in nbg1 allows one attempt in fsn1. If both refuse, the slot is released and that ID stays rejected. Follow the [purchase retry instructions](../../plugins/1ma-cloud/README.md) for a fresh ID. Ambiguous responses are reconciled by generation label. Unknown results, including timeouts and 5xx responses, continue to occupy a slot. If a submission never appears, an administrator must reconcile it with provider inventory before repair. Never clear a reservation on timeout or restore a stale database without checking inventory.

Off servers retain their disks, occupy a slot and [remain billable](https://docs.hetzner.com/cloud/billing/faq/). The seven days start after confirmed power-off. A restore cancels removal. The controller rechecks generation and provider ID before destruction. See [VM provisioning](../provision/README.md). Permanent removal also revokes storage access and removes the generation's backup directory. A failed cleanup stays in removal for reconciliation and is tried again.

A server is gone when the provider has none with the generation's label and none with the order's ID. Two answers that differ, an incomplete one or an error change nothing. The controller looks at every reconciliation, for a failed order every minute and for an active one every minute from the third unreadable sample on, unless an owner's operation runs. Once a server is gone its names are deleted, the state becomes `gone` and one alert is sent. The backups, the bot token and the slot stay. `restore` changes nothing. `delete` starts the seven days after which the backups are removed. An order that is already off or in removal keeps its deadline and needs no server for the rest. Follow [Lost server](../../docs/runbooks/cloud-pilot.md).

## Company operations

An active order carries the expected provider ID, address, generation, host key, template and settings. The controller checks the generation against provider inventory and compares the ID and address before each call. Only one VM operation runs per company at a time. A busy company returns `busy`, an ineligible one returns `inactive`, and an unavailable VM or unrecognized reply returns `unavailable`. Check status after an ambiguous failure before retrying a change. `ai_key`, `admin_link`, `change_responsible` and `resume` also carry a number that is higher than the last one of the order. The server runs these commands one at a time and answers `busy` to a number that is not higher than the last it has seen. If the clock ran ahead before a controller came back from its own backup, that lasts until the clock has caught up: with no command running, delete `/var/lib/1ma-backup/request` on the server. The original seven-day restore operation only powers a VM back on.

The [operator commands](../../plugins/1ma-cloud/README.md) use the same POST endpoint. Replace CLI hyphens with underscores for the op value. The snapshots operation returns up to 100 newest full IDs and Unix times. The recover_data operation accepts an optional snapshot (a full ID or latest). Diagnostics accepts an optional `lines` count. Both create and change_responsible accept `phone`, change_responsible also the `address` of a person's own 1ma. Never send settings, a port, a destination or a release. The v1 profile uses the built-in team assistant and the bundle's provider and update settings. The order's settings object can also specify managed 1ma-bots values for chainLetters, hourlyLetters and autoCompleteHours. Changes to config.json affect new orders.

The audit table has one row per authenticated JSON call. Its actor is the authenticated owner-plugin principal shared by CLI and tools. It cannot identify a human behind that token. Fields are actor, timestamp in milliseconds, opaque company ID, operation and outcome. A pending row after a crash means the outcome is uncertain. Invalid calls are recorded as refused without copying arbitrary input.

Keep each operator key under the controller account alongside the database. Newly provisioned VMs authorize a unique key per generation. Existing WP4-only VMs lack the new forced command and need reprovisioning before these operations work. Use a release with the matching Bots operator RPCs.

## Telegram onboarding

The plugin consumes one secret form and sends add_token over authenticated loopback. The controller verifies getMe and stores tokens in the private SQLite database (0600). A bot ID may enter the pool only once. List returns companies and freeTokens. Status includes freeTokens and the current username and pairing code while enrollment is pending. The database reserves a token and an order in one transaction. Explicit refusal returns the token. Ambiguous purchases keep it. Final deletion retires the identity permanently.

A generation gets two DNS A records under the configured zone, its own name and `*.` below it for everybody's own 1ma. They are retained through power-off. At final removal, or once the server is found to be gone, both are deleted, and the server's address is released only after their time to live. A name is deleted only when that address is its only value. One that points elsewhere by then is left as it is. One that has another address besides stays whole, and the order stays as it is until an administrator settles the name. No name is deleted while the zone still has an action running. The firewall `1ma-company` accepts SSH from the controller and TCP 443 from anywhere; it is in force before a server is bought. Enrollment is checked once per minute. For a company without its own key, the owner can use `1ma cloud ai-key <company>`. The controller forwards the key in the `ai_key` operation over the generation-bound SSH channel on stdin. The VM calls the gateway’s root-only socket. Only the result reaches the audit log.

## Watcher

Every minute the controller reads status directly over each active generation's pinned SSH connection with a 20-second deadline. It monitors paused companies too and discards reads overlapping owner operations. Enrollment and access credentials stay outside alert records.

SQLite keeps the consecutive miss count, newest sample time and open incident reference per generation. Three unreadable samples open an incident. One red sample or a status over 180 seconds old opens it immediately. A new failing check opens another alert with the current checks. Only a newer green sample closes the latest alert. The authenticated loopback operation `{"op":"alerts","after":0}` returns up to 20 transitions in ascending ID order. Pass the last processed ID as the next cursor. This service operation is internal to the owner plugin. Alerts use the opaque company ID, Unix seconds and closed sets of check codes. A close repeats the opening codes and time.

Separate one-time alerts report deletion requests, the start of permanent removal, a server that is gone, failed provisioning and purchases unconfirmed after 15 minutes. The first notice gives the earliest removal time, seven days after the request. Confirmed shutdown starts the full seven-day window. Check status for the final deadline. After enrolment the controller asks the server for the administrator link by itself. If the link was certainly not sent, it tries again a minute later. While the server is busy or its messages are paused, it goes on asking. The third other such try, or a refusal that waiting cannot end, stops the tries and sends an alert. A try whose answer was lost is never repeated, also after a restart, and has its own alert. `admin_link` asks for a new link.

## Staged updates

Set `canary` in the private config to the opaque ID of an active test company. On startup it removes unreferenced promoted directories. It retains the selected revision and every current and rollback revision of companies still in the fleet, including powered-off companies and pending orders. Check that the release store and the VM have space for both builds and a restore. The controller checks the promotion pins and both file digests again at install and before applying a change. The VM independently verifies the attestation at staging and the sealed local inventory before each switch.

The [operator commands](../../plugins/1ma-cloud/README.md#release-changes) use `update` and `rollback` with a company, or `rollout` alone. Rollout requires an active canary, visits it first and then the other active companies alphabetically, one at a time. It returns one fixed result per visited company and stops at the first error. A second rollout returns `busy`. The current release and the previous promotion pins belong to each order. Individual updates cannot override the selection.

A lost connection can leave the outcome unknown. Check the actual release, intake and health against the order before any retry. If they disagree, have an administrator reconcile the order and VM from the private release store and rollback record. Older VMs without the versioned layout and generation-specific apply command require fresh provisioning.
