import assert from "node:assert/strict";
import { execFileSync, spawnSync } from "node:child_process";
import { existsSync, readFileSync } from "node:fs";
import { DatabaseSync } from "node:sqlite";
import { setInterval as interval } from "node:timers/promises";
import { saveAiKey } from "../../provision/vm.mjs";

const secret = "fixture-vendor-never-disclose";
const base = "/var/lib/1ma-proxy/";
async function wait(check) {
  const deadline = Date.now() + 10000;
  for await (const _ of interval(100)) {
    if (check()) return;
    if (Date.now() > deadline) break;
  }
  assert.fail("State change timed out");
}
function outside(port) {
  const { status, stdout } = spawnSync(
    "ip",
    `netns exec outside curl --noproxy * -s -o /dev/null --connect-timeout 1 --max-time 5 -w %{http_code}
      http://192.0.2.1:${port}`.split(/\s+/),
    { encoding: "utf8" },
  );
  if ([7, 28].includes(status)) return 0;
  assert.equal(status, 0);
  return Number(stdout);
}
const inside = (...args) =>
  execFileSync("ip", ["netns", "exec", "company", ...args], { encoding: "utf8" });
function privateOnly() {
  inside("curl", "--noproxy", "*", "-fsS", "http://127.0.0.1:38886/health");
  assert.ok(inside("ss", "-ltnH").includes("127.0.0.1:18443"));
  // The stand-in answers on this one to the outside, so the way there is open.
  assert.equal(outside(18445), 200);
  for (const port of [18443, 38886, 38896, 18444]) assert.equal(outside(port), 0);
}
await wait(() => existsSync("/run/1ma-proxy/admin.sock"));
privateOnly();
assert.deepEqual(await saveAiKey(secret, "/run/1ma-proxy/admin.sock"), { ok: true });
privateOnly();
assert.equal(readFileSync(base + "calls", "utf8"), "call\n");
const db = new DatabaseSync(base + "usage.db", { readOnly: true });
const rows = db.prepare("select * from usage").all();
assert.equal(rows.length, 1);
assert.equal(rows[0].cost, 30);
assert.equal(rows[0].purpose, "setup");
db.close();
console.log("Private ports verified before and after the key check");
