import http.client
import json
import os
from pathlib import Path
import socket
import subprocess
import sys

root = Path("/opt/company/service")
node = [root / "bin/node", root / "cloud/people/people.mjs"]
state = Path("/var/lib/1ma-people")

def run(*args, **kw):
    return subprocess.check_output(args, text=True, **kw).strip()

def request(verb, *, refused=False, **args):
    data = json.dumps(dict(verb=verb, **args)) + "\n"
    if verb == 'admin':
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

if sys.argv[1:] == ["probe"]:
    import urllib.request
    assert Path("/etc/1ma-managed-sign-in").is_file()
    assert socket.gethostbyname("github.com")
    assert urllib.request.urlopen("https://github.com",timeout=8).status == 200
    sys.exit()

print("admin", flush=True)
admin = request("admin",name="A")
session = request("redeem", invite=admin["invite"])["session"]
b = request("add",session=session,name="B")
print("two people",flush=True)
run("systemctl","reload","1ma-person@"+admin["slug"])
print("internet",flush=True)
