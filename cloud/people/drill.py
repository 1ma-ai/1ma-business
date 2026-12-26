from http.client import HTTPResponse, HTTPConnection
import atexit
import base64
import fcntl
import hashlib
import select
import threading
import errno
import signal
import runpy
from unittest.mock import patch
import json
import os
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

root = Path("/opt/company/service")
node = [root / "bin/node", root / "cloud/people/people.mjs"]
state = Path("/var/lib/1ma-people")
keys = Path("/run/1ma-keys")
payers = Path("/run/1ma-model-people")
names = Path("/var/lib/1ma-names")
company = Path("/srv/company")

def run(*args, **kw):
    return subprocess.check_output(args, text=True, **kw).strip()

def request(verb, *, refused=False, entry=False, **args):
    data = json.dumps(dict(verb=verb, **args)) + "\n"
    if verb == "admin" and not entry:
        reply = json.loads(run(*node, input=data))
    else:
        reply = json.loads(run("setpriv","--reuid=1ma-entry","--regid=1ma-entry","--clear-groups",
            "python3","-I",__file__,"entry",input=data))
    if refused != ("error" in reply):
        raise AssertionError((verb, reply.get("error")))
    return reply

if sys.argv[1:] == ["entry"]:
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(30)
        s.connect("/run/1ma-people.sock")
        s.sendall(sys.stdin.buffer.readline())
        print(s.makefile().readline())
    sys.exit()

def door(slug):
    s = socket.socket(socket.AF_UNIX)
    s.settimeout(4)
    s.connect("/run/1ma-door/" + slug + ".sock")
    return s


def http(slug, path, auth="", expected=200):
    with door(slug) as s:
        s.sendall(f"GET /{path} HTTP/1.1\r\nHost: localhost\r\nAuthorization: {auth}\r\nConnection: close\r\n\r\n".encode())
        reply = http_client(s)
        assert reply.status == expected, (path, reply.status)
        return reply.read().decode()


def http_client(s):
    reply = HTTPResponse(s)
    reply.begin()
    return reply


def websocket(slug, auth):
    s = door(slug)
    nonce = base64.b64encode(os.urandom(16)).decode()
    s.sendall(f"GET / HTTP/1.1\r\nHost: localhost\r\nAuthorization: {auth}\r\nConnection: Upgrade\r\nUpgrade: websocket\r\nSec-WebSocket-Version: 13\r\nSec-WebSocket-Key: {nonce}\r\n\r\n".encode())
    assert http_client(s).status == 101
    assert not select.select([s], [], [], 0.1)[0]
    return s


def ended(s):
    with s:
        try:
            assert s.recv(1) == b""
        except ConnectionResetError:
            pass


def tcp(addr, port):
    return socket.create_connection((addr, port), timeout=0.4)


def unix(path):
    s = socket.socket(socket.AF_UNIX)
    s.settimeout(1)
    s.connect(path)
    return s


def denied(call, *args):
    try:
        call(*args)
    except OSError:
        return
    raise AssertionError((call.__name__, args))


def ask(key):
    c = HTTPConnection("127.0.0.1", 18443, timeout=10)
    c.request("POST", "/v1/chat/completions", json.dumps({
        "model": "company", "messages": [{"role": "user", "content": "Hi"}]}),
        {"Authorization": "Bearer " + key, "Content-Type": "application/json"})
    return c.getresponse().status


def probe(t):
    import pty
    import urllib.request
    home = Path.home()
    assert os.getuid() == t["uid"]
    assert t["unit"] in Path("/proc/self/cgroup").read_text()
    action = t["action"]
    if action == "touch":
        (home / "alive").touch()
        return
    if action == "hold":
        # It does not listen to the signal to stop.
        if not os.fork():
            signal.signal(signal.SIGTERM, signal.SIG_IGN)
            for folder in t["folders"]:
                os.listdir(os.open(folder, os.O_RDONLY))
            (home / "holding").touch()
            time.sleep(600)
            os._exit(0)
        return
    if action == "chat":
        assert ask(Path("/run/1ma-model.key").read_text()) == 200
        return
    if action == "disk":
        try:
            with (home / "full").open("wb") as out:
                for _ in range(80):
                    out.write(bytes(1024 * 1024))
        except OSError as e:
            assert e.errno == errno.EDQUOT
            return
        raise AssertionError("no block limit")
    if action == "inodes":
        try:
            for n in range(40000):
                (home / str(n)).touch()
        except OSError as e:
            assert e.errno == errno.EDQUOT
            return
        raise AssertionError("no inode limit")
    if action == "tasks":
        done = threading.Event()
        threads = []
        try:
            for _ in range(1100):
                worker = threading.Thread(target=done.wait, args=(5,))
                worker.start()
                threads.append(worker)
        except RuntimeError:
            assert len(threads) > 900
            return
        finally:
            done.set()
        raise AssertionError("no task limit")
    if action == "memory":
        Path("/proc/self/oom_score_adj").write_text("900")
        block = bytearray(600 * 1024 * 1024)
        assert block[0] == 0
        return
    if action == "catch":
        # Stop a process that the helper runs as this person and look at the
        # server through it.
        (home / "watching").touch()
        end = time.monotonic() + 20
        while time.monotonic() < end:
            for entry in os.listdir("/proc"):
                try:
                    if not entry.isdigit() or t["unit"] in Path("/proc", entry, "cgroup").read_text():
                        continue
                    view = f"/proc/{entry}/root"
                    os.listdir(view)
                    os.kill(int(entry), signal.SIGSTOP)
                except OSError:
                    continue
                denied(os.listdir, view + "/opt/company")
                denied(unix, view + "/run/dbus/system_bus_socket")
                assert sorted(os.listdir(view + "/opt")) == ["1ma", "1ma-opencode"]
                time.sleep(12)
                return
        raise AssertionError("no process of the helper seen")
    if action == "unfiltered":
        for ip, port in t["targets"]:
            tcp(ip, port).close()
        return
    assert Path("/etc/1ma-managed-sign-in").is_file()
    assert socket.gethostbyname("github.com")
    assert urllib.request.urlopen("https://github.com",timeout=8).status == 200
    assert ask(Path("/run/1ma-model.key").read_text()) == 200
    assert ask("0" * 64) == 403
    master, slave = pty.openpty()
    assert run("sh","-c","test -t 0 && echo terminal", stdin=slave) == "terminal"
    (home / "own").write_text("own")
    assert (home / "own").read_text() == "own"
    for folder in ("/tmp", "/var/tmp", "/dev/shm"):
        Path(folder, "own").write_text("own")
    for folder, name in t["files"]:
        path = Path(folder) / name
        denied(path.read_bytes)
        denied(path.open, "ab")
        denied(os.listdir, folder)
    pid = t["pid"]
    assert str(pid) not in os.listdir("/proc")
    denied(Path(f"/proc/{pid}/cmdline").read_bytes)
    denied(os.kill, pid, signal.SIGCONT)
    for path in t["sockets"]:
        denied(unix, path)
    for ip, port in t["targets"] + [["127.0.0.1", t["browser"]], ["::1", t["port"]]]:
        denied(tcp, ip, port)
    denied(socket.socket, socket.AF_INET6, socket.SOCK_STREAM)
    assert "NoNewPrivs:\t1" in Path("/proc/self/status").read_text()
    for cmd in (["sudo","-n","true"], ["unshare","-U","true"], ["unshare","-n","true"],
                ["systemd-run","--on-active=1h","true"], ["crontab","-"]):
        result = subprocess.run(cmd, input=b"0 1 * * * true\n", capture_output=True, timeout=5)
        assert result.returncode, cmd
    assert run("/opt/1ma/test-id", "-u") == str(os.getuid())
    denied(socket.socket, socket.AF_INET, socket.SOCK_RAW, socket.IPPROTO_ICMP)
    print("isolation, gateway, DNS, https, terminal OK", file=sys.stderr)


