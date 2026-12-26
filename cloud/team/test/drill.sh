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
sudo useradd --system 1ma-read
sudo useradd -u 20001 -m -G 1ma-people anna
sudo useradd -u 20002 -m -G 1ma-people boris
sudo useradd -u 20003 -m -G 1ma-people unknown
sudo useradd -u 19001 -m -G 1ma-people below
sudo useradd -u 20004 -m nogroup1
sudo install -d /var/lib/1ma-names /opt/company/service/team "$disk" /srv/company
sudo touch /var/lib/1ma-names/lock
sudo cp cloud/team/*.py cloud/team/refused.json /opt/company/service/team/

# What reads documents. On a server papers has put its part into the bundle.
sudo apt-get install -y -qq --no-install-recommends catdoc poppler-utils fonts-dejavu-core restic >/dev/null
dpkg-query -W catdoc poppler-utils
python3 -m venv "$RUNNER_TEMP/papers"
"$RUNNER_TEMP/papers/bin/pip" install -q --require-hashes --only-binary :all: -r cloud/team/test/requirements.txt
sudo cloud/team/papers /opt/company/service/reader
du -sh /opt/company/service/reader/*
"$RUNNER_TEMP/papers/bin/python" cloud/team/test/company.py "$RUNNER_TEMP/made-up"
"$RUNNER_TEMP/papers/bin/python" cloud/team/test/word_numbers.py /opt/company/service/reader

truncate -s 2G "$RUNNER_TEMP/drill.img"
mkfs.xfs -q "$RUNNER_TEMP/drill.img"
sudo mount -o loop,uquota,pquota "$RUNNER_TEMP/drill.img" "$disk"
sudo install -d -m 750 -o 1ma-team -g 1ma-people "$disk/company"
sudo install -d -m 700 -o anna "$disk/anna"
sudo mount --bind "$disk/company" /srv/company
sudo mount -o remount,bind,noexec,nosuid,nodev /srv/company
sudo xfs_quota -x -c "project -s -p $disk/company 1" -c "limit -p bhard=600m ihard=300 1" \
  -c "limit -u bhard=5m anna" "$disk" >/dev/null

sudo cp cloud/team/1ma-{team.service,read.socket,read@.service} /etc/systemd/system/
sudo mkdir /etc/systemd/system/1ma-team.service.d
# The one difference: a small reserve for a small disk.
sudo tee /etc/systemd/system/1ma-team.service.d/drill.conf >/dev/null <<'UNIT'
[Service]
ExecStart=
ExecStart=/usr/bin/python3 -I -B /opt/company/service/team/team.py --spare-bytes 50000000 --spare-files 100
UNIT
sudo systemctl daemon-reload
trap 'sudo journalctl -b --no-pager -o cat -u 1ma-team | tail -60' ERR
sudo --preserve-env=DRILL_FILES python3 -I -B cloud/team/test/drill.py
sudo python3 -I -B cloud/team/test/documents.py "$RUNNER_TEMP/made-up"

# The two folders return from trash during the browser check.
sudo python3 -I -B - <<'PYTHON'
import json, sys
from pathlib import Path
sys.path.insert(0, "cloud/team/test")
import drill
drill.CALLER = Path(drill.__file__).read_text()
grants = {}
for name, who in (("Estimates", [2]), ("Decisions", [1, 2])):
    assert "version" in drill.ask(drill.BORIS, "PUT", "/file", b"sample", path=name + "/sample.txt")
    grants[drill.ask(drill.BORIS, "DELETE", "/item", path=name)["item"]] = {"who": who}
fresh = drill.NAMES.with_suffix(".new")
fresh.write_text(json.dumps(grants))
fresh.rename(drill.NAMES.with_name("rights.json"))
assert "item" in drill.ask(drill.BORIS, "DELETE", "/item", path="Board")
PYTHON

# The page: everything of the first employee in one place they can read and build in.
target=/opt/page
sudo mkdir -p "$target/plugins"
sudo cp -a "$package" "$target/package"
sudo cp -a "$playwright" "$target/playwright"
sudo cp -a node_modules "$target/"
sudo cp -r "$RUNNER_TEMP/made-up" "$target/"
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
