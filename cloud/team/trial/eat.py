import os, socket, time
line = socket.socket(fileno=0); line.sendall(b"+"); what = line.recv(100).decode()
if what == "memory":
    kept = []
    while True: kept.append(os.urandom(1 << 20) * 16)
time.sleep(1000)
