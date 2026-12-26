// The helper runs this as the person, inside their unit. The local token of
// their 1ma stays in this process, and everything it reads is the person's to forge.
import { constants, openSync, readSync, statSync } from "node:fs";
import { homedir } from "node:os";

const action = process.argv[2];
const fd = openSync(
  homedir() + "/data/local-access-token",
  constants.O_NOFOLLOW | constants.O_NONBLOCK,
);
const bytes = Buffer.alloc(45);
const secret = bytes.toString("utf8", 0, readSync(fd, bytes));
if (!/^[\w-]{43}\n?$/.test(secret)) process.exit(1);

async function call(method, path) {
  const res = await fetch("http://127.0.0.1:38886/api/v1/access/" + path, {
    headers: { authorization: "Bearer bbl_" + secret.trim() },
    method,
    redirect: "error",
    signal: AbortSignal.timeout(4000),
  });
  let size = 0;
  const chunks = [];
  for await (const chunk of res.body) {
    size += chunk.length;
    if (size > 16 * 1024 * 1024) process.exit(1);
    chunks.push(chunk);
  }
  if (!res.ok) throw new Error();
  return JSON.parse(Buffer.concat(chunks).toString("utf8"));
}
async function list() {
  const { credentials } = await call("GET", "credentials");
  if (!Array.isArray(credentials)) throw new Error();
  return credentials;
}

try {
  if (action === "switches") {
    const { switches } = await import("../provision/release-check.mjs");
    const result = await switches((url, init) => {
      const headers = new Headers(init.headers);
      headers.set("authorization", "Bearer bbl_" + secret.trim());
      return fetch(url, { ...init, headers, redirect: "error" });
    });
    console.log(JSON.stringify(result));
  } else if (action === "health") {
    // person.mjs writes this file when its start is complete.
    statSync("/tmp/1ma-ready");
    if ((await call("GET", "session")).via !== "local") throw new Error();
  } else if (action === "mint") {
    const { code } = await call("POST", "pairings");
    if (!/^[0-9A-HJKMNP-TV-Z]{5}-[0-9A-HJKMNP-TV-Z]{5}$/.test(code)) throw new Error();
    process.stdout.write(code);
  } else if (action === "revoke") {
    // Ending a device also ends its browsers, so some are gone when their turn comes.
    for (const { id } of await list())
      await call("DELETE", "credentials/" + encodeURIComponent(id)).catch(() => {});
    if ((await list()).length !== 0) throw new Error();
  } else if (action === "empty") {
    if ((await list()).length !== 0) throw new Error();
  } else throw new Error();
} catch {
  process.exit(1);
}