if sys.argv[1:] == ["probe"]:
    probe(json.loads(Path("/opt/1ma/targets.json").read_text()))
    sys.exit()

if sys.argv[1:] == ["fixture"]:
    with socket.create_server(("0.0.0.0", 38896)) as s:
        print("ready", flush=True)
        while True:
            s.accept()[0].close()


class Gateway:
    """The real gateway as its own user. Only the vendor behind it is made up."""
    ledger = Path("/var/lib/drill-gateway")
    process = None

    def __init__(self):
        run("install", "-d", "-m700", "-o1ma-proxy", "-g1ma-proxy", self.ledger)
        (root / "gateway.mjs").write_text("""
import { DatabaseSync } from "node:sqlite";
import { Gateway } from "./cloud/proxy/gateway.mjs";
import { model } from "./cloud/proxy/server.mjs";
const usage = { prompt_tokens: 1, completion_tokens: 1, total_tokens: 2 };
const reply = [
  { choices: [{ index: 0, delta: { role: "assistant", content: "Hi" }, finish_reason: null }] },
  { choices: [{ index: 0, delta: {}, finish_reason: "stop" }] },
  { choices: [], usage },
].map((part) => "data: " + JSON.stringify(part) + "\\n\\n").join("") + "data: [DONE]\\n\\n";
const policy = { endpoint: "https://vendor.example/v1/chat/completions", model: "drill",
  context: 1000, input: 1, output: 1, limit: 1e9 };
const send = async () => new Response(reply);
const gateway = new Gateway(new DatabaseSync(process.argv[2]), policy, "f".repeat(64), send);
gateway.save("key-of-the-vendor");
model(gateway).listen(18443, "127.0.0.1", () => console.log("ready"));
""")
        atexit.register(self.stop)

    def start(self):
        self.process = subprocess.Popen(["setpriv", "--reuid=1ma-proxy", "--regid=1ma-proxy", "--clear-groups",
            root / "bin/node", root / "gateway.mjs", self.ledger / "usage.db"], stdout=subprocess.PIPE)
        assert self.process.stdout.readline() == b"ready\n"

    def stop(self):
        if self.process:
            self.process.kill()
            self.process.wait()
            self.process = None
            denied(tcp, "127.0.0.1", 18443)

    def last(self):
        with sqlite3.connect(self.ledger / "usage.db") as db:
            return db.execute("select slug, outcome from usage order by rowid desc limit 1").fetchone()


def unit(slug):
    return "1ma-person@" + slug + ".service"


def pid(slug):
    return int(run("systemctl", "show", "-p", "MainPID", "--value", unit(slug)))


def user(slug, *args, **kw):
    name = "1ma-p-" + slug
    return run("setpriv", "--reuid=" + name, "--regid=" + name, "--clear-groups", *args, **kw)


def home(slug):
    return Path("/var/lib/1ma-homes", slug)


def test(action, slug):
    print(action, flush=True)
    (root / "targets.json").write_text(json.dumps(dict(targets, action=action, slug=slug,
        uid=int(run("id", "-u", "1ma-p-" + slug)), unit=unit(slug))))
    return subprocess.run(["systemctl", "reload", unit(slug)]).returncode


def fixture():
    # A private network and a metadata address belonging only to this fixture.
    run("ip", "netns", "add", "fixture")
    run("ip", "link", "add", "fixture0", "type", "veth", "peer", "name", "eth0", "netns", "fixture")
    run("ip", "addr", "add", "198.51.100.1/30", "dev", "fixture0")
    run("ip", "link", "set", "fixture0", "up")
    ns = ["ip", "-n", "fixture"]
    run(*ns, "link", "set", "eth0", "up")
    run(*ns, "addr", "add", "198.51.100.2/30", "dev", "eth0")
    run(*ns, "route", "add", "default", "via", "198.51.100.1")
    for ip in ["10.77.0.1", "169.254.169.254"]:
        run(*ns, "addr", "add", ip + "/32", "dev", "eth0")
        run("ip", "route", "replace", ip + "/32", "via", "198.51.100.2")
    process = subprocess.Popen(["ip", "netns", "exec", "fixture", "python3", "-I", __file__, "fixture"],
                               stdout=subprocess.PIPE)
    assert process.stdout.readline() == b"ready\n"
    return process


def isolation():
    global targets
    run("ip","addr","add","192.0.2.1/32","dev","lo")
    external = fixture()
    listener = socket.create_server(("0.0.0.0", 0))
    port = listener.getsockname()[1]
    ipv6 = socket.create_server(("::1", port), family=socket.AF_INET6)
    tcp("::1", port).close()
    browser = int(user(b, "cat", home(b) / "port"))
    sockets = ["/run/1ma-door/" + s + ".sock" for s in (a,b)]
    sockets += ["/run/1ma-people.sock", "/run/dbus/system_bus_socket", "/run/systemd/private"]
    for path in sockets:
        unix(path).close()
    files = []
    for path in ["/var/lib/1ma", "/var/lib/1ma-proxy", "/var/lib/1ma-worker", "/var/log", "/opt/company"]:
        folder = Path(path)
        folder.mkdir(exist_ok=True)
        (folder / "marker").write_text("outside")
        files.append([path, "marker"])
        assert "marker" in os.listdir(folder) and (folder / "marker").read_text() == "outside"
    user(b, "ls", home(b))
    user(b, "touch", home(b) / "marker")
    user(b, "cat", home(b) / "marker")
    files.append([str(home(b)), "marker"])
    os.kill(pid(b), signal.SIGCONT)
    assert Path(f"/proc/{pid(b)}/cmdline").read_bytes()
    addresses = [["10.213.0.10",p] for p in (38886,38896,browser)]
    addresses += [[ip,port] for ip in ("10.213.0.5","192.0.2.1")]
    addresses += [[ip,38896] for ip in ("10.77.0.1","169.254.169.254")]
    targets = dict(other=b,pid=pid(b),sockets=sockets,files=files,targets=addresses,browser=browser,port=port)
    # Positive controls from inside the very unit, with the filter removed.
    run("nft","delete","table","inet","people")
    try:
        for ip, dest in addresses:
            tcp(ip,dest).close()
        assert test("unfiltered", a) == 0
    finally:
        run("nft","-f","/etc/1ma-people/people.nft")
    assert test("isolated",a) == 0
    assert gateway.last() == (a, "ok")
    run("systemctl","restart","nftables")
    assert test("after nft restart",a) == 0
    external.terminate()
    external.wait()
    listener.close()
    ipv6.close()


gateway = Gateway()
gateway.start()
print("admin", flush=True)
admin = request("admin",name="A",user=1)
a = admin["slug"]
# The place is that account's alone, and no answer on the socket tells which one it is.
before = (state/"links.json").read_text()
request("admin",name="B",user=2,refused=True)
assert (state/"links.json").read_text() == before
session = request("redeem", invite=admin["invite"])["session"]
copy_name = "Example-Nightly-Removal"
b = request("add",session=session,name=copy_name)["slug"]
print("two people",flush=True)
assert http(a,"health") == http(b,"health") == "ok"
isolation()


