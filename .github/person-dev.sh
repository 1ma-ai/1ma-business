#!/bin/bash
# Temporary: the green run, then every mechanism taken away once.
set -euo pipefail
nproc; free -m
( set +e +o pipefail; while sleep 2; do
  date +%T; for u in /sys/fs/cgroup/1ma.slice/1ma-people.slice/1ma-person@*; do [ -e "$u" ] && echo "$(( $(cat "$u/memory.current") / 1048576 )) MiB ${u##*@}"; done
  ps -eo user:20,rss,etimes,args --sort=-rss | grep '^1ma-p-' | sed 's/--use-system-ca --use-env-proxy//; s#/opt/1ma/node_modules/bb-app/##; s#/var/lib/1ma-homes/##g' | cut -c1-420 | head -24
done >"$RUNNER_TEMP/ps" 2>/dev/null ) &
show() { sudo dmesg | grep -iE 'killed process|oom-kill:' | cut -c1-250 | tail -20 || true; }
bad=0
if [ "$PART" = green ]; then
  bash cloud/people/test/person.sh || { show; exit 1; }
  exit 0
fi
# The other parts need the same machine, not the green proof once more.
sed '/^drill() {/,$d; /playwright/d' cloud/people/test/person.sh >cloud/people/test/setup.sh
bash cloud/people/test/setup.sh
root=/opt/company/service
drill() {
  sudo timeout -k 5 420 env GITHUB_ACTIONS=true TMPDIR="$TMPDIR" RUNNER_TEMP="$RUNNER_TEMP" REST="${REST:-}" PART="$PART" \
    PLAYWRIGHT_BROWSERS_PATH="$HOME/.cache/ms-playwright" "$(command -v node)" cloud/people/test/red.mjs
}
sudo mkdir /opt/saved
sudo cp -a "$root/person.mjs" "$root/cloud/people" /opt/saved/
# The browser is the same in every run and takes a while.
sed 's/await browser(slug, code)/await signIn(slug, code)/' cloud/people/test/person.mjs >cloud/people/test/red.mjs
red() {
  local name=$1 expected=$2
  sudo systemctl stop '1ma-person*' 1ma-people-sweep.timer 1ma-people-sweep.service
  for user in $(getent passwd | grep -o '^1ma-p-[a-z0-9]*'); do
    sudo pkill -KILL -u "$user" || true
    sudo userdel "$user"; sudo groupdel "$user" 2>/dev/null || true
    sudo rm -r "/var/lib/1ma-homes/${user#1ma-p-}"
  done
  sudo sh -c 'rm -f /var/lib/1ma-people/registry.json /var/lib/1ma-people/links.json* /run/1ma-keys/*'
  sudo "$root/bin/node" "$root/cloud/people/people.mjs" init
  drill >"$TMPDIR/red" 2>&1 || true
  if [ "$name" = "first chats" ]; then cat "$TMPDIR/red"; fi
  if grep -q '^FAILED: .*admin: Unavailable' "$TMPDIR/red"; then cat "$TMPDIR/red"; echo 'the drill itself is broken'; exit 1; fi
  if grep -qE "^FAILED: .*$expected" "$TMPDIR/red"; then echo "RED as expected: $name: $(grep ^FAILED "$TMPDIR/red")"
  else echo "NOT RED: $name"; cat "$TMPDIR/red"; sudo journalctl -b --no-pager -o cat -u '1ma-*' | tail -20; bad=1; fi
  sudo cp -a /opt/saved/person.mjs "$root/"
  sudo cp -a /opt/saved/people/. "$root/cloud/people/"
}
change() { # file, python expression over s
  sudo python3 -I - "$root/$1" "$2" "$3" <<'PY'
import sys
path, old, new = sys.argv[1:]
s = open(path).read()
assert s.count(old) == 1, (path, old, s.count(old))
open(path, "w").write(s.replace(old, new))
PY
}
people=cloud/people/people.mjs
if [[ "$PART" = chats* || "$PART" = pairs ]]; then
sed -i 's/await (company ? companyServer() : twoPeople());/await firstChats();/' cloud/people/test/red.mjs
cat .github/first-chats.txt >>cloud/people/test/red.mjs
python3 -I - cloud/people/test/red.mjs <<'PY'
import sys
p = sys.argv[1]; s = open(p).read()
i = s.index("async function firstChats"); fn = s[i:]; s = s[:i]
j = s.index("const model = company"); open(p, "w").write(s[:j] + fn + s[j:])
PY
red "first chats" "always printed"
exit $bad
fi
if [ "$PART" = red1 ]; then
change person.mjs '      dropAddress(data);' ''
red "address stays overridden" "anonymous requests: 401,403"
change person.mjs '  await apply(sdk, always(pluginId));' '  if ((await plugin(sdk, "1ma-theme"))?.enabled !== true) throw new Stopped("strict"); await apply(sdk, always(pluginId));'
red "strict plugins" "no complete start"
fi
if [ "$PART" = red2 ]; then
change $people '    if (person.state === "resetting") await answers(slug, "revoke", 30000);' ''
red "no revoke" "link: "
change $people '        requireThat(Date.now() < end);' '        requireThat(false);'
red "killed processes not waited for" "removed: remove: "
fi
exit $bad
