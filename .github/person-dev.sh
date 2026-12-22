#!/bin/bash
# Temporary: the green run, then every mechanism taken away once.
set -euo pipefail
nproc; free -m
( set +e +o pipefail; while sleep 2; do
  date +%T; for u in /sys/fs/cgroup/1ma.slice/1ma-people.slice/1ma-person@*; do echo "$(( $(cat "$u/memory.current") / 1048576 )) MiB ${u##*@}"; done
  ps -eo user:20,rss,etimes,args --sort=-rss | grep '^1ma-p-' | sed 's/--use-system-ca --use-env-proxy//; s#/opt/1ma/node_modules/bb-app/##; s#/var/lib/1ma-homes/##g' | cut -c1-420 | head -24
done >"$RUNNER_TEMP/ps" 2>/dev/null ) &
show() { sudo dmesg | grep -iE 'killed process|oom-kill:' | cut -c1-250 | tail -20 || true; }
export DRILL_DEBUG=pw:browser; if ! bash cloud/people/test/person.sh; then show; tail -150 "$RUNNER_TEMP/ps"; exit 1; fi
root=/opt/company/service
drill() {
  sudo env GITHUB_ACTIONS=true TMPDIR="$TMPDIR" RUNNER_TEMP="$RUNNER_TEMP" REST="${REST:-}" \
    PLAYWRIGHT_BROWSERS_PATH="$HOME/.cache/ms-playwright" "$(command -v node)" cloud/people/test/person.mjs
}
show; cat "$RUNNER_TEMP/ps" >"$RUNNER_TEMP/screens/ps.txt"
cp -r "$RUNNER_TEMP/screens" "$RUNNER_TEMP/screens-green"
sudo mkdir /opt/saved
sudo cp -a "$root/person.mjs" "$root/cloud/people" /opt/saved/
bad=0
red() {
  local name=$1 expected=$2
  drill >"$TMPDIR/red" 2>&1 || true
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
change person.mjs '{ BB_APP_URL: `https://${basename(home)}.${host}` }' '{}'
red "no address" "sign-in with the code: 403"
change cloud/people/access.mjs 'action === "mint"' 'action === "none"'
red "no code" "redeem: Try again"
sudo mv /etc/1ma-managed-sign-in /opt/saved/
red "no lock file" "anonymous requests"
sudo mv /opt/saved/1ma-managed-sign-in /etc/
change person.mjs '      dropAddress(data);' ''
red "address stays overridden" "a changed 1ma"
change person.mjs '"company model": model,' '"company model": (sdk) => existsSync(join(process.env.BB_DATA_DIR, "1ma-defaults")) || model(sdk),'
red "model only at the first start" "a changed 1ma"
change person.mjs '  await apply(sdk, always);' '  if ((await plugin(sdk, "1ma-theme"))?.enabled !== true) throw new Stopped("strict"); await apply(sdk, always);'
red "strict plugins" "no complete start"
change $people '    renewAccess(slug);' ''
red "no private restart" "lives"
change $people '"$HOME"/data/local-access-token ' ''
red "local token kept" "old local token lives"
change $people ' "$HOME"/data/plugins/*/secrets/.http-token' ''
red "plugin token kept" "plugin.s token lives"
change $people '    if (person.state === "resetting") await answers(slug, "revoke", 30000);' ''
red "no revoke" "link: "
change $people '    if (person.state === "resetting") await answers(slug, "revoke", 30000);' ''
change $people '    api(slug, "empty");' ''
red "no revoke and no proof" "the old cookie lives"
sudo mkdir -p /run/systemd/system/1ma-person@.service.d
printf '[Service]\nBindReadOnlyPaths=/run/1ma-keys\n' | sudo tee /run/systemd/system/1ma-person@.service.d/zz.conf >/dev/null
sudo systemctl daemon-reload
sudo chmod 755 /run/1ma-keys
change $people '0o440' '0o444'
red "keys of others visible" "the other person's key"
sudo chmod 700 /run/1ma-keys
printf '[Service]\nBindReadOnlyPaths=/opt/1ma-worker\n' | sudo tee /run/systemd/system/1ma-person@.service.d/zz.conf >/dev/null
sudo systemctl daemon-reload
sudo chmod 644 /opt/1ma-worker/proxy.json
red "bots' key visible" "the bots' key"
sudo rm /run/systemd/system/1ma-person@.service.d/zz.conf
sudo systemctl daemon-reload
opencode=/opt/company/worker/opencode
if sudo -u cloud-service test -x $opencode; then echo "the company's service can run OpenCode"; bad=1; fi
sudo chmod 755 /opt/company/worker
sudo -u cloud-service test -x $opencode && echo "RED as expected: open worker folder"
exit $bad