def change(name, edit):
    path = state / (name + ".json")
    data = json.loads(path.read_text())
    edit(data)
    path.write_text(json.dumps(data))


def standing(slug):
    return next(p["standing"] for p in request("list",session=session)["people"] if p["slug"] == slug)


def relink(slug):
    return request("link",session=session,slug=slug,standing=standing(slug))["invite"]


def digest(key):
    return hashlib.sha256(key.encode()).hexdigest()


def mapped(slug):
    return [f.name for f in payers.iterdir() if f.is_file() and f.read_text() == slug]


def paired(slug):
    key = (keys / slug).read_text()
    assert mapped(slug) == [digest(key)], mapped(slug)
    return key


def sweep():
    run(*node, "sweep")


def named():
    return json.loads((names / "names.json").read_text())


def settled():
    people = json.loads((state / "registry.json").read_text())["people"]
    # The service of the company files is told the same.
    assert {n: (p["name"], p["state"]) for n, p in named().items()} == {
        str(p["n"]): (p["name"], p["state"]) for p in people.values() if "name" in p}
    for slug, person in people.items():
        if person["state"] == "active":
            paired(slug)
        else:
            assert not (keys / slug).exists() and not mapped(slug), person["state"]


def pays(slug, key):
    assert ask(key) == 200
    assert gateway.last() == (slug, "ok")


def model_keys():
    print("model keys", flush=True)
    first, second = paired(a), paired(b)
    file = payers / digest(first)
    assert run("stat", "-c%U:%G:%a", payers) == "root:1ma-proxy:750"
    assert run("stat", "-c%U:%G:%a", file) == "root:1ma-proxy:440"
    for command in (["ls", payers], ["cat", file]):
        for slug in (a, b):
            try:
                user(slug, *command, stderr=subprocess.DEVNULL)
            except subprocess.CalledProcessError:
                continue
            raise AssertionError("an employee reads " + str(command[1]))
    pays(a, first)
    pays(b, second)

    print("repair", flush=True)
    (payers / digest(second)).unlink()
    assert ask(second) == 403
    sweep()
    assert paired(b) == second
    pays(b, second)
    (payers / digest(second)).unlink()
    relink(b)
    assert paired(b) == second

    print("replaced key", flush=True)
    (keys / b).unlink()
    (payers / (digest("other") + ".tmp")).write_text(b)
    relink(b)
    fresh = paired(b)
    assert fresh != second and ask(second) == 403
    assert test("chat", b) == 0
    assert gateway.last() == (b, "ok")

    print("gateway stopped", flush=True)
    gateway.stop()
    c = request("add", session=session, name="C")["slug"]
    gateway.start()
    third = paired(c)
    pays(c, third)
    gateway.stop()
    relink(b)
    request("remove", session=session, slug=c)
    assert not mapped(c)
    gateway.start()
    assert ask(third) == 403
    pays(b, paired(b))
    pays(a, first)

    print("interrupted removals", flush=True)
    for orphan in ("mapping", "own file"):
        relink(c)
        key = paired(c)
        assert key != third
        pays(c, key)
        (keys / c if orphan == "mapping" else payers / digest(key)).unlink()
        change("registry", lambda db: db["people"][c].update(
            state="removed", removedAt=0, eraseAt=time.time() * 1000 + 86400000))
        for _ in range(2):
            sweep()
            settled()
        assert ask(key) == 403
        third = key
    relink(c)
    key = paired(c)
    obstacle = payers / "obstacle"
    obstacle.mkdir()
    request("remove", session=session, slug=c, refused=True)
    assert "stopped" not in json.loads((state / "registry.json").read_text())["people"][c]
    obstacle.rmdir()
    sweep()
    assert json.loads((state / "registry.json").read_text())["people"][c]["stopped"]
    settled()
    assert ask(key) == 403
    assert paired(a) == first
    return c


backup = runpy.run_path(str(root / "cloud/backup/backup"))
copy_unit = backup["unit"]
program = backup["run"]
file = Path("/var/lib/1ma-backup/homes.json")
blocks, inodes = (state / "quota").read_text().split()
bound = int(blocks) * 1024 + int(inodes) * 2048
target = home("drill")
run("useradd", "--system", "--user-group", "-M", "1ma-p-drill")
run("setquota", "-u", "1ma-p-drill", blocks, blocks, inodes, inodes, target.parent)
run("install", "-d", "-m700", "-o1ma-p-drill", "-g1ma-p-drill", target)
run("useradd", "--system", "--user-group", "-M", "1ma-worker")
run("chown", "-R", "1ma-worker:1ma-worker", "/var/lib/1ma-worker")
(root / "manifest.json").write_text(json.dumps(dict(built=1, source="a"*40)))
profile = Path("/etc/1ma-backup.env")
profile.write_text("RESTIC_REPOSITORY=/var/lib/drill-copies\nRESTIC_PASSWORD=" + os.urandom(16).hex())
profile.chmod(0o600)
env = backup["credentials"](profile)
run(root / "cloud/backup/backup", "init")
probe_copy = copy_unit(a, "save")
run(*probe_copy[:-3], "-c", """
import os, socket, sys
assert os.listdir(sys.argv[1])
assert not os.access("/etc/1ma-backup.env", os.R_OK)
try: socket.socket(socket.AF_INET)
except OSError: pass
else: raise AssertionError()
""", home(a))


def restore(entry):
    user("drill", "chmod", "-R", "u+rwX", target)
    user("drill", "find", target, "-mindepth", "1", "-delete")
    backup["unpack"](env, entry, "drill")


def night():
    program("backup", [], Path("/"))
    return json.loads(file.read_text())


def interruptions_of_copies():
    print("night, two homes", flush=True)
    user(b, "dd", "if=/dev/urandom", "of="+str(home(b)/"pad"), "bs=1M", "count=4", "status=none")
    old = night()
    old[b]["time"] -= 37 * 3600
    file.write_text(json.dumps(old))
    before = backup["inventory"](env)
    try:
        backup["save"](env, "1ma-person-"+b, copy_unit(b, "save"), 1024)
        raise AssertionError()
    except ValueError as error:
        assert str(error) == "size"
    assert backup["inventory"](env).keys() == before.keys()

    # With one end of the pipe waiting, neither tar can finish before the signal.
    start = subprocess.Popen
    def pause(args, **kw):
        process = start(args, **kw)
        if args[:2] == ["restic", "dump"] and args[-1] == "home.tar":
            process.send_signal(signal.SIGSTOP)
            sources.append(process)
        if args[0] != "systemd-run" or args[-1] not in (str(home(b)), str(target)):
            return process
        slug = Path(args[-1]).name
        for _ in range(500):
            found = subprocess.run(["pgrep", "-x", "-u", "1ma-p-"+slug, "tar"], capture_output=True)
            if found.stdout:
                break
            time.sleep(0.01)
        tar = int(found.stdout)
        reader = int(Path(f"/proc/{tar}/stat").read_text().split()[3])
        victim, sig = actions.pop(0)
        if victim == "remove":
            since = time.monotonic()
            request("remove", session=session, slug=b)
            assert time.monotonic() - since < 15 and not pid(b)
        else:
            if victim == "link":
                assert relink(b) and http(b, "health") == "ok"
            os.kill(tar if victim == "tar" else reader, sig)
        if sources:
            sources.pop().send_signal(signal.SIGCONT)
        return process

    sources = []
    with patch.object(subprocess, "Popen", pause):
        for victim in ("reader", "tar"):
            actions = [(victim, signal.SIGTERM), (victim, signal.SIGKILL)]
            current = night()
            assert not actions and current[b]["id"] == old[b]["id"]
            assert current[a]["id"] != old[a]["id"]
            old = current
            for sig in (signal.SIGTERM, signal.SIGKILL):
                actions = [(victim, sig)]
                try:
                    restore(old[b])
                    raise AssertionError()
                except ValueError:
                    assert not actions
        actions = [("link", signal.SIGKILL), ("remove", None)]
        assert night()[b]["id"] == old[b]["id"] and not actions
    assert not mapped(b) and not (keys/b).exists()
    relink(b)
    user(b, "rm", home(b)/"pad")
    health = Path("/var/lib/1ma-health")
    health.mkdir()
    run(node[0], "cloud/health/agent.mjs")
    assert json.loads((health/"status.json").read_text())["checks"]["backup"] == dict(code="homes", count=1)
    restore(old[b])
    assert (target/"pad").stat().st_size == 4 * 1024**2


