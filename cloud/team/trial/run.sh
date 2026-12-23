#!/bin/bash
# The other reader beside the present one, both in the unchanged unit. Only for a disposable VM.
#   run.sh <folder for the results>
set -euo pipefail
test "$GITHUB_ACTIONS" = true
out=$1 sets=$RUNNER_TEMP/sets
reader=/opt/company/service/reader
mkdir -p "$out" "$sets"

sudo groupadd --system 1ma-people
sudo useradd --system -g 1ma-people 1ma-team
sudo useradd --system 1ma-read
sudo install -d /opt/company/service/team "$reader"
sudo cp cloud/team/read.py /opt/company/service/team/

# The present reader, as drill.sh installs it.
sudo apt-get update -qq
sudo apt-get install -y -qq --no-install-recommends catdoc poppler-utils fonts-dejavu-core libreoffice-writer >/dev/null
dpkg-query -W catdoc poppler-utils libreoffice-writer
python3 -m venv "$RUNNER_TEMP/papers"
"$RUNNER_TEMP/papers/bin/pip" install -q --require-hashes --only-binary :all: -r cloud/team/test/requirements.txt
curl -fsSL -o "$RUNNER_TEMP/pandoc.tar.gz" \
  https://github.com/jgm/pandoc/releases/download/3.15/pandoc-3.15-linux-amd64.tar.gz
echo "b1b952cf00581713d9141f571b1855bc40fc766061ea97e51bba6f48efa0ddac  $RUNNER_TEMP/pandoc.tar.gz" | sha256sum -c -
sudo tar -xzf "$RUNNER_TEMP/pandoc.tar.gz" -C "$reader" --strip-components=2 --no-same-owner pandoc-3.15/bin/pandoc
sudo cp -r "$RUNNER_TEMP"/papers/lib/python3*/site-packages/python_calamine "$reader/"

# The other one: one package without any that it needs, by its hash.
"$RUNNER_TEMP/papers/bin/pip" install -q --require-hashes --only-binary :all: --no-deps --target "$RUNNER_TEMP/other" \
  -r cloud/team/trial/requirements.txt
sudo cp -r "$RUNNER_TEMP"/other/xberg* "$reader/"
sudo cp cloud/team/trial/other.py "$reader/"
sudo chmod -R a+rX "$reader"
du -sh "$reader"/* /usr/bin/catdoc

papers=$RUNNER_TEMP/papers/bin/python
"$papers" cloud/team/test/company.py "$sets/company" &
"$papers" cloud/team/trial/contracts.py "$sets/contracts" &
"$papers" cloud/team/trial/parts.py "$sets/parts" &
wait %1; wait %2; wait %3
# The same contracts as LibreOffice saves them, and as it prints them: the check of the expected numbers.
office() { soffice --headless --convert-to "$1" --outdir "$2" "$sets/${3:-contracts}"/*.do* >/dev/null; }
office docx "$sets/saved"
office doc "$sets/old"
office pdf "$sets/printed/contracts"
office pdf "$sets/printed/saved" saved
office pdf "$sets/printed/old" old
python3 - "$sets" <<'PY'
import json, subprocess, sys
from pathlib import Path
sys.path.insert(0, "cloud/team/trial")
from count import count
sets = Path(sys.argv[1])
for name, want in json.loads((sets / "contracts/numbers.json").read_text()).items():
    for folder in ("contracts", "saved", "old"):
        text = subprocess.check_output(["pdftotext", "-layout", sets / "printed" / folder / f"{Path(name).stem}.pdf", "-"], text=True)
        print("printed by LibreOffice:", folder, name, len(want["clauses"]), "numbers, other than expected:", count(text, want["clauses"]))
PY

sudo cp cloud/team/1ma-read{.socket,@.service} /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl start 1ma-read.socket
trap 'sudo journalctl -b --no-pager -o cat -u "1ma-read*" | tail -30; sudo dmesg | grep -i seccomp | tail -5 || true' ERR
sudo cmp cloud/team/1ma-read@.service /etc/systemd/system/1ma-read@.service
test ! -e /etc/systemd/system/1ma-read@.service.d
# What the kernel says of refused system calls, before the readers and after them.
echo "before: $(sudo dmesg | grep -i seccomp || true)"
sudo python3 -I -B cloud/team/trial/run.py "$sets" "$out"
echo "after: $(sudo dmesg | grep -i seccomp || true)"
echo "units ended by a refused call: $(sudo journalctl -b --no-pager -o cat -u '1ma-read@*' | grep -c 'status=31/SYS' || true)"
cp -r "$sets/saved" "$sets/old" "$out/"
sudo chown -R "$(id -u)" "$out"
