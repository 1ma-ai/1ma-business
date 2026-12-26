#!/bin/bash
set -euo pipefail
test "$GITHUB_ACTIONS" = true
root=/opt/company/service
# The layout of a server: one release, and the links that lead to it.
release=/opt/company/releases/drill
sudo install -d "$release"/{service/{bin,cloud},worker} /var/lib/1ma-backup
sudo ln -s "$release" /opt/company/current
sudo ln -s "$release" /opt/company/people
sudo ln -s current/service current/worker /opt/company/
sudo cp -r cloud/{people,proxy} "$root/cloud/"
sudo install -D cloud/provision/units "$root/cloud/provision/units"
sudo cp -r cloud/team "$root/"
sudo install -m755 "$(command -v node)" "$root/bin/"
sudo install -m4755 /usr/bin/id "$root/test-id"
sudo apt-get update -qq
sudo apt-get install -y --no-install-recommends nftables quota cron restic
sudo systemctl enable --now nftables
sudo useradd --system --user-group --no-create-home --shell /usr/sbin/nologin 1ma-proxy
# A rented server may have only Ubuntu's base kernel package, without this module.
echo 'install quota_v2 /bin/false' | sudo tee /etc/modprobe.d/drill.conf >/dev/null
# Use a small disk on the disposable VM. No company or workers run here.
sudo sed -i '/^mib=\$(( mib/c mib=1536' "$root/cloud/people/install"
# This drill is about the space. test/person.sh runs a real 1ma in it.
sudo mv "$root/cloud/people/test/standin.mjs" "$root/cloud/people/access.mjs"
sudo install /dev/null /opt/company/worker/opencode
sudo install -d /opt/1ma-worker
echo '{"limit":{}}' | sudo tee /opt/1ma-worker/proxy.json >/dev/null
echo '{"host":"drill.example"}' | sudo install -m 600 /dev/stdin /etc/1ma-proxy.json
sudo mkdir -p /run/systemd/system/1ma-person@.service.d
sudo tee /run/systemd/system/1ma-person@.service.d/zz-drill.conf >/dev/null <<'UNIT'
[Service]
MemoryHigh=510M
MemoryMax=512M
ExecStart=
ExecStart=/opt/1ma/bin/node /opt/1ma/cloud/people/access.mjs
ExecReload=/usr/bin/python3 -I /opt/1ma/cloud/people/drill.py probe
StandardError=journal
UNIT
# A small reserve for a small disk.
sudo mkdir /run/systemd/system/1ma-team.service.d
sudo tee /run/systemd/system/1ma-team.service.d/drill.conf >/dev/null <<'UNIT'
[Service]
ExecStart=
ExecStart=/usr/bin/python3 -I -B /opt/company/service/team/team.py --spare-bytes 50000000 --spare-files 100
UNIT
trap 'sudo journalctl -b --no-pager -o cat -u "1ma-*" | tail -100; sudo journalctl -b --no-pager -o cat | grep -E "1ma-person@|Failed at step" | tail -40' ERR
sudo "$root/cloud/provision/units" link
sudo "$root/cloud/people/install"
test -z "$(systemctl show -p ExecStop --value nftables)"
sudo "$root/team/install"
sudo systemctl start 1ma-people-sweep.service
sudo tee -a "$root/cloud/people/access.mjs" >/dev/null <<'JS'
if (!action) {
  const {createServer: listen} = await import("node:net");
  listen(s => s.end()).listen(38896, "0.0.0.0");
  const browser = listen(s => s.end());
  browser.listen(0, "0.0.0.0", () => writeFileSync(homedir()+"/port", String(browser.address().port)));
}
JS
sudo sed -i 's|listen(38886, "127.0.0.1")|listen(38886, "0.0.0.0")|' "$root/cloud/people/access.mjs"
sudo cp -r cloud/backup "$root/cloud/"
python3 -IB cloud/backup/test/test_home.py
sudo python3 -I "$root/cloud/people/drill.py"
