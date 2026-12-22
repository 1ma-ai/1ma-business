import { test } from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { createHash, randomBytes } from "node:crypto";
import {
  chmodSync,
  existsSync,
  mkdirSync,
  mkdtempSync,
  readFileSync,
  symlinkSync,
  writeFileSync,
} from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { allocate, allowed, dropTokens, valid } from "../people.mjs";

test("private start, public door and tombstones have separate conditions", () => {
  for (const state of ["adding", "resetting", "active", "removed", "erasing", "erased"]) {
    assert.equal(allowed({ state }, "run"), ["adding", "resetting", "active"].includes(state));
    assert.equal(allowed({ state }, "door"), state === "active");
  }
});

test("only the unexpired token works, including the exact expiry boundary", () => {
  const value = randomBytes(32).toString("hex");
  const record = { hash: createHash("sha256").update(value).digest("hex"), until: 10 };
  assert.ok(valid(record, value, 9));
  assert.ok(!valid(record, value, 10));
  assert.ok(!valid(record, value + "x", 9));
  assert.ok(!valid(undefined, value, 9));
});

test("equal names get distinct addresses and uids, with a hard limit on active people", () => {
  const db = { people: {}, next: 1 };
  const old = allocate(db, "Example");
  db.people[old].state = "erased";
  for (let n = 2; n <= 16; n++) {
    const slug = allocate(db, "Example");
    assert.match(slug, /^[a-z][a-z0-9]{7}$/);
    assert.equal(db.people[slug].n, n);
    assert.equal(Object.keys(db.people).length, n);
  }
  assert.throws(() => allocate(db, "Example"), /Full/);
});

test("a new link takes every plugin token, also in the copies, and nothing else", () => {
  const home = mkdtempSync(join(tmpdir(), "people-"));
  const data = join(home, "data");
  const put = (path) => {
    mkdirSync(join(path, ".."), { recursive: true });
    writeFileSync(path, "token");
    return path;
  };
  const tokens = ["tasks/secrets", ".snapshots/tasks/1/secrets"].map((folder) =>
    put(join(data, "plugins", folder, ".http-token")),
  );
  const others = [
    put(join(data, "plugins/tasks/secrets/other")),
    put(join(data, "plugins/notes/secrets/.http-token/chats")),
    put(join(home, "mine/.http-token")),
    put(join(home, "real-token")),
  ];
  symlinkSync(join(home, "mine"), join(data, "plugins/linked"));
  mkdirSync(join(data, "plugins/third/secrets"), { recursive: true });
  const link = join(data, "plugins/third/secrets/.http-token");
  symlinkSync(join(home, "real-token"), link);
  tokens.push(link, put(join(data, "local-access-token")));
  dropTokens(data, []);
  for (const path of tokens) assert.ok(!existsSync(path), path);
  for (const path of others) assert.equal(readFileSync(path, "utf8"), "token");
});

test("a person without plugins gets a link; a folder that cannot be searched refuses it", () => {
  const data = mkdtempSync(join(tmpdir(), "people-"));
  dropTokens(data, []);
  const closed = join(data, "plugins/tasks");
  mkdirSync(join(closed, "secrets"), { recursive: true });
  writeFileSync(join(closed, "secrets/.http-token"), "token");
  for (const folder of [closed, join(data, "plugins")]) {
    chmodSync(folder, 0o100);
    try {
      assert.throws(() => dropTokens(data, []));
    } finally {
      chmodSync(folder, 0o700);
    }
  }
  assert.throws(() => dropTokens(data, ["sh", "-c", "exec sleep 3"], 200), { signal: "SIGKILL" });
});

test("only a list without sign-ins passes for a finished new link", () => {
  const home = mkdtempSync(join(tmpdir(), "people-"));
  mkdirSync(join(home, "data"));
  writeFileSync(join(home, "data/local-access-token"), "a".repeat(43));
  const access = (action, reply) =>
    spawnSync(
      process.execPath,
      [
        "--import",
        "data:text/javascript," +
          encodeURIComponent(
            `globalThis.fetch = async () => new Response(${JSON.stringify(reply)})`,
          ),
        join(import.meta.dirname, "../access.mjs"),
        action,
      ],
      { env: { HOME: home } },
    ).status;
  for (const action of ["revoke", "empty"]) {
    assert.equal(access(action, '{"credentials":[]}'), 0);
    for (const reply of ['{"credentials":""}', '{"credentials":[{"id":"a"}]}', "{}", "[]"])
      assert.equal(access(action, reply), 1, action + " " + reply);
  }
});
