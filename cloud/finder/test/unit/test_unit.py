"""The finder as systemd runs it. For a throwaway machine, as root: it adds a user and a unit and does not remove them.

/opt/1ma-finder already holds python/ and models/. The attempts are made inside the unit by a drop-in that starts
probe.py in the finder's place; everything else of the unit stays as it is."""

import json
import pwd
import shutil
import socket
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).parents[2]
HOME = Path("/opt/1ma-finder")
UNIT = "1ma-finder.service"
PYTHON = str(HOME / "python/bin/python")
PLANTED = "Лукерья Засекина"
ASK = """import socket, sys
s = socket.socket(socket.AF_UNIX); s.connect("/run/1ma-finder/finder.sock"); s.sendall(sys.stdin.buffer.read())
sys.stdout.buffer.write(s.makefile("rb").readline())"""


def run(*command, **options):
    return subprocess.run(command, check=True, capture_output=True, text=True, **options).stdout


def journal():
    return run("journalctl", "-u", UNIT, "-o", "cat", "--no-pager")


class Unit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        run("useradd", "--system", "--user-group", "--no-create-home", "--shell", "/usr/sbin/nologin", "1ma-finder")
        for file in [*ROOT.glob("*.py"), *ROOT.glob("*.json"), ROOT / "test/unit/probe.py"]:
            shutil.copy(file, HOME)
        shutil.copy(ROOT / UNIT, "/etc/systemd/system")
        run("systemd-analyze", "verify", f"/etc/systemd/system/{UNIT}")

    def test_1_no_network_no_file_no_key(self):
        listening = [socket.create_server((host, port), family=family) for host, port, family in [("127.0.0.1", 0, socket.AF_INET)]]
        port = listening[0].getsockname()[1]
        listening.append(socket.create_server(("::1", port), family=socket.AF_INET6))
        for s in listening:
            self.addCleanup(s.close)
        user = pwd.getpwnam("1ma-finder")
        outside = json.loads(run(PYTHON, "-I", HOME / "probe.py", str(port), user=user.pw_uid, group=user.pw_gid, extra_groups=[]))
        self.assertEqual([outside[k] for k in ("connect 4", "connect 6", "/tmp", "/var/tmp", "/dev/shm")], ["done"] * 5)

        drop = Path(f"/run/systemd/system/{UNIT}.d/probe.conf")
        drop.parent.mkdir(parents=True)
        drop.write_text(f"[Service]\nType=oneshot\nRestart=no\nExecStart=\nExecStart={PYTHON} -I -B {HOME}/probe.py {port}\n")
        run("systemctl", "daemon-reload")
        run("systemctl", "start", UNIT)
        inside = json.loads(next(line for line in journal().splitlines() if line.startswith("{")))
        drop.unlink()
        run("systemctl", "daemon-reload")

        names = inside.pop("names")
        self.assertNotIn("done", inside.values(), inside)
        known = {"HOME", "LANG", "LOGNAME", "PATH", "SHELL", "USER", "INVOCATION_ID", "JOURNAL_STREAM", "RUNTIME_DIRECTORY", "SYSTEMD_EXEC_PID", "MEMORY_PRESSURE_WATCH", "MEMORY_PRESSURE_WRITE"}
        always = {line.partition("=")[0] for line in run("systemctl", "show-environment").splitlines()}  # every unit here gets them
        self.assertLessEqual(set(names), known | always)

    def test_2_it_answers_its_group_and_writes_nothing_of_a_request(self):
        run("systemctl", "start", UNIT)
        for _ in range(300):
            if "finder: ready" in journal():
                break
            subprocess.run(["sleep", "0.1"])
        else:
            self.fail(journal())  # no request was sent yet
        nobody, group = pwd.getpwnam("nobody"), pwd.getpwnam("1ma-finder").pw_gid

        def ask(line, groups):
            return subprocess.run([sys.executable, "-c", ASK], input=line, capture_output=True, user=nobody.pw_uid, group=nobody.pw_gid, extra_groups=groups)

        text = json.dumps([{"text": f"Вчера звонила {PLANTED}, +375 29 123-45-67."}]).encode() + b"\n"
        given = json.loads(ask(text, [group]).stdout)
        self.assertEqual((given["status"], len(given["items"][0]["places"])), ("ok", 2))
        self.assertIn(b"PermissionError", ask(text, []).stderr)
        self.assertEqual(json.loads(ask(f'[{{"text": "{PLANTED}'.encode() + b"\n", [group]).stdout)["status"], "refused")
        run("systemctl", "stop", UNIT)
        written = journal()
        self.assertIn("finder: ready", written)
        for part in (*PLANTED.split(), "Лук", "123-45", "\\u041b", "telemetry"):
            self.assertNotIn(part, written)


if __name__ == "__main__":
    unittest.main()
