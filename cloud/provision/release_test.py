"""Run a real transaction in a disposable tree, with fake units, SDK and restic."""
import json
from pathlib import Path
import runpy
import sqlite3
import subprocess
import sys
from unittest import TestCase
from unittest.mock import patch

root = Path(sys.argv[1])
node, scenario = sys.argv[2:]
state = root / "var/lib/1ma-backup"
base = root / "opt/company"
backup = runpy.run_path("cloud/backup/backup")
release = runpy.run_path("cloud/provision/release")
transaction = release["transaction"]
current = base / "current"
people = base / "people"
units = []
links = []
checks = []
running = True


def pins(char):
    return dict(release=char*40, serviceDigest=char*64, workerDigest="a"*64)


def location(build):
    return base / "releases" / build["serviceDigest"]


old, new, stale = map(pins, "abc")
for build in (old, new, stale):
    (location(build) / "service/cloud/health").mkdir(parents=True)
    (location(build) / "service/team").mkdir()
    (location(build) / "service/cloud/health/same.timer").write_text("same")
    (location(build) / "service/team/changed.timer").write_text(build["release"])
(location(new) / "service/team/new.timer").touch()
current.symlink_to(location(old))
people.symlink_to(location(old))
registry = root / "registry.json"
registry.write_text(json.dumps(dict(people=dict(ann={}) if scenario == "people" else {})))
header = root / "header"
header.write_text(json.dumps(dict(op="update", source=old, target=new)))
(base / "release-check.mjs").write_bytes(Path("cloud/provision/release-check.mjs").read_bytes())
package = base / "node_modules/bb-app"
package.mkdir(parents=True)
(package / "index.js").write_text("""
process.getgroups = () => [];
globalThis.fetch = async () => ({ok:true});
let [first, later] = process.argv.slice(3);
if (first === "drain") first = process.argv[5];
exports.BBSdk = class {
  plugins = {
    list: async () => ({plugins:[{id:"automations", enabled:true}]}),
    disable: async () => { if (first === "running") throw Error(); },
    callRpc: async ({method, input}) => {
    if (method === "automations_overview")
      return {automations:[{project:{id:"p"},automation:{id:"a",execution:{mode:"script"}}}]};
    if (method === "automations_runs") {
      if (input.cursor || input.limit !== 200) throw Error("expected one page of 200");
      const runs = [...Array(20).fill({status:"skipped"}), {status:first}];
      return {runs,nextCursor:"older"};
    }
    if (method === "bots.v2.setIntake") {
      require("node:fs").writeFileSync("intake", String(input.paused));
      return input;
    }
    if (method !== "bots.v2.telegramHealth") throw Error();
    const state = first;
    first = later;
    return [{state}];
  }};
  threads = {list: async () => [{activity:{[first]:1}}]};
};
""")


if scenario == "stopped":
    for activity in ("running", "activeBackgroundAgentCount", "activeBackgroundCommandCount", "activeWorkflowCount", "idle"):
        output = subprocess.check_output([node, base / "release-check.mjs", "switches", "drain", "{}", activity])
        assert json.loads(output) == (activity == "idle"), activity


def command(*args, **options):
    global running
    if args[0] == base / "service/bin/node":
        action = args[2]
        checks.append((current.resolve().name[0], action, options["timeout"]))
        if action == "pause":
            (state / "held.json").write_text('{"company":{"paused":false}}')
            return b'{"skipped":[]}'
        if action == "backup":
            return b'{"people":{}}'
        if action == "putback":
            assert not (state / "update.json").exists()
            (current / "intake").write_text("false")
        return b'[]'
    if args[0] == base / "service/cloud/provision/units":
        links.append((args[1], current.resolve().name[0], people.resolve().name[0]))
        if scenario in ("units", "waiting") and current.resolve() == location(new) or scenario == "idle" and args[1] == "start":
            raise subprocess.CalledProcessError(1, args)
        return
    if args[0] == "systemctl":
        units.append(args[1:])
        if scenario == "files" and args[1] != "stop" and "1ma-team.service" in args and current.resolve() == location(old):
            raise subprocess.CalledProcessError(1, args)
        if "company.service" in args:
            running = args[1] == "start"
        return
    if args[0] == "curl" and "/run/1ma-team/sock" in args:
        checks.append((current.resolve().name[0], "files", options.get("timeout")))
        if scenario == "files":
            raise subprocess.CalledProcessError(7, args)
        return
    if args[0] == "curl":
        assert args[-1] == "http://localhost/join"
        checks.append((current.resolve().name[0], "page", options.get("timeout")))
        return b"204" if scenario == "pages" else b"200"
    assert args[0] == "setpriv"
    action = args[-1]
    checks.append((current.resolve().name[0], action, options["timeout"]))
    if action == "state":
        status = "stopped" if scenario == "stopped" else "polling"
    elif action == "ready":
        if scenario == "failed-fallback" and current.resolve() == location(new):
            (root.parent / "fail-restore").touch()
            (root / "var/lib/1ma/migrated").touch()
            raise ValueError()
        status = "network" if scenario == "outage" and current.resolve() == location(new) else "paused"
        if scenario == "rollback-ready" and current.resolve() == location(old):
            status = "network"
    else:
        status = "polling" if scenario in ("retention", "rollback", "failed-rollback", "pages", "files",
                                                    "people", "units", "waiting", "idle", "person") else "network"
    later = "polling" if scenario == "retry" else status
    return subprocess.run([node, base / "release-check.mjs", action, status, later],
                          check=True, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          cwd=current.resolve(), timeout=2 if scenario == "outage" else 6).stdout


