#!/bin/bash
# The service as on a company server: its unit, a disk with quotas, employees as OS users.
# Then the page in a real 1ma of the first employee. Only for a disposable VM.
#   drill.sh <folder with bb-app> <folder with playwright> <folder for screenshots>
set -euo pipefail
test "$GITHUB_ACTIONS" = true
package=$1 playwright=$2 screens=$3
disk=/mnt/drill

sudo groupadd --system 1ma-people
sudo useradd --system -g 1ma-people 1ma-team
sudo useradd -u 20001 -m -G 1ma-people anna
sudo useradd -u 20002 -m -G 1ma-people boris
sudo useradd -u 20003 -m -G 1ma-people unknown
sudo useradd -u 19001 -m -G 1ma-people below
sudo useradd -u 20004 -m nogroup1
sudo install -d /var/lib/1ma-names /opt/company/service/team "$disk" /srv/company
sudo touch /var/lib/1ma-names/lock
sudo cp cloud/team/*.py cloud/team/refused.json /opt/company/service/team/

truncate -s 2G "$RUNNER_TEMP/drill.img"
mkfs.xfs -q "$RUNNER_TEMP/drill.img"
sudo mount -o loop,uquota,pquota "$RUNNER_TEMP/drill.img" "$disk"
sudo install -d -m 750 -o 1ma-team -g 1ma-people "$disk/company"
sudo install -d -m 700 -o anna "$disk/anna"
sudo mount --bind "$disk/company" /srv/company
sudo mount -o remount,bind,noexec,nosuid,nodev /srv/company
sudo xfs_quota -x -c "project -s -p $disk/company 1" -c "limit -p bhard=600m ihard=300 1" \
  -c "limit -u bhard=5m anna" "$disk" >/dev/null

sudo cp cloud/team/1ma-team.service /etc/systemd/system/
sudo mkdir /etc/systemd/system/1ma-team.service.d
# The one difference: a small reserve for a small disk.
sudo tee /etc/systemd/system/1ma-team.service.d/drill.conf >/dev/null <<'UNIT'
[Service]
ExecStart=
ExecStart=/usr/bin/python3 -I -B /opt/company/service/team/team.py --spare-bytes 50000000 --spare-files 100
UNIT
sudo systemctl daemon-reload
trap 'sudo journalctl -b --no-pager -o cat -u 1ma-team | tail -60' ERR
sudo python3 -I -B cloud/team/test/drill.py

# The page: everything of the first employee in one place they can read and build in.
target=/opt/page
sudo mkdir -p "$target/plugins"
sudo cp -a "$package" "$target/package"
sudo cp -a "$playwright" "$target/playwright"
sudo cp -a node_modules "$target/"
sudo cp -a plugins/1ma-team "$target/plugins/"
sudo cp --parents cloud/team/test/{page.mjs,drill.py} core/e2e/lib/servers.mjs core/scripts/lib/test-temp-dir.mjs "$target/"
sudo chown -R anna "$target/plugins/1ma-team"
# The employee cannot enter the runner's home, so the screenshots are fetched at the end.
sudo install -d -o anna "$target/screens"
trap 'mkdir -p "$screens" && cp "$target"/screens/* "$screens/"' EXIT
# So that the test can also act as the second employee.
echo 'anna ALL=(boris) NOPASSWD: ALL' | sudo tee /etc/sudoers.d/drill >/dev/null
cd "$target"
sudo -Hu anna env GITHUB_ACTIONS=true SCREENS="$target/screens" PLAYWRIGHT_BROWSERS_PATH="$target/playwright/browsers" \
  PATH="$(dirname "$(command -v node)"):/usr/bin:/bin" \
  node core/scripts/lib/test-temp-dir.mjs node cloud/team/test/page.mjs
