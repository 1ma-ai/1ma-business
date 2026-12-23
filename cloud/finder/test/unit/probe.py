"""Tries what the finder must not be able to do, and says what happened: probe.py <port that listens on this host>."""

import json
import os
import socket
import sys


def attempt(what, *given):
    try:
        what(*given)
    except OSError as error:
        return type(error).__name__
    return "done"


def connect(family, address):
    with socket.socket(family) as s:
        s.settimeout(5)
        s.connect(address)


def write(path):
    with open(path, "wb") as f:
        f.write(b"x")


if __name__ == "__main__":
    port = int(sys.argv[1])
    out = {
        "connect 4": attempt(connect, socket.AF_INET, ("127.0.0.1", port)),
        "connect 6": attempt(connect, socket.AF_INET6, ("::1", port)),
        **{d: attempt(write, f"{d}/1ma-probe") for d in ("/tmp", "/var/tmp", "/dev/shm", "/run/1ma-finder", "/opt/1ma-finder")},
        "names": sorted(os.environ),
    }
    print(json.dumps(out), flush=True)
