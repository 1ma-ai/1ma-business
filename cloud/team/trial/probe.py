"""Trial only: runs in the reader's place and says what it can reach."""
import json, os, pathlib, resource, socket, subprocess
line = socket.socket(fileno=0)
line.sendall(b"+")
data, fds, _, _ = socket.recv_fds(line, 4096, 1)
said = {"uid": os.getuid(), "groups": os.getgroups(), "root": sorted(os.listdir("/")), "etc": os.listdir("/etc")}
said["read"] = os.read(fds[0], 9).decode("latin1")
def can(name, work):
    try: said[name] = f"YES {work()}"
    except Exception as e: said[name] = f"{type(e).__name__} {getattr(e, 'errno', '')}"
can("inet", lambda: socket.socket(socket.AF_INET))
can("reopen", lambda: open(f"/proc/self/fd/{fds[0]}", "rb").read(1))
can("write to it", lambda: os.write(fds[0], b"x"))
can("company", lambda: os.listdir("/srv/company"))
can("home", lambda: os.listdir("/home"))
can("sock", lambda: socket.socket(socket.AF_UNIX).connect("/run/1ma-team/sock"))
can("memfd", lambda: os.write(os.memfd_create("x"), b"x"))
for place in ("/", "/tmp", "/var/tmp", "/run", "/dev", "/dev/shm", "/proc", "/opt", "/opt/company/reader", "/usr/lib"):
    can("write " + place, lambda: os.close(os.open(place + "/x", os.O_CREAT | os.O_WRONLY)))
said["processes"] = [p for p in os.listdir("/proc") if p.isdigit()]
said["mounts"] = [l.split()[4] for l in open("/proc/self/mountinfo") if " rw" in l.split(" - ")[0]]
said["bin"] = {n: subprocess.run([n, a], capture_output=True, text=True, stdin=subprocess.DEVNULL).returncode for n, a in (("/opt/company/reader/pandoc", "--version"), ("/usr/bin/pdftotext", "-v"), ("/usr/bin/catdoc", "-V"))}
line.sendall(json.dumps(said, ensure_ascii=False, indent=1).encode())
