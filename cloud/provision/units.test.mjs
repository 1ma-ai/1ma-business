import { test } from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";

// In a mount namespace of its own, so nothing of the machine is touched. A hosted runner
// lets only root make one. No systemd runs there: the links are made by the real
// systemctl, and a file in /run/active stands for a unit that runs.
const own = process.env.GITHUB_ACTIONS ? ["sudo", "unshare", "-m"] : ["unshare", "-Urm"];
const prepare = `
set -euo pipefail
units=$1
mount -t tmpfs none /run
mount -t tmpfs none /opt
mount -t tmpfs none /etc/systemd/system
mkdir -p /run/bin /run/active /opt/company/releases
cat >/run/bin/systemctl <<'SH'
#!/bin/bash
set -euo pipefail
shopt -s nullglob
verb=$1; shift
case $verb in
enable | disable) exec /usr/bin/systemctl --root=/ "$verb" "$@" ;;
is-active) test -e "/run/active/$2" ;;
start) status=0; for unit; do if test -e "/run/broken/$unit"; then status=1; else touch "/run/active/$unit"; fi; done; exit $status ;;
stop) cd /run/active; for unit in $1; do rm "$unit"; done ;;
*) exit 64 ;;
esac
SH
chmod +x /run/bin/systemctl
PATH=/run/bin:/usr/bin
system=/etc/systemd/system
# A release holds one timer and one service of the company, one timer of the people, and
# what the test adds.
release() {
  mkdir -p /opt/company/releases/$1/service/{cloud/{backup,people,web},team}
  cd /opt/company/releases/$1/service
  printf '#!/bin/sh\n' >cloud/people/limits
  chmod +x cloud/people/limits
  touch cloud/backup/restore.conf
  timer cloud/web/page.timer
  timer cloud/people/list.timer
  printf '[Service]\nExecStart=/bin/true\n' >team/read@.service
}
timer() { printf '[Timer]\nOnCalendar=daily\n[Install]\nWantedBy=timers.target\n' >"$1"; }
company() { ln -sfnT "releases/$1/service" /opt/company/service; }
people() { ln -sfnT "releases/$1" /opt/company/people; }
link() { "$units" link >/run/said; sort /run/said | paste -sd' '; }
leads() { for unit; do realpath --relative-to=/opt/company/releases "$system/$unit"; done; }
`;

function run(script) {
  const [command, ...args] = own;
  const units = fileURLToPath(new URL("units", import.meta.url));
  const done = spawnSync(command, [...args, "bash", "-c", prepare + script, "test", units], {
    encoding: "utf8",
    timeout: 30_000,
  });
  assert.equal(done.status, 0, done.stderr);
  return done.stdout.trimEnd().split("\n");
}
const options = { skip: process.platform !== "linux" };

test("units lead into the release, and a second time there is nothing to put back", options, () => {
  const said = run(`
release a; company a; people a
link
leads page.timer list.timer read@.service company.service.d/restore.conf timers.target.wants/page.timer
echo "again: $(link)"
echo "active: $(ls /run/active)"
`);
  assert.deepEqual(said, [
    "1ma-proxy.service company.service list.timer page.timer read@.service",
    "a/service/cloud/web/page.timer",
    "a/service/cloud/people/list.timer",
    "a/service/team/read@.service",
    "a/service/cloud/backup/restore.conf",
    "a/service/cloud/web/page.timer",
    "again: ",
    "active:",
  ]);
});

test("the people's units come and go with their own link", options, () => {
  const said = run(`
release a; timer cloud/people/old.timer
release b; timer cloud/people/new.timer; timer cloud/web/next.timer
company a; people a
link; "$units" start
company b
echo "company: $(link)"
leads page.timer next.timer list.timer old.timer timers.target.wants/page.timer
people b
echo "people: $(link)"
leads list.timer new.timer
echo "wanted: $(ls "$system/timers.target.wants" | paste -sd' ')"
echo "active: $(ls /run/active | paste -sd' ')"
echo "started: $("$units" start | paste -sd' ')"
`);
  assert.deepEqual(said.slice(-12), [
    "company: next.timer",
    "b/service/cloud/web/page.timer",
    "b/service/cloud/web/next.timer",
    "a/service/cloud/people/list.timer",
    "a/service/cloud/people/old.timer",
    "b/service/cloud/web/page.timer",
    "people: new.timer old.timer",
    "b/service/cloud/people/list.timer",
    "b/service/cloud/people/new.timer",
    "wanted: list.timer new.timer next.timer page.timer",
    "active: list.timer page.timer",
    "started: next.timer new.timer",
  ]);
});

test("a changed unit becomes the link again and the release stays as it was", options, () => {
  const said = run(`
release a; company a; people a
link; "$units" start
sed -i s/daily/weekly/ "$system/page.timer"
rm /run/active/list.timer
test ! -L "$system/page.timer"
echo "back: $(link)"
echo "started: $("$units" start)"
leads page.timer
grep OnCalendar "$system/page.timer"
`);
  assert.deepEqual(said.slice(-4), [
    "back: page.timer",
    "started: list.timer",
    "a/service/cloud/web/page.timer",
    "OnCalendar=daily",
  ]);
});

test("a unit that cannot be linked or started is an error", options, () => {
  const said = run(`
release a; company a; people a
mkdir -p "$system/page.timer/x"
"$units" link &>/dev/null && exit 1
rm -r "$system/page.timer"
link >/dev/null
mkdir /run/broken; touch /run/broken/page.timer
"$units" start >/dev/null && exit 1
echo "active: $(ls /run/active)"
`);
  assert.deepEqual(said, ["active: list.timer"]);
});
