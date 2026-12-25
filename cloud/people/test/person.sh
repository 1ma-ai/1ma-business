#!/bin/bash
# A real 1ma from the company bundle for two people. GitHub Actions only.
set -euo pipefail
test "$GITHUB_ACTIONS" = true
artifact=$RUNNER_TEMP/company
root=/opt/company/service
# The layout of a server: one release, and the links that lead to it.
release=/opt/company/releases/drill
sudo groupadd --system 1ma-worker
sudo useradd --system cloud-service
sudo useradd --system --user-group --no-create-home --shell /usr/sbin/nologin 1ma-proxy
sudo install -d "$release/service" /var/lib/1ma-backup /opt/1ma-worker
sudo ln -s "$release" /opt/company/current
sudo ln -s "$release" /opt/company/people
sudo ln -s current/service current/worker /opt/company/
sudo tar --no-same-owner -xzf "$artifact/company.tgz" -C "$root"
sudo install -d -m 750 -g 1ma-worker "$release/worker"
sudo install -m 755 "$artifact/opencode" /opt/company/worker/opencode
echo '{"key":"key-of-the-bots","limit":{"context":32768,"output":8192}}' |
  sudo install -m 600 /dev/stdin /opt/1ma-worker/proxy.json
echo '{"company":"Acme","host":"drill.example"}' | sudo install -m 600 /dev/stdin /etc/1ma-proxy.json
sudo apt-get update -qq
sudo apt-get install -y --no-install-recommends nftables quota dnsmasq-base
sudo systemctl enable --now nftables
sudo sed -i '/^mib=\$(( mib/c mib=8192' "$root/cloud/people/install"
sudo "$root/cloud/provision/units" link
sudo "$root/cloud/people/install"
# The company files' service does not start before the first person's 1ma has been in use.
sudo install -d /etc/systemd/system/1ma-team.service.d
printf '[Unit]\nConditionPathExists=/run/drill-files\n' |
  sudo tee /etc/systemd/system/1ma-team.service.d/drill.conf >/dev/null
sudo "$root/team/install"
# No company and no bots share this machine, so the people get their memory.
sudo systemctl set-property --runtime 1ma-people.slice MemoryMax=6G
npm install --prefix "$TMPDIR" --no-audit --no-fund playwright@1.55.0
"$TMPDIR/node_modules/.bin/playwright" install --with-deps chromium
# A certificate authority of our own, asked the way the real one is: it finds each
# name by DNS and checks it with TLS-ALPN on port 443.
echo 'nameserver 127.0.0.99' >"$TMPDIR/resolv.conf"
cat >"$TMPDIR/authority" <<'END'
{
 admin off
 auto_https disable_redirects
 skip_install_trust
}
https://127.0.0.1:9443 {
 tls internal
 acme_server
}
END
chmod 755 "$TMPDIR"
sudo systemd-run --quiet --unit drill-dns dnsmasq --keep-in-foreground --conf-file=/dev/null \
  --no-resolv --no-hosts --bind-interfaces --listen-address=127.0.0.99 --address=/drill.example/127.0.0.1
sudo systemd-run --quiet --unit drill-authority --setenv=HOME=/var/lib/drill-authority \
  -p StateDirectory=drill-authority -p "BindReadOnlyPaths=$TMPDIR/resolv.conf:/etc/resolv.conf" \
  "$root/cloud/web/caddy" run --config "$TMPDIR/authority" --adapter caddyfile
certificate=/var/lib/drill-authority/.local/share/caddy/pki/authorities/local/root.crt
timeout 30 bash -c "until sudo test -s $certificate; do sleep 0.5; done"
sudo install -m 644 "$certificate" /etc/drill-root.crt
# A browser is on another machine than the server. Next to it, Chromium would drop
# its requests each time the network of a new person appears.
sudo ip netns add browser
sudo ip link add browser type veth peer name eth0 netns browser
sudo ip address add 192.0.2.1/30 dev browser
sudo ip link set browser up
sudo ip -n browser address add 192.0.2.2/30 dev eth0
sudo ip -n browser link set lo up
sudo ip -n browser link set eth0 up
cat >"$TMPDIR/browser" <<END
#!/bin/sh
exec ip netns exec browser "$(echo "$HOME"/.cache/ms-playwright/chromium_headless_shell-*/*/headless_shell)" "\$@"
END
chmod 755 "$TMPDIR/browser"
# The runner's own proxy can hold port 443 of another loopback address.
replace() {
  sudo grep -qx -- "$1" "$root/cloud/people/people.mjs"
  sudo sed -i "s|^$1\$|&\n$2|" "$root/cloud/people/people.mjs"
}
replace '  disable_http_challenge' \
  '  dir https://127.0.0.1:9443/acme/local/directory\n  trusted_roots /etc/drill-root.crt'
replace ' persist_config off' ' default_bind 127.0.0.1 192.0.2.1'
sudo "$root/cloud/web/install"
mkdir -p "$RUNNER_TEMP/screens"
drill() {
  sudo env GITHUB_ACTIONS=true TMPDIR="$TMPDIR" RUNNER_TEMP="$RUNNER_TEMP" REST="${REST:-}" \
    PLAYWRIGHT_BROWSERS_PATH="$HOME/.cache/ms-playwright" "$(command -v node)" cloud/people/test/person.mjs
}
# What is needed to find out why one person's 1ma did not start. No environment
# and no key files.
dump() {
  local unit
  echo "== kernel: memory kills"
  sudo journalctl -k -b --no-pager -o short-precise | grep -iE 'oom|out of memory|killed process' || echo none
  echo "== memory of all people together and of each unit"
  systemctl show 1ma-people.slice -p MemoryCurrent -p MemoryPeak -p MemoryMax
  sudo grep -r . /sys/fs/cgroup/1ma.slice/1ma-people.slice --include=memory.events --include=memory.peak
  free -m
  for unit in $(systemctl list-units --all --plain --no-legend '1ma-person@*' | cut -d ' ' -f 1); do
    echo "== $unit"
    systemctl show "$unit" -p ActiveState -p SubState -p Result -p ExecMainCode -p ExecMainStatus \
      -p ExecMainStartTimestamp -p NRestarts -p MemoryCurrent -p MemoryPeak
    sudo journalctl -b --no-pager -o short-precise -u "$unit"
  done
  echo "== the other units"
  sudo journalctl -b --no-pager -o short-precise -u '1ma-people*' -u '1ma-person-*' -u 1ma-web -u 1ma-entry
}
if ! REST=60 drill; then
  dump || true
  exit 1
fi
