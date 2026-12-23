"""Trial only: hands a file in and prints how it ended."""
import os, socket, sys, time
start = time.time(); line = socket.socket(socket.AF_UNIX); line.settimeout(90); line.connect("/run/1ma-read.sock")
file = os.open(sys.argv[1], os.O_RDONLY)
try: hello = line.recv(1); socket.send_fds(line, [sys.argv[2].encode()], [file])
except OSError as e: print("refused", e); raise SystemExit
got = b""
try:
    while piece := line.recv(1 << 16): got += piece
except OSError as e: print("ended", e)
print(sys.argv[1], "hello", hello, "bytes", len(got), f"{time.time() - start:.2f} s"); print(got[:int(sys.argv[3])].decode(errors="replace"))
