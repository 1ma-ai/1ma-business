#!/bin/bash
set -euo pipefail
test "$GITHUB_ACTIONS" = true
root=/opt/company/service
sudo install -d "$root/bin" "$root/cloud" /var/lib/1ma-backup
sudo cp -r cloud/people "$root/cloud/"
sudo install -m755 "$(command -v node)" "$root/bin/"
sudo apt-get update -qq
sudo apt-get install -y --no-install-recommends nftables quota
sudo systemctl enable --now nftables
# Use a small disk on the disposable VM. No company or workers run here.
sudo sed -i '/^mib=\$(( mib/c mib=1024' "$root/cloud/people/install"
grep MemTotal /proc/meminfo
sudo mkdir -p /run/systemd/system/1ma-person@.service.d
sudo tee /run/systemd/system/1ma-person@.service.d/drill.conf >/dev/null <<'UNIT'
[Service]
ExecReload=/usr/bin/python3 -I /opt/1ma/cloud/people/drill.py probe
StandardError=journal
UNIT
trap 'sudo journalctl -b --no-pager -o cat -u "1ma-*" | tail -60; sudo systemctl status "1ma-person@*.service" --no-pager || true' ERR
sudo "$root/cloud/people/install"
sudo systemctl start 1ma-people-sweep.service
sudo python3 -I "$root/cloud/people/drill.py"
