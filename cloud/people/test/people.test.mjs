import { test } from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { createHash, randomBytes } from "node:crypto";
import fs, {
  chmodSync,
  existsSync,
  mkdirSync,
  mkdtempSync,
  symlinkSync,
  writeFileSync,
} from "node:fs";
import { syncBuiltinESMExports } from "node:module";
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

const newHome = () => mkdtempSync(join(tmpdir(), "people-"));
function put(...path) {
  const file = join(...path);
  mkdirSync(join(file, ".."), { recursive: true });
  writeFileSync(file, "token");
  return file;
}
function linkTo(target, ...path) {
  const file = join(...path);
  mkdirSync(join(file, ".."), { recursive: true });
  symlinkSync(target, file);
  return file;
}
const left = (files) => files.filter((file) => existsSync(file));
const copy = "snapshots/tasks/1-a-b";

test("a new link takes every token bb reads, also in the copies", () => {
  const home = newHome();
  const plugins = join(home, "data/plugins");
  const target = put(home, "real-token");
  const tokens = [
    put(home, "data/local-access-token"),
    put(plugins, "tasks/secrets/.http-token"),
    put(plugins, copy, "secrets/.http-token"),
    linkTo(target, plugins, "third/secrets/.http-token"),
  ];
  put(plugins, "a-file");
  dropTokens(join(home, "data"), []);
  assert.deepEqual(left(tokens), []);
  assert.deepEqual(left([target]), [target]);
});

test("a new link takes the tokens behind linked folders and leaves the rest of them", () => {
  for (const whole of [false, true]) {
    const home = newHome();
    const plugins = join(home, whole ? "moved" : "data/plugins");
    mkdirSync(plugins, { recursive: true });
    if (whole) linkTo(plugins, home, "data/plugins");
    const tokens = [put(plugins, "tasks/secrets/.http-token")];
    const others = [];
    for (const [name, path, secrets] of [
      ["secrets", "one/secrets", ""],
      ["plugin", "two", "secrets"],
      ["copied-secrets", "snapshots/one/1-a-b/secrets", ""],
      ["copy", "snapshots/one/2-a-b", "secrets"],
      ["copies", "snapshots/two", "3-a-b/secrets"],
    ]) {
      const target = join(home, "elsewhere", name);
      linkTo(target, plugins, path);
      tokens.push(put(target, secrets, ".http-token"));
      others.push(put(target, secrets, "other"), put(target, "files/.http-token"));
    }
    linkTo(join(home, "nowhere"), plugins, "gone/secrets");
    dropTokens(join(home, "data"), []);
    assert.deepEqual(left(tokens), [], "plugins is a link: " + whole);
    assert.deepEqual(left(others), others);
  }
});

test("a new link leaves a plugin's own files, whatever their name", () => {
  const data = join(newHome(), "data");
  const others = [
    "tasks/files/.http-token",
    "tasks/files/secrets/.http-token",
    "tasks/.http-token",
    "tasks/secrets/other",
    "tasks/secrets/deeper/.http-token",
    "notes/secrets/.http-token/chats",
    copy + "/files/.http-token",
    copy + "/.http-token",
    "snapshots/tasks/.http-token",
    "cache/secrets/.http-token",
    "Not-An-Id/secrets/.http-token",
  ].map((path) => put(data, "plugins", path));
  dropTokens(data, []);
  assert.deepEqual(left(others), others);
});

test("the root helper itself never looks into a home", () => {
  const home = newHome();
  put(home, "data/plugins/tasks/secrets/.http-token");
  const real = { ...fs };
  const seen = [];
  for (const name of Object.keys(fs).filter((name) => name.endsWith("Sync")))
    fs[name] = (...args) => {
      if (args.some((arg) => String(arg).startsWith(home))) seen.push(name);
      return real[name](...args);
    };
  syncBuiltinESMExports();
  try {
    existsSync(home);
    assert.deepEqual(seen.splice(0), ["existsSync"]);
    dropTokens(join(home, "data"), []);
  } finally {
    Object.assign(fs, Object.fromEntries(Object.entries(real).filter(([n]) => n.endsWith("Sync"))));
    syncBuiltinESMExports();
  }
  assert.deepEqual(seen, []);
});

test("a person without plugins gets a link; a folder that hides a token refuses it", () => {
  const data = join(newHome(), "data");
  dropTokens(data, []);
  const plugins = join(data, "plugins");
  mkdirSync(plugins, { recursive: true });
  dropTokens(data, []);
  const tokens = [
    put(plugins, "tasks/secrets/.http-token"),
    put(plugins, copy, "secrets/.http-token"),
  ];
  for (const [folder, mode] of [
    ["", 0o100],
    ["tasks", 0],
    ["tasks/secrets", 0],
    ["tasks/secrets", 0o500],
    ["snapshots", 0o100],
    ["snapshots/tasks", 0o100],
    [copy, 0],
    [copy + "/secrets", 0],
  ]) {
    chmodSync(join(plugins, folder), mode);
    try {
      assert.throws(() => dropTokens(data, []), folder);
    } finally {
      chmodSync(join(plugins, folder), 0o700);
    }
    for (const token of tokens) put(token);
  }
  dropTokens(data, []);
  assert.deepEqual(left(tokens), []);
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
