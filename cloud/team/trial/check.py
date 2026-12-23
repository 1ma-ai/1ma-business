"""Trial only: every file of the made-up company through the real reader, compared with what it must hold."""
import json, os, socket, sys, time
from pathlib import Path
root = Path(sys.argv[1]); slice_ = Path("/sys/fs/cgroup/system.slice/system-1ma\\x2dread.slice/memory.peak")
kinds = {**dict.fromkeys(("docx", "docm"), "docx"), **dict.fromkeys(("pptx", "pptm"), "pptx"), "doc": "doc", "pdf": "pdf", **dict.fromkeys(("xlsx", "xlsm", "xls"), "excel")}
wrong, count, top = 0, 0, 0
def read(path, kind):
    line = socket.socket(socket.AF_UNIX); line.settimeout(90); line.connect("/run/1ma-read.sock")
    with open(path, "rb") as file: socket.send_fds(line, [kind.encode()], [file.fileno()])
    got = b""
    while piece := line.recv(1 << 16):
        got += piece
        if len(got) > 20_000_000: return "over 20 MB"
    assert got[:1] == b"+", "not started"
    if len(got) == 1: return None
    head, _, body = got[1:].partition(b"\n"); head = json.loads(head)
    assert head["size"] == len(body)
    return head, body.decode()
for name, want in sorted(json.loads((root / "expected.json").read_text()).items(), key=lambda one: one[1]["readable"], reverse=True):
    kind = kinds.get(name.rsplit(".")[-1])
    if not kind: continue
    count += 1; start = time.time(); got = read(root / name, kind); took = time.time() - start
    for _ in range(100):
        if not any(slice_.parent.glob("*.service")): break
        time.sleep(0.02)
    peak = int(slice_.read_text()) >> 20 if slice_.exists() else 0
    if peak > top or took > 1: print(f"{took:.2f} s, highest so far {peak} MB  {name}")
    top = max(top, peak)
    if not want["readable"]:
        whole = got is None or got == "over 20 MB" or (got[0].get("pages") and len(got[0]["pages"]) == got[0]["of"])
        if not whole: wrong += 1; print("WRONG, readable:", name, got[0])
        else: print(f"not readable as expected, {took:.2f} s, {got if isinstance(got, str) else got and got[0]}: {name}")
        continue
    if got is None: wrong += 1; print("WRONG, no answer:", name); continue
    head, body = got; place, found = None, set()
    for line in body.split("\n"):
        if line.startswith(("== ", "#")): place = line
        found.add((place, line.strip())); found.add((None, line.strip()))
    for one in want["finds"]:
        if tuple(one) not in found: wrong += 1; print("WRONG, missing:", name, one, body[:600])
    if len(head.get("pages", [])) != want["pages"] or bool(head.get("cells")) != ("no saved value in some cells" in want["head"]): wrong += 1; print("WRONG head:", name, head)
print(count, "files,", wrong, "wrong"); sys.exit(bool(wrong))
