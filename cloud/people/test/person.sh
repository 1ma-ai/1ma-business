#!/bin/bash
# A real 1ma from the company bundle for two people. GitHub Actions only.
set -euo pipefail
test "$GITHUB_ACTIONS" = true
artifact=$RUNNER_TEMP/company
root=/opt/company/service
sudo groupadd --system 1ma-worker
sudo useradd --system cloud-service
sudo useradd --system --user-group --no-create-home --shell /usr/sbin/nologin 1ma-proxy
sudo install -d "$root" /var/lib/1ma-backup /opt/1ma-worker
sudo tar --no-same-owner -xzf "$artifact/company.tgz" -C "$root"
sudo install -d -m 750 -g 1ma-worker /opt/company/worker
sudo install -m 755 "$artifact/opencode" /opt/company/worker/opencode
echo '{"key":"key-of-the-bots","limit":{"context":32768,"output":8192}}' |
  sudo install -m 600 /dev/stdin /opt/1ma-worker/proxy.json
echo 'SETUP_HOST=drill.example' | sudo install -m 600 /dev/stdin /etc/1ma-setup
sudo apt-get update -qq
sudo apt-get install -y --no-install-recommends nftables quota
sudo systemctl enable --now nftables
sudo sed -i '/^mib=\$(( mib/c mib=8192' "$root/cloud/people/install"
sudo "$root/cloud/people/install"
# No company and no bots share this machine, so the people get their memory.
sudo systemctl set-property --runtime 1ma-people.slice MemoryMax=6G
npm install --prefix "$TMPDIR" --no-audit --no-fund playwright@1.55.0
"$TMPDIR/node_modules/.bin/playwright" install --with-deps chromium
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj '/CN=drill.example' \
  -keyout "$TMPDIR/door.key" -out "$TMPDIR/door.crt" 2>/dev/null
mkdir -p "$RUNNER_TEMP/screens"
drill() {
  sudo env GITHUB_ACTIONS=true TMPDIR="$TMPDIR" RUNNER_TEMP="$RUNNER_TEMP" REST="${REST:-}" \
    PLAYWRIGHT_BROWSERS_PATH="$HOME/.cache/ms-playwright" "$(command -v node)" cloud/people/test/person.mjs
}
if ! REST=60 drill; then
  sudo journalctl -b --no-pager -o cat -u '1ma-*' | tail -80
  exit 1
fi