def cut_night():
    print("interrupted night", flush=True)
    old = json.loads(file.read_text())
    old[a]["tried"] = 0
    file.write_text(json.dumps(old))
    user(b, "python3", "-c", "import sqlite3; sqlite3.connect('last').execute('create table t(x)')", cwd=home(b))
    user(a, "touch", home(a)/"recent")
    start = subprocess.Popen
    def cut(args, **kw):
        process = start(args, **kw)
        if args[0] == "systemd-run" and args[-1] == str(home(b)):
            # One complete archive, up to the start of the database archive.
            first = process.stdout.read(10240)
            assert len(first) == 10240
            chunks = [first]
            process.stdout.read1 = lambda size: chunks.pop() if chunks else os.kill(os.getpid(), signal.SIGKILL)
        return process
    child = os.fork()
    if not child:
        with patch.object(subprocess, "Popen", cut):
            night()
        os._exit(1)
    assert os.waitstatus_to_exitcode(os.waitpid(child, 0)[1]) == -signal.SIGKILL
    done = json.loads(file.read_text())
    assert done[a]["id"] != old[a]["id"] and done[b]["id"] == old[b]["id"]
    for _ in range(10):
        rows = backup["inventory"](env)
        orphan = next(k for k, row in rows.items() if "1ma-person-"+b in row["tags"])
        if orphan != done[b]["id"]:
            break
    assert orphan != done[b]["id"]
    assert len(backup["restic"](env, "dump", orphan, "home.tar")) == 10240
    records, bad = backup["nights"](env, rows)
    assert not bad and all(r["homes"].get(b, {}).get("id") != orphan for _, r in records.values())
    restore(next(iter(records.values()))[1]["homes"][b])
    assert (target/"pad").exists() and not (target/"last").exists()

    # A holds an exclusive lock, first writing, then at rest.
    with subprocess.Popen(["setpriv", "--reuid=1ma-p-"+a, "--regid=1ma-p-"+a, "--clear-groups",
                           "python3", "-c", """
import select, sqlite3, sys, time
db = sqlite3.connect("held", isolation_level=None)
db.executescript("pragma locking_mode=exclusive; pragma journal_mode=memory; pragma synchronous=off; create table t(x); insert into t values(0)")
print("ready", flush=True)
while not select.select([sys.stdin], [], [], 0.005)[0]:
    db.execute("update t set x=x+1")
print("quiet", flush=True)
sys.stdin.buffer.read()
"""], cwd=home(a), stdin=subprocess.PIPE, stdout=subprocess.PIPE) as writer:
        assert writer.stdout.readline() == b"ready\n"
        final = night()
        assert final[a]["id"] == done[a]["id"] and final[b]["id"] != done[b]["id"]
        writer.stdin.write(b"stop")
        writer.stdin.flush()
        assert writer.stdout.readline() == b"quiet\n"
        quiet = backup["save"](env, "1ma-person-"+a, copy_unit(a, "save"), bound)
    restore(dict(id=quiet))
    assert (target/"held").exists()
    rows = backup["inventory"](env)
    assert orphan not in rows
    records, bad = backup["nights"](env, rows)
    assert not bad
    latest = next(iter(records.values()))[1]
    for slug in (a, b):
        entry = latest["homes"][slug]
        assert entry["id"] == final[slug]["id"] and entry["id"] in rows
        restore(entry)
        assert (target/("recent" if slug == a else "last")).exists()
    user(a, "rm", home(a)/"held")


original_mask = os.umask(0o077)
interruptions_of_copies()
cut_night()
os.umask(original_mask)

c = model_keys()


