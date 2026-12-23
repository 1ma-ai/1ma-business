// Stands in for a person's 1ma and for access.mjs, so that the drill of the
// space itself needs no build. drill.sh puts it in the place of access.mjs.
import { randomBytes, createHash } from "node:crypto";
import { constants, mkdirSync, openSync, readSync, unlinkSync, writeFileSync } from "node:fs";
import { createServer } from "node:http";
import { homedir } from "node:os";

const file = homedir() + "/data/local-access-token";
const random = () => randomBytes(32).toString("hex");
const endpoint = "http://127.0.0.1:38886/";
const action = process.argv[2];
if (action) {
  const fd = openSync(file, constants.O_NOFOLLOW | constants.O_NONBLOCK);
  const bytes = Buffer.alloc(65);
  if (readSync(fd, bytes) !== 64) process.exit(1);
  const authorization = bytes.toString("utf8", 0, 64);
  if (!/^[a-f0-9]{64}$/.test(authorization)) process.exit(1);
  const res = await fetch(endpoint + action, {
    headers: { authorization },
    method: "POST",
    redirect: "error",
    signal: AbortSignal.timeout(2000),
  });
  let reply = "";
  for await (const chunk of res.body) {
    if (reply.length + chunk.length > 64) process.exit(1);
    reply += Buffer.from(chunk).toString("utf8");
  }
  if (!res.ok || (action === "mint" ? !/^[a-f0-9]{64}$/.test(reply) : reply !== "ok"))
    process.exit(1);
  process.stdout.write(reply);
} else {
  const local = random();
  mkdirSync(homedir() + "/data", { recursive: true });
  try {
    unlinkSync(file);
  } catch (error) {
    if (error.code !== "ENOENT") throw error;
  }
  writeFileSync(file, local, { flag: "wx", mode: 0o600 });
  const codes = new Set();
  const sessions = new Set();
  const server = createServer((req, res) => {
    const auth = req.headers.authorization;
    if (req.url === "/health") return res.end("ok");
    if (req.url === "/pair" && codes.delete(auth)) {
      const session = random();
      sessions.add(session);
      return res.end(session);
    }
    if (req.url === "/me" && sessions.has(auth)) return res.end("ok");
    if (auth === local) {
      if (req.url === "/mint") {
        const code = random();
        codes.add(code);
        return res.end(code);
      }
      if (req.url === "/revoke") {
        codes.clear();
        sessions.clear();
        return res.end("ok");
      }
      if (req.url === "/empty" && !sessions.size && !codes.size) return res.end("ok");
      if (req.url === "/list")
        return res.end(JSON.stringify([...sessions.keys()].map((_, i) => i)));
    }
    res.writeHead(401).end();
  });
  server.on("upgrade", (req, stream) => {
    if (!sessions.has(req.headers.authorization)) return stream.destroy();
    const accept = createHash("sha1")
      .update(req.headers["sec-websocket-key"] + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11")
      .digest("base64");
    stream.write(
      "HTTP/1.1 101 Switching Protocols\r\nConnection: Upgrade\r\nUpgrade: websocket\r\nSec-WebSocket-Accept: " +
        accept +
        "\r\n\r\n",
    );
    stream.on("error", () => stream.destroy());
  });
  server.listen(38886, "127.0.0.1");
}