def stop(*extra):
    command("systemctl", "stop", "company.service")


paths = location(old) / "service/cloud/backup/paths.json"
paths.parent.mkdir()
(location(new) / "service/cloud/backup").symlink_to(paths.parent)
paths.write_text(json.dumps({key: str(root / path.lstrip("/"))
                             for key, path in json.loads(Path("cloud/backup/paths.json").read_text()).items()}))


def local(path):
    if str(path).startswith("/opt/") or str(path).startswith("/etc/"):
        return root / str(path)[1:]
    return Path(path)


backup["stop_writers"] = stop
with patch("os.sync"), patch.dict(transaction.__globals__, BASE=base, CURRENT=current, STATE=state,
                BLOCKED=state / "blocked", PREVIOUS=state / "rollback.json",
                PEOPLE=people, UPDATE=state / "update.json", HELD=state / "held.json", REGISTRY=registry,
                Path=local, run=command, verify=location), patch.object(runpy, "run_path", return_value=backup):
    if scenario in ("rollback", "failed-rollback", "rollback-ready", "people"):
        assert release["change"]("update", old, new) == "updated"
        header.write_text(json.dumps(dict(op="rollback", source=new, target=old)))
        if scenario == "rollback":
            path = state / "rollback.json"
            original = path.read_bytes()
            saved = json.loads(original)
            del saved["held"]
            path.write_text(json.dumps(saved))
            before = len(units), len(checks)
            with TestCase().assertRaises(KeyError):
                release["change"]("rollback", new, old)
            assert (len(units), len(checks)) == before and current.resolve() == location(new)
            path.write_bytes(original)
        if scenario == "failed-rollback":
            (root.parent / "fail-restore").touch()
        ledger = sqlite3.connect(root / "var/lib/1ma-proxy/usage.db")
        ledger.executescript("create table usage(cost integer); insert into usage values(42);")
        ledger.close()
    if scenario == "retry":
        scenario = "outage"
        previous, restoring, update = (state / name for name in ("previous", "restoring", "update.json"))
        def attempt():
            return release["change"]("update", old, new)
        previous.mkdir()
        (previous / "original").write_bytes(b"manual")
        assert attempt() == "release_invalid"
        assert (previous / "original").read_bytes() == b"manual"
        previous.rename(root / "manual")
        unlink = Path.unlink
        for after in (False, True):
            def cut(path, **kw):
                if path != update or after:
                    unlink(path, **kw)
                if path == update:
                    raise KeyboardInterrupt
            with patch.object(Path, "unlink", cut), TestCase().assertRaises(KeyboardInterrupt):
                attempt()
            assert restoring.exists() and not previous.exists() and update.exists() != after
            if not after:
                data = root / "var/lib/1ma/data/company-ready"
                usage = root / "var/lib/1ma-proxy/usage.db"
                data.write_text("changed")
                usage.write_bytes(b"42")
                assert attempt() == "update_failed"
                assert not any(p.exists() for p in (previous, restoring, update))
                assert data.read_text() == "configured\n" and usage.read_bytes() == b"42"
        scenario = "retry"
    result = transaction(header)
    assert not (state / "restoring").exists()
print(json.dumps(dict(result=result, running=running, units=units, links=links, checks=checks)))