def full_home():
    data = home(a)
    user(a, "python3", "-c", """
import os, sqlite3, sys
os.mkdir("closed")
db = sqlite3.connect("closed/book")
db.execute("create table t(x)")
db.execute("insert into t values(zeroblob(?))", (int(sys.argv[1]) * 530,))
db.commit()
db.close()
os.link("closed/book", "second")
os.chmod("closed", 0o555)
open("hidden", "wb").write(os.urandom(65536))
open("sparse", "wb").truncate(100000000)
""", blocks, cwd=data)
    user(a, "cp", "--reflink=always", data/"hidden", data/"clone")
    user(a, "chmod", "000", data/"hidden")
    with subprocess.Popen(["setpriv", "--reuid=1ma-p-"+a, "--regid=1ma-p-"+a, "--clear-groups",
                           "python3", "-c", """
import select, sqlite3, sys
db = sqlite3.connect("live", isolation_level=None)
db.executescript("pragma journal_mode=wal; pragma wal_autocheckpoint=1; create table t(x); insert into t values(1)")
print("ready", flush=True)
while not select.select([sys.stdin], [], [], 0.01)[0]:
    db.execute("update t set x=3-x")
db.close()
"""], cwd=data, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as writer:
        assert writer.stdout.readline() == b"ready\n"
        assert test("disk", a) == 0
        for flags in ([], ["--stopped"]):
            if flags:
                writer.stdin.close()
                assert writer.wait() == 0
                run("systemctl", "stop", unit(a))
                assert not pid(a)
            else:
                assert pid(a) and writer.poll() is None
            started = time.monotonic()
            key = backup["save"](env, "1ma-person-"+a, copy_unit(a, "save", *flags), bound)
            print("full home saved", flags, time.monotonic()-started, flush=True)
            restore(dict(id=key))
            usage = run("quota", "-u", "1ma-p-drill").splitlines()[-1].split()
            used, soft, hard, files, isoft, ihard = map(int, usage[-6:])
            # XFS rounds the installed KiB limit up to a filesystem block.
            kib = os.statvfs(target).f_frsize // 1024
            assert soft == hard == (int(blocks) + kib - 1) // kib * kib
            assert isoft == ihard == int(inodes)
            assert used <= int(blocks) and files <= int(inodes)
            assert (target/"closed").stat().st_mode & 0o777 == 0o555
            assert (target/"second").samefile(target/"closed/book")
            assert (target/"outside").readlink() == Path("/opt/company/marker")
            assert (target/"sparse").stat().st_blocks < 1000
            for name in ("full", "closed/book", "clone", "hidden", "sparse", "data/local-access-token"):
                assert (target/name).read_bytes() == (data/name).read_bytes()
            # Opening the restored database needs room to recreate SQLite's shared-memory index.
            user("drill", "rm", target/"full")
            user("drill", "python3", "-c", """
import sqlite3
db = sqlite3.connect("live")
assert db.execute("pragma integrity_check").fetchone() == ("ok",)
assert db.execute("select x from t").fetchone()[0] in (1, 2)
""", cwd=target)
    user(a, "chmod", "700", data/"closed")
    user(a, "rm", "-r", "full", "closed", "second", "sparse", "live", "clone", "hidden", cwd=data)
    run("systemctl", "start", unit(a))


def pressure():
    original = pid(b)
    errors = []
    end = threading.Event()

    def watch():
        while not end.is_set():
            try:
                assert http(b,"health") == "ok"
            except Exception as error:
                errors.append(error)
            end.wait(0.05)

    thread = threading.Thread(target=watch,daemon=True)
    thread.start()
    group = Path("/sys/fs/cgroup/1ma.slice/1ma-people.slice", unit(a))
    try:
        assert test("tasks", a) == 0
        assert int((group / "pids.events").read_text().split()[1]) > 0
        assert int((group/"memory.max").read_text()) == 512 * 1024 * 1024
        assert test("memory", a) != 0
        assert int(dict(line.split() for line in (group/"memory.events").read_text().splitlines())["oom_kill"]) > 0
        assert test("inodes", a) == 0
        assert test("touch", b) == 0
        user(a,"find",home(a),"-name","[0-9]*","-delete")
        user(a,"ln","-s","/opt/company/marker",home(a)/"outside")
        full_home()
        assert Path("/opt/company/marker").read_text() == "outside"
    finally:
        end.set()
        thread.join()
    assert not errors and pid(b) == original
    print("B stayed up throughout",flush=True)


pressure()


def pair(invite):
    redeemed = request("redeem", invite=invite)
    request("redeem", invite=invite, refused=True)
    identity = http(redeemed["slug"], "pair", redeemed["code"])
    assert identity and http(redeemed["slug"], "me", identity) == "ok"
    http(redeemed["slug"], "pair", redeemed["code"], 401)
    return identity


def silent(slug):
    denied(door,slug)
    assert not pid(slug)
    assert subprocess.run(["pgrep","-u","1ma-p-"+slug]).returncode == 1


def no_access(slug):
    assert not (keys / slug).exists() and not mapped(slug)
    silent(slug)


def erase_copies():
    print("nightly erasure", flush=True)
    success = file.with_name("last-success")
    marker = b"private-home-marker-for-erasure"
    user(b, "tee", home(b)/"private", input=marker.decode())
    execute = subprocess.run
    busy = []

    def observe(args, **kw):
        if phase == "seed" and args[:2] == ["restic", "backup"] and "1ma-nightly" in args:
            # Keep a record from another day through all of today's runs.
            args = [*args[:2], "--time", "2020-01-01 12:00:00", *args[2:]]
        pruning = args[:2] == ["restic", "prune"]
        if pruning and phase == "fail":
            raise subprocess.CalledProcessError(1, args)
        start = time.monotonic()
        result = execute(args, **kw)
        if phase == "registry" and args[:2] == ["restic", "dump"] and args[-1] == "1ma-registry.json":
            result.stdout = b""
        if pruning:
            print("prune seconds", time.monotonic()-start, flush=True)
            if phase == "busy":
                busy.append((result.returncode, bool(result.stderr), pack.exists()))
        return result

    def pending(slug):
        return json.loads((state/"registry.json").read_text())["people"][slug]["state"] == "erasing"

    phase = "seed"
    with patch.object(subprocess, "run", observe):
        old = night()
        rows = backup["inventory"](env)
        registry, = [k for k, row in rows.items() if "1ma-registry" in row["tags"]]
        assert copy_name.encode() in backup["restic"](env, "dump", registry, "/")
        assert marker in backup["restic"](env, "dump", old[b]["id"], "/")
        for slug in (b, c):
            if slug == c:
                data = Path(env["RESTIC_REPOSITORY"])/"data"
                before = set(data.glob("*/*"))
                user(c, "dd", "if=/dev/urandom", "of="+str(home(c)/"pad"), "bs=1M", "count=1", "status=none")
                backup["save"](env, "1ma-person-"+c, copy_unit(c, "save"), bound)
                pack = max(set(data.glob("*/*")) - before, key=lambda p: p.stat().st_size)
            change("registry",lambda db: db["people"][slug].update(eraseAt=0))
            if slug == b:
                request("link",session=session,slug=b,standing="removed",refused=True)
                (payers / digest("left behind")).write_text(b)
            sweep()
            assert pending(slug)
            success.write_text("123\n")
            if slug == b:
                phase = "registry"
                try:
                    night()
                    raise AssertionError()
                except SystemExit as error:
                    assert error.code == "registry-invalid"
                assert pending(b) and rows.keys() <= backup["inventory"](env).keys()
                phase = "fail"
            else:
                account = "1ma-p-"+c
                run("useradd", "-M", "-N", "-g", "nogroup", account)
                assert subprocess.run([*node, "erased", c]).returncode and pending(c)
                run("userdel", account)
                home(c).mkdir()
                assert subprocess.run([*node, "erased", c]).returncode and pending(c)
                home(c).rmdir()
                phase = "busy"
                run("mount", "--bind", pack, pack)
            try:
                night()
                raise AssertionError()
            except SystemExit as error:
                assert error.code == "prune-failed"
            finally:
                if phase == "busy":
                    run("umount", pack)
            if phase == "busy":
                assert busy == [(0, True, True)]
            assert pending(slug) and success.read_text() == "123\n"
            failed = json.loads(file.read_text())
            assert slug not in failed and failed[a]["id"] != old[a]["id"]
            rows = backup["inventory"](env)
            assert all("1ma-person-"+slug not in row["tags"] for row in rows.values())
            phase = "retry"
            old = night()
            assert int(success.read_text()) > 123
            assert json.loads((state/"registry.json").read_text())["people"][slug]["state"] == "erased"
            dry = run("restic", "prune", "--max-unused", "0", "--dry-run", env=env)
            assert "total prune: 0 blobs / 0 B" in " ".join(dry.split())
            if slug == c:
                assert not pack.exists()
                break
            rows = backup["inventory"](env)
            records, bad = backup["nights"](env, rows)
            assert not bad
            retained, = [k for k, row in rows.items() if "1ma-nightly" in row["tags"] and row["time"].startswith("2020-")]
            record, previous = records[retained]
            assert previous["homes"][b]["id"] not in rows
            for key, row in rows.items():
                contents = backup["restic"](env, "dump", key, "/")
                assert marker not in contents and copy_name.encode() not in contents
                allowed = key == record or "1ma-registry" in row["tags"]
                assert contents.count(b.encode()) == int(allowed)
            restore(old[a])
            assert (target/"recent").exists()


def life():
    global session
    print("expiry, reuse, reset",flush=True)
    invite = relink(b)
    request("admin",clear=True,entry=True,refused=True)
    request("remove",session=session,slug=a,refused=True)
    request("link",session=session,refused=True)
    request("list",session="invalid",refused=True)
    journal = run("journalctl","-b","--no-pager","-o","cat","-u","1ma-*")
    for value in (admin["invite"], invite, session):
        assert value not in journal
        assert value not in (state/"links.json").read_text()
        assert value not in (state/"registry.json").read_text()
    change("links",lambda db: db["invites"][b].update(until=0))
    request("redeem",invite=invite,refused=True)
    expired = relink(b)
    fresh = relink(b)
    # A valid token *behind* a link would authenticate if the helper followed it.
    # It stays in the home: the helper sees nothing else of the server's /var.
    local_file = home(b)/"data/local-access-token"
    decoy = home(b)/"decoy"
    user(b,"mv",local_file,decoy)
    user(b,"ln","-s",decoy,local_file)
    request("redeem",invite=fresh,refused=True)
    user(b,"mv","-T",decoy,local_file)
    with ThreadPoolExecutor() as pool:
        catch = pool.submit(test, "catch", b)
        while not (home(b)/"watching").exists():
            assert not catch.done()
            time.sleep(0.1)
        request("redeem",invite=fresh,refused=True)
        assert not catch.done()
    assert catch.result() == 0
    identity = pair(fresh)
    request("redeem",invite=expired,refused=True)
    ws = websocket(b,identity)
    local = ["ip","netns","exec","1ma-"+b,"setpriv","--reuid=1ma-p-"+b,
             "--regid=1ma-p-"+b,"--clear-groups","env","HOME="+str(home(b)),
             root/"bin/node",root/"cloud/people/access.mjs"]
    unused = run(*local,"mint")
    old = pid(b)
    fresh = relink(b)
    assert old != pid(b)
    ended(ws)
    http(b,"me",identity,401)
    http(b,"pair",unused,401)
    identity = pair(fresh)
    ws = websocket(b,identity)
    print("remove during recovery",flush=True)
    lock = os.open("/var/lib/1ma-backup",os.O_RDONLY)
    fcntl.flock(lock,fcntl.LOCK_EX)
    # A link that works, put there by hand: asking for one would end the open socket.
    good = digest("good")
    until = time.time() * 1000 + 600000
    change("links",lambda db: db["invites"].update({b: dict(hash=digest(good),until=until)}))
    for verb in ["list","add","link","admin","redeem"]:
        reply = request(verb,session=session,slug=b,invite=good,refused=True)
        assert reply["error"] == "Updating, try again in a few minutes"
    request("remove",session=session,slug=b)
    os.close(lock)
    ended(ws)
    no_access(b)
    run("systemctl","daemon-reexec")
    run("systemctl","start","1ma-people-sweep.service")
    no_access(b)
    assert subprocess.run(["systemctl","start",unit(b)]).returncode
    assert subprocess.run(["systemctl","start","1ma-person-door@"+b+".socket"]).returncode
    no_access(b)
    # Give the removed fixture a dummy file for the bind mount. Removing
    # only the start gate now makes the same forbidden start succeed.
    gate = Path("/run/systemd/system", "1ma-person-net@" + b + ".service.d")
    gate.mkdir()
    key = keys / b
    key.touch()
    assert subprocess.run(["systemctl","start",unit(b)]).returncode
    (gate/"control.conf").write_text("[Service]\nExecStartPre=\n")
    run("systemctl","daemon-reload")
    run("systemctl","start",unit(b))
    assert pid(b)
    run("systemctl","stop","1ma-person-net@" + b)
    key.unlink()
    (gate/"control.conf").unlink()
    run("systemctl","daemon-reload")
    no_access(b)
    print("return, erase, never reuse",flush=True)
    pair(relink(b))
    http(b,"me",identity,401)
    user(b,"ln","-s","/opt/company/marker",home(b)/"outside")
    old = relink(b)
    request("remove",session=session,slug=b)
    request("redeem",invite=old,refused=True)
    mask = os.umask(0o077)
    erase_copies()
    os.umask(mask)
    assert not mapped(b)
    assert not home(b).exists()
    assert subprocess.run(["id","1ma-p-"+b]).returncode
    assert Path("/opt/company/marker").read_text() == "outside"
    tombstone = json.loads((state/"registry.json").read_text())["people"][b]
    assert tombstone["state"] == "erased" and "name" not in tombstone
    assert request("add",session=session,name=copy_name)["slug"] != b
    request("admin",clear=True)
    request("list",session=session,refused=True)
    session = request("redeem",invite=request("admin",user=1)["invite"])["session"]
    assert request("list",session=session)["admin"] == a


life()


def interruptions():
    # The preload only runs in the root process under test.
    hook = root/"interrupt.mjs"
    hook.write_text("""
import fs from 'node:fs';
import child from 'node:child_process';
import { syncBuiltinESMExports } from 'node:module';
let remaining = Number(process.env.INTERRUPT);
function step() {
  if (--remaining === 0) process.kill(process.pid, process.env.SIGNAL ?? "SIGKILL");
}
function after(object, method, programs) {
  const original = object[method];
  object[method] = (...args) => {
    const value = original(...args);
    if (!programs || (programs.includes(args[0]) && args[1][0] !== "show")) step();
    return value;
  };
}
after(fs,"renameSync");
after(fs,"rmSync");
after(child,"execFileSync",["systemctl","groupadd","useradd","setquota","install","nsenter"]);
after(child,"spawnSync",["pkill"]);
syncBuiltinESMExports();
const log = console.log;
console.log = (...args) => {step(); log(...args);};
""")
    global session
    active = next(p["slug"] for p in request("list",session=session)["people"]
                  if p["state"] == "active" and p["slug"] != a)
    for verb in ["list","redeem","link","remove","admin","add"]:
        for n in range(1,30):
            print("interrupt",verb,n,flush=True)
            data = dict(verb=verb,session=session,name="Example",user=1,slug=active)
            if verb == "redeem":
                data.update(invite=relink(active))
            if verb == "link":
                data.update(standing=standing(active))
            before = json.loads((state/"registry.json").read_text())["people"]
            told = named()
            result = subprocess.run([node[0],"--import",hook,node[1]],input=json.dumps(data)+"\n",text=True,
                                    stdout=subprocess.PIPE,env=dict(os.environ,INTERRUPT=str(n)))
            done = result.returncode == 0
            if done:
                assert "error" not in json.loads(result.stdout)
            else:
                assert result.returncode == -signal.SIGKILL and result.stdout == ""
            sweep()
            settled()
            # The first cut is before the registry: nobody was removed or added.
            if verb == "remove" and n == 1:
                number = str(before[active]["n"])
                assert named()[number]["since"] != told[number]["since"]
            elif verb == "remove":
                sweep()
                no_access(active)
                relink(active)
            if verb == "admin":
                session = request("redeem",invite=request("admin",user=1)["invite"])["session"]
            if verb == "add":
                new = set(json.loads((state/"registry.json").read_text())["people"]) - set(before)
                assert len(new) == (n > 1)
                for slug in new:
                    assert http(slug,"health") == "ok"
                    request("remove",session=session,slug=slug)
                    no_access(slug)
            assert http(active,"health") == "ok"
            assert request("list",session=session)["admin"] == a
            if done:
                assert n >= 2
                break
        else:
            raise AssertionError(verb)


interruptions()


def people():
    return json.loads((state/"registry.json").read_text())["people"]


def completed(slug):
    return "stopped" in people()[slug]


def body(verb, slug, **more):
    return json.dumps(dict(verb=verb,session=session,slug=slug,**more)) + "\n"


def helper(*mode, text="", **env):
    process = subprocess.Popen([node[0],"--import",root/"interrupt.mjs",node[1],*mode],text=True,
        stdin=subprocess.PIPE,stdout=subprocess.PIPE,env=dict(os.environ,**env))
    process.stdin.write(text)
    process.stdin.flush()
    return process


def between_minutes():
    if time.time() % 60 > 40:
        time.sleep(61 - time.time() % 60)


def until(done, seconds=20):
    end = time.monotonic() + seconds
    while not done():
        assert time.monotonic() < end
        time.sleep(0.1)


def complete(slug):
    # The run of this minute may be at it already.
    for _ in range(20):
        run(*node,"removals")
        if completed(slug):
            return
        time.sleep(1)
    raise AssertionError(slug)


def removals():
    print("removals are completed every minute",flush=True)
    before = pid(a)
    busy, *slugs = [request("add",session=session,name="Example")["slug"] for _ in range(10)]
    # The first one's door takes for ever to stop.
    slow = "1ma-person-door@" + slugs[0] + ".socket"
    drop_in = Path("/run/systemd/system", slow + ".d")
    drop_in.mkdir()
    (drop_in/"slow.conf").write_text("[Socket]\nExecStopPost=/bin/sleep infinity\nTimeoutSec=infinity\n")
    run("systemctl","daemon-reload")
    # Just after a full minute, so all of them are there before the next one.
    time.sleep(61 - time.time() % 60)
    began = time.time()
    # A folder in place of a key's file fails one step and nothing else.
    obstacle = payers / "obstacle"
    obstacle.mkdir()
    request("remove",session=session,slug=slugs[8],refused=True)
    obstacle.rmdir()
    for slug, n in zip(slugs,[2,2,3,4,5,6,7,8]):
        assert helper(text=body("remove",slug),INTERRUPT=str(n)).wait() == -signal.SIGKILL
    assert [people()[slug]["state"] for slug in slugs] == ["removed"] * 9
    assert not any(map(completed,slugs))
    assert pid(slugs[0]) and pid(slugs[1]) and not pid(slugs[7])
    assert time.time() - began < 40
    # A new link for somebody else waits for a server that does not answer yet.
    time.sleep(max(0, began + 45 - time.time()))
    token = home(busy)/"data/local-access-token"
    waiting = body("link",busy,standing=standing(busy))
    user(busy,"rm",token)
    user(busy,"mkdir",token)
    link = helper(text=waiting)
    # The door of the first one and the network behind it have 15 seconds each.
    while not all(map(completed,slugs[1:])):
        assert time.time() - began < 105, [slug for slug in slugs if not completed(slug)]
        time.sleep(1)
    print("seconds:",round(time.time() - began),flush=True)
    assert link.poll() is None
    turn = os.open(state/"links.json.lock",os.O_RDONLY)
    denied(fcntl.flock,turn,fcntl.LOCK_EX | fcntl.LOCK_NB)
    os.close(turn)
    for slug in slugs[1:]:
        no_access(slug)
    assert not completed(slugs[0]) and standing(slugs[0]) != "removed"
    no_access(slugs[0])
    user(busy,"rmdir",token)
    assert "invite" in json.loads(link.communicate()[0])
    assert http(busy,"health") == "ok"
    (drop_in/"slow.conf").unlink()
    run("systemctl","daemon-reload")
    run("systemctl","kill","--signal=KILL",slow)
    complete(slugs[0])
    no_access(slugs[0])
    assert standing(slugs[0]) == "removed"
    settled()
    assert pid(a) == before

    slug = slugs[1]
    for first in ["remove","removals"]:
        print("one at a time, first",first,flush=True)
        relink(slug)
        between_minutes()
        if first == "remove":
            paused = helper(text=body("remove",slug),INTERRUPT="5",SIGNAL="SIGSTOP")
        else:
            helper(text=body("remove",slug),INTERRUPT="2").wait()
            paused = helper("removals",INTERRUPT="3",SIGNAL="SIGSTOP")
        assert os.WIFSTOPPED(os.waitpid(paused.pid,os.WUNTRACED)[1])
        second = helper("removals") if first == "remove" else helper(text=body("remove",slug))
        time.sleep(2)
        assert not completed(slug) and pid(slug)
        assert standing(slug) != "removed"
        request("link",session=session,slug=slug,standing=standing(slug),refused=True)
        paused.send_signal(signal.SIGCONT)
        assert paused.wait() == second.wait() == 0
        assert "error" not in (paused if first == "remove" else second).stdout.read()
        no_access(slug)
        assert standing(slug) == "removed"
        relink(slug)
        assert http(slug,"health") == "ok"
        paired(slug)

    print("the list says removed when it is over",flush=True)
    between_minutes()
    helper(text=body("remove",slug),INTERRUPT="2").wait()
    assert people()[slug]["state"] == "removed" and http(slug,"health") == "ok"
    assert standing(slug) != "removed"
    request("link",session=session,slug=slug,standing=standing(slug),refused=True)
    request("remove",session=session,slug=slug)
    no_access(slug)
    assert standing(slug) == "removed"
    relink(slug)
    between_minutes()
    # One step fails: their 1ma has ended all the same, and the run of a minute does the rest.
    obstacle.mkdir()
    request("remove",session=session,slug=slug,refused=True)
    assert standing(slug) != "removed"
    silent(slug)
    request("link",session=session,slug=slug,standing=standing(slug),refused=True)
    obstacle.rmdir()
    complete(slug)
    no_access(slug)
    assert standing(slug) == "removed"
    relink(slug)

    print("nobody is erased before that",flush=True)
    between_minutes()
    obstacle.mkdir()
    request("remove",session=session,slug=slug,refused=True)
    change("registry",lambda db: db["people"][slug].update(eraseAt=0))
    assert subprocess.run([*node,"sweep"]).returncode
    assert people()[slug]["state"] == "removed" and people()[slug]["name"] == "Example"
    assert standing(slug) != "removed" and named()[str(people()[slug]["n"])]["state"] == "removed"
    obstacle.rmdir()
    sweep()
    assert people()[slug]["state"] == "erasing" and not home(slug).exists()
    settled()


removals()


def files():
    """What a person's request to the service of the company files can still do while they are removed."""
    def ask(*asked, **query):
        user = "1ma-p-" + slug
        return subprocess.Popen(["setpriv","--reuid="+user,"--regid="+user,"--groups=1ma-people","python3","-I",
            root/"team/test/drill.py","call",*asked,json.dumps(query)],
            stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)

    def answer():
        # A removal kills what runs as this person, this process too.
        reply = ask("GET","/list")
        text = reply.communicate(b"")[0]
        return json.loads(text.partition(b"\n")[2]) if reply.returncode == 0 else {}

    slug = request("add",session=session,name="Files")["slug"]
    until(lambda: "items" in answer())
    print("removed at once, over when the lock was theirs",flush=True)
    end = threading.Event()

    def readers():
        # The next one has the lock before the last one lets it go.
        held = None
        while not end.wait(0.2):
            following = open(names/"lock")
            fcntl.flock(following,fcntl.LOCK_SH)
            if held:
                held.close()
            held = following
        held.close()

    with ThreadPoolExecutor() as pool:
        holding = pool.submit(readers)
        time.sleep(1)
        try:
            between_minutes()
            removal = helper(text=body("remove",slug))
            until(lambda: people()[slug]["state"] == "removed",5)
            assert named()[str(people()[slug]["n"])]["state"] == "removed"
            until(lambda: answer().get("code") == "who")
            assert "error" in json.loads(removal.communicate()[0])
            assert not completed(slug) and standing(slug) != "removed"
        finally:
            end.set()
        holding.result()
    until(lambda: completed(slug),90)
    no_access(slug)
    assert standing(slug) == "removed"

    # The real service, which halts once: when a file is to appear, or when all its bytes are there.
    (root/"team/halt.py").write_text("""
import os, signal, sys, threading
sys.path.insert(0, "/opt/company/service/team")
import store, team
point, rename, receive = sys.argv.pop(1), os.rename, store.Store.receive
def halt():
    # Sent to this thread: one for the process would let it run on for a moment.
    signal.pthread_kill(threading.get_ident(), signal.SIGSTOP)
def renamed(start, end):
    if str(end).startswith("/srv/company/files/"):
        halt()
    rename(start, end)
def received(*args):
    result = receive(*args)
    halt()
    return result
if point == "appears":
    os.rename = renamed
else:
    store.Store.receive = received
team.main()
""")
    drop_in = Path("/run/systemd/system/1ma-team.service.d/halt.conf")
    for point in ["appears","received"]:
        print("removed while a file",point,flush=True)
        relink(slug)
        drop_in.write_text(f"[Service]\nExecStart=\nExecStart=/usr/bin/python3 -I -B {root}/team/halt.py {point}"
            " --spare-bytes 50000000 --spare-files 100\n")
        run("systemctl","daemon-reload")
        run("systemctl","restart","1ma-team")
        until(lambda: "items" in answer())
        service = int(run("systemctl","show","-p","MainPID","--value","1ma-team"))
        file = company/"files"/(point + ".txt")
        saving = ask("PUT","/file",path=file.name)
        saving.stdin.write(b"begun before")
        saving.stdin.close()
        until(lambda: Path(f"/proc/{service}/stat").read_text().rpartition(")")[2].split()[0] == "T")
        between_minutes()
        removal = helper(text=body("remove",slug))
        # The removal kills this process, which stays listed as the person's until it is waited for.
        saving.wait(20)
        until(lambda: not pid(slug))
        if point == "appears":
            time.sleep(3)
            assert removal.poll() is None and standing(slug) != "removed" and not file.exists()
        else:
            assert "error" not in removal.communicate()[0]
        os.kill(service,signal.SIGCONT)
        if point == "appears":
            assert "error" not in removal.communicate()[0]
        until(lambda: not any((company/"incoming").iterdir()))
        assert file.exists() == (point == "appears")
        assert standing(slug) == "removed"
        no_access(slug)
    drop_in.unlink()
    run("systemctl","daemon-reload")
    run("systemctl","restart","1ma-team")

    print("a process that keeps folders of the company",flush=True)
    slug, *others = slugs = [request("add",session=session,name="Example")["slug"] for _ in range(10)]
    until(lambda: "items" in answer())
    for name in ["Open","Closed"]:
        assert json.loads(ask("PUT","/file",path=name+"/offer.docx").communicate(b"offer")[0].partition(b"\n")[2])["version"]
    folders = [company/tree/name for tree in ["files","text"] for name in ["Open","Closed"]]
    kept = {(place.st_dev,place.st_ino) for place in map(os.stat,folders)}
    targets["folders"] = ["/company/Open","/company/Closed","/company-text/Open","/company-text/Closed"]

    def keeps(slug):
        found = set()
        for number in subprocess.run(["pgrep","-u","1ma-p-"+slug],text=True,stdout=subprocess.PIPE).stdout.split():
            try:
                found |= {(place.st_dev,place.st_ino) for place in map(os.stat,Path("/proc",number,"fd").iterdir())}
            except OSError:
                pass  # It has just ended.
        return found & kept

    for slug in slugs:
        assert test("hold",slug) == 0
        until((home(slug)/"holding").exists)
    # What a closed folder will do to it, put there by hand.
    run("systemctl","stop","1ma-team")
    with sqlite3.connect(company/"journal.sqlite") as db:
        assert db.execute("DELETE FROM rights WHERE unit = (SELECT unit FROM item WHERE name = 'Closed')").rowcount == 1
    db.close()
    run("chown","-R","1ma-team:1ma-people",company/"journal.sqlite")
    run("systemctl","start","1ma-team")
    until(lambda: [place.stat().st_mode & 0o777 for place in folders] == [0o750,0o700] * 2)
    assert all(keeps(slug) == kept for slug in slugs)
    ends = []
    for n, slug in enumerate(others,2):
        between_minutes()
        assert helper(text=body("remove",slug),INTERRUPT=str(n)).wait() == -signal.SIGKILL
        ends.append(not keeps(slug))
        assert ends[-1] or standing(slug) != "removed"
    assert not ends[0] and ends[-1], ends
    for slug in others:
        complete(slug)
        assert not keeps(slug) and standing(slug) == "removed"
        no_access(slug)
    slug = slugs[0]
    request("remove",session=session,slug=slug)
    assert not keeps(slug) and standing(slug) == "removed"
    no_access(slug)


files()


def handover():
    global session
    files = [state/"registry.json", state/"links.json"]

    def refuse(message, **args):
        before = [file.read_text() for file in files]
        assert request("admin",refused=True,**args)["error"] == message
        assert [file.read_text() for file in files] == before
        assert request("list",session=session)["admin"] == a

    print("who can come next",flush=True)
    anna, namesake, gone = [request("add",session=session,name=name)["slug"] for name in ["Anna","Anna","Gone"]]
    request("remove",session=session,slug=gone)
    refuse("Unknown person",clear=True,slug=gone)
    refuse("Unknown person",clear=True,slug="nobody00")
    refuse("Another person",name="Anna",user=2)
    # Entries alone take the other places. Nothing starts these people meanwhile.
    count = sum(p["state"] in ["adding","resetting","active"] for p in people().values())
    extra = {f"extra{n:03}": dict(n=9000+n,name="Example",state="active",createdAt=1) for n in range(15-count)}
    change("registry",lambda db: db["people"].update(extra))
    refuse("Full",clear=True)

    print("back to the same person",flush=True)
    unspent = relink(namesake)
    request("admin",clear=True,slug=a)
    assert request("admin",user=2,refused=True)["error"] == "Another person"
    session = request("redeem",invite=request("admin",user=1)["invite"])["session"]
    reply = request("list",session=session)
    assert reply["admin"] == a and set(reply) == {"admin","people","key"}
    assert all(set(p) <= {"slug","n","name","state","createdAt","signedInAt","removedAt","eraseAt","stopped","standing"}
               for p in reply["people"])
    change("registry",lambda db: [db["people"].pop(slug) for slug in extra])

    print("to one of two people of one name",flush=True)
    # The link was not opened, and the session is of the one before.
    invite = request("admin",user=1)["invite"]
    change("links",lambda db: db.update(team=dict(slug=a,hash=digest(session),until=time.time()*1000+600000)))
    assert request("list",session=session)["admin"] == a
    server = pid(a)
    request("admin",clear=True,slug=anna)
    assert "team" not in json.loads(files[1].read_text())
    request("list",session=session,refused=True)
    request("redeem",invite=invite,refused=True)
    session = request("redeem",invite=request("admin",name="Anna",user=2)["invite"])["session"]
    reply = request("list",session=session)
    assert reply["admin"] == anna
    assert request("redeem",invite=unspent)["slug"] == namesake
    # Who had the place is an employee, and nobody has restarted their 1ma.
    assert people()[a]["state"] == "active" and pid(a) == server

    print("to somebody new, and back after half of a handover",flush=True)
    before = set(people())
    request("admin",clear=True)
    session = request("redeem",invite=request("admin",name="Anna",user=3)["invite"])["session"]
    third, = set(people()) - before
    assert request("list",session=session)["admin"] == third
    request("admin",clear=True,slug=namesake)
    request("admin",clear=True)
    assert request("admin",user=3)["slug"] == third


handover()
