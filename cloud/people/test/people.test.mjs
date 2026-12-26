import { test } from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { createHash, randomBytes } from "node:crypto";
import fs, {
  chmodSync,
  existsSync,
  mkdirSync,
  mkdtempSync,
  readFileSync,
  symlinkSync,
  writeFileSync,
} from "node:fs";
import { syncBuiltinESMExports } from "node:module";
import { tmpdir } from "node:os";
import { join } from "node:path";
import {
  allocate,
  allowed,
  appoint,
  caddyfile,
  clear,
  completes,
  dropTokens,
  ensureAccount,
  everybody,
  limits,
  margin,
  named,
  patience,
  removal,
  sound,
  standing,
  turn,
  unit,
  valid,
  within,
} from "../people.mjs";

test("private start, public door and tombstones have separate conditions", () => {
  for (const state of ["adding", "resetting", "active", "removed", "erasing", "erased"]) {
    assert.equal(allowed({ state }, "run"), ["adding", "resetting", "active"].includes(state));
    assert.equal(allowed({ state }, "door"), state === "active");
  }
});

test("a removal completes only itself, not a later one of the same person", () => {
  const removal = { state: "removed", removedAt: 1 };
  assert.ok(completes(removal, { ...removal }));
  assert.ok(!completes(removal, { state: "active" }));
  assert.ok(!completes(removal, { state: "removed", removedAt: 2 }));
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

const states = ["adding", "resetting", "active", "removed", "erasing", "erased"];
const made = (state, n = 1) => ({
  n,
  ...(!["erasing", "erased"].includes(state) && { name: "Example" }),
  state,
  createdAt: 1,
  ...(["removed", "erasing", "erased"].includes(state) && { removedAt: 1, eraseAt: 2 }),
});

test("exactly the people who may run or were removed have an address, and a broken entry only loses its own", () => {
  const people = {
    adding00: made("adding", 1),
    active00: made("active", 2),
    renewed0: made("resetting", 3),
    removed0: made("removed", 4),
    erasing0: made("erasing", 5),
    nothing0: null,
    stateles: {},
    "x.example {\n}\nhttps://y": made("active", 6),
  };
  const file = caddyfile("team.example", people);
  const sites = file.match(/^https:.*$/gm);
  assert.deepEqual(sites, [
    "https://team.example {",
    "https://adding00.team.example {",
    "https://active00.team.example {",
    "https://renewed0.team.example {",
    "https://removed0.team.example {",
  ]);
  const block = (name) => file.split(`https://${name} {\n`)[1].split("\n}")[0];
  // The entrance's own process never stands behind the address of somebody who may run.
  const entry = " reverse_proxy unix//run/1ma-entry.sock";
  assert.equal(
    block("removed0.team.example"),
    " @page not path /_pages/*\n rewrite @page /ended\n" + entry,
  );
  assert.equal(
    block("team.example"),
    " @other not path /join /team /_pages/*\n respond @other 404\n" + entry,
  );
  for (const slug of ["adding00", "active00", "renewed0"])
    assert.ok(!block(slug + ".team.example").includes("1ma-entry"));
});

test("only an entry the helper wrote itself is acted on", () => {
  for (const state of states) assert.ok(sound("active00", made(state)), state);
  for (const slug of [
    "*",
    "active0?",
    "active0/",
    "../../..",
    "Active00",
    "active000",
    "0active0",
    "",
  ])
    assert.ok(!sound(slug, made("active")), slug);
  for (const part of [
    { n: 0 },
    { n: 45534 },
    { n: "1" },
    { n: undefined },
    { name: undefined },
    { state: "other" },
    { state: undefined },
    { createdAt: undefined },
    { state: "toString" },
    { state: ["active"] },
  ])
    assert.ok(!sound("active00", { ...made("active"), ...part }), JSON.stringify(part));
  for (const person of [null, undefined, "active", []]) assert.ok(!sound("active00", person));
});

test("each state has the fields the helper writes there and no others", () => {
  const dates = { removedAt: 1, eraseAt: 2 };
  const parts = {
    "no name": { name: undefined },
    "a name": { name: "Example" },
    "an empty name": { name: "" },
    "a name with a space around it": { name: " Example" },
    "a name that is too long": { name: "x".repeat(101) },
    dates,
    "no dates": { removedAt: undefined, eraseAt: undefined },
    "one date": { removedAt: 1, eraseAt: undefined },
    "a date that is none": { ...dates, eraseAt: null },
    stopped: { stopped: true },
    "stopped in another form": { stopped: false },
    "signed in": { signedInAt: 1 },
    "signed in in another form": { signedInAt: null },
  };
  const fits = Object.fromEntries(
    states.map((state) => [
      state,
      Object.keys(parts).filter((what) => sound("active00", { ...made(state), ...parts[what] })),
    ]),
  );
  const erased = ["no name", "dates", "stopped", "signed in"];
  assert.deepEqual(fits, {
    adding: ["a name", "no dates"],
    resetting: ["a name", "dates", "no dates", "signed in"],
    active: ["a name", "no dates", "signed in"],
    removed: ["a name", "dates", "stopped", "signed in"],
    erasing: erased,
    erased,
  });
});

test("a number that two entries hold belongs to neither", () => {
  const people = {
    active00: made("active", 1),
    active01: made("active", 2),
    removed0: made("removed", 2),
    active02: made("active", 3),
    broken: { n: 3 },
  };
  assert.deepEqual(
    everybody(people).map(([slug]) => slug),
    ["active00"],
  );
});

test("the names say who is here, and mark each time a person becomes active", () => {
  let file = {};
  const now = (...people) => {
    file = JSON.parse(named(Object.fromEntries(people.map((p, i) => ["person0" + i, p])), file));
    return file;
  };
  const other = made("active", 2);
  assert.deepEqual(now(made("adding", 1)), { 1: { name: "Example", state: "adding" } });
  const { since } = now(made("active", 1), other)[1];
  assert.match(since, /^[0-9a-f]{64}$/);
  const first = file;
  assert.deepEqual(now(made("active", 1), other), first, "nothing changed");
  assert.notEqual(first[1].since, first[2].since);
  // A new link, a removal, the way back.
  assert.deepEqual(now(made("resetting", 1), other)[1], { name: "Example", state: "resetting" });
  assert.notEqual(now(made("active", 1), other)[1].since, since);
  assert.deepEqual(now(made("removed", 1), other)[1], { name: "Example", state: "removed" });
  const back = now(made("active", 1), other)[1].since;
  assert.ok(back && back !== since);
  assert.deepEqual(file[2], first[2], "somebody else's removal changes nothing for the others");
  for (const state of ["erasing", "erased"])
    assert.deepEqual(Object.keys(now(made(state, 1), other)), ["2"]);
});

test("the names have nobody whose number another entry holds, also a broken one", () => {
  for (const others of [[made("removed", 1)], [{ n: 1 }], [made("active", 1)]])
    for (const people of [
      [made("active", 1), ...others],
      [...others, made("active", 1)],
    ])
      assert.equal(named(Object.fromEntries(people.map((p, i) => ["person0" + i, p])), {}), "{}");
});

test("the list says that somebody is removed when their access has ended", () => {
  const auth = { invites: { invited0: {} } };
  for (const [slug, signedInAt, before] of [
    ["person00", 1, "joined"],
    ["person00", undefined, "invited"],
    ["invited0", 1, "invited"],
  ]) {
    const removed = { ...made("removed"), signedInAt };
    assert.equal(standing(auth, slug, { ...made("active"), signedInAt }), before);
    assert.equal(standing(auth, slug, removed), before);
    assert.equal(standing(auth, slug, { ...removed, stopped: true }), "removed");
  }
});

test("a broken entry stops nobody from being added and takes no place", () => {
  const db = { people: { "*": made("active", 99), nothing0: null }, next: 1 };
  for (let n = 0; n < 15; n++) allocate(db, "Example");
  assert.throws(() => allocate(db, "Example"), /Full/);
  assert.deepEqual(db.people["*"], made("active", 99));
});

const company = () => {
  const people = {
    boss0000: made("active"),
    anna0000: made("active", 2),
    gone0000: made("removed", 3),
  };
  const auth = { invites: { boss0000: 1, anna0000: 1 }, team: { slug: "boss0000" } };
  return { db: { next: 4, people, admin: "boss0000", account: 1 }, auth };
};
const crowd = (db) => {
  while (db.next < 17) allocate(db, "Example");
};

test("a handover takes the place away and names who can have it, in one change", () => {
  const { db, auth } = company();
  clear(db, auth, "anna0000");
  assert.equal(db.admin, null);
  assert.ok(!("account" in db));
  assert.deepEqual(db.handover, { from: { slug: "boss0000", account: 1 }, to: "anna0000" });
  assert.deepEqual(auth, { invites: { anna0000: 1 } });
  assert.deepEqual(db.people, company().db.people);
  assert.equal(appoint(db, "Anna", 2), "anna0000");
  assert.deepEqual(db, { ...company().db, admin: "anna0000", account: 2 });
});

test("a handover to nobody who can have the place changes nothing", () => {
  for (const [to, error, fill] of [
    ["gone0000", /Unknown person/],
    ["nobody00", /Unknown person/],
    [undefined, /Full/, crowd],
    [undefined, /Full/, (db) => (db.next = 16384)],
  ]) {
    const { db, auth } = company();
    fill?.(db);
    const before = structuredClone({ db, auth });
    assert.throws(() => clear(db, auth, to), error);
    assert.deepEqual({ db, auth }, before);
  }
});

test("the 1ma of whoever had the place goes with their own account and no other", () => {
  for (const [to, user, slug] of [
    [undefined, 1, "boss0000"],
    ["boss0000", 1, "boss0000"],
    ["boss0000", 2],
    ["anna0000", 1],
    ["anna0000", 2, "anna0000"],
  ]) {
    const { db, auth } = company();
    if (to) crowd(db);
    clear(db, auth, to);
    // Half-way, a repeated handover still knows who had the place at first.
    clear(db, auth, to);
    if (slug) assert.equal(appoint(db, "Example", user), slug);
    else assert.throws(() => appoint(db, "Example", user), /Another person/);
  }
  const { db, auth } = company();
  clear(db, auth);
  assert.ok(!(appoint(db, "Example", 2) in company().db.people));
});

test("with an administrator present the place is only for their account", () => {
  const { db } = company();
  for (const user of [2, undefined, "1"]) assert.throws(() => appoint(db, "Example", user));
  assert.deepEqual(db, company().db);
  assert.equal(appoint(db, "Example", 1), "boss0000");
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

function outcome(data, files) {
  let refused = false;
  try {
    dropTokens(data, []);
  } catch (error) {
    refused = error.status === 1;
  }
  return { refused, left: left(files) };
}

test("a link in place of a folder on the way to a token refuses the new link", () => {
  const wrong = [];
  for (const path of ["data/plugins/tasks/secrets", `data/plugins/${copy}/secrets`]) {
    const folders = path.split("/");
    for (let depth = 1; depth <= folders.length; depth++) {
      const place = folders.slice(0, depth).join("/");
      for (const exists of [true, false]) {
        const home = newHome();
        const target = join(home, "elsewhere");
        const secrets = join(target, ...folders.slice(depth));
        const files = exists
          ? [
              put(secrets, ".http-token"),
              put(secrets, "other"),
              put(target, "local-access-token"),
              put(target, "files/.http-token"),
            ]
          : [];
        linkTo(target, home, place);
        const { refused, left } = outcome(join(home, "data"), files);
        if (!refused || left.length < files.length)
          wrong.push({ place, exists, refused, deleted: files.length - left.length });
      }
    }
  }
  assert.deepEqual(wrong, []);
});

test("a link that leads bb elsewhere than the cleanup refuses the new link", () => {
  const home = newHome();
  const token = put(home, "elsewhere/.http-token");
  linkTo("/proc/self/cwd/elsewhere", home, "data/plugins/tasks/secrets");
  assert.deepEqual(outcome(join(home, "data"), [token]), { refused: true, left: [token] });
});

test("a link among the copies to a plugin's own files refuses the new link", () => {
  const data = join(newHome(), "data");
  const file = put(data, "plugins/tasks/files/secrets/.http-token");
  linkTo(join(data, "plugins/tasks/files"), data, "plugins/snapshots/tasks/extra");
  assert.deepEqual(outcome(data, [file]), { refused: true, left: [file] });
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
  linkTo("elsewhere", data, "plugins/npm");
  linkTo("elsewhere", data, "plugins/tasks/files/link");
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

test("an operation that waited for its turn ends before its unit does", () => {
  const file = readFileSync(join(import.meta.dirname, "../1ma-people@.service"), "utf8");
  const minutes = Number(/^RuntimeMaxSec=(\d+)min$/m.exec(file)[1]);
  const own = Object.values(limits).reduce((sum, limit) => sum + limit, 0);
  assert.ok(
    margin >= 10 && turn + own + margin <= minutes * 60,
    "an operation can outlive its unit",
  );
  assert.equal(unit, minutes * 60);
  // One server ahead that takes all its time refuses nobody.
  assert.ok(turn >= limits.start, "the turn is shorter than one start");
});

test("a removal that waited for another process ends before its unit does", () => {
  const file = readFileSync(join(import.meta.dirname, "../1ma-people-removals.service"), "utf8");
  const run = Number(/^TimeoutStartSec=(\d+)min$/m.exec(file)[1]) * 60;
  assert.ok(patience > removal, "it gives up while the other one still works");
  assert.ok(patience + removal + limits.publish + margin <= unit);
  assert.ok(5 * removal <= run, "a few slow removals end the run of every minute");
});

test("an account lookup that runs into the limit of its step is no answer", async () => {
  const bin = mkdtempSync(join(tmpdir(), "people-"));
  const log = join(bin, "log");
  const program = (name, lines) =>
    writeFileSync(join(bin, name), `#!/bin/sh\n${lines}\n`, { mode: 0o755 });
  for (const name of ["groupadd", "useradd"]) program(name, `echo ${name} >> ${log}`);
  const path = process.env.PATH;
  process.env.PATH = bin + ":" + path;
  try {
    for (const [held, getent, id] of [
      ["getent", "exec sleep 5", "exit 1"],
      ["id", "echo example:x:20001:", "exec sleep 5"],
    ]) {
      program("getent", getent);
      program("id", id);
      const began = Date.now();
      await assert.rejects(
        within(1, () => ensureAccount("example", { n: 1 })),
        { code: "ETIMEDOUT", syscall: "spawnSync " + held },
      );
      assert.ok(Date.now() - began < 3000, held + " holds the step");
      assert.ok(!existsSync(log), held + " passes for a missing account");
    }
  } finally {
    process.env.PATH = path;
  }
});

test("a person without plugins gets a link; a folder that hides a token refuses it", async () => {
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
  const slow = () => dropTokens(data, ["sh", "-c", "exec sleep 3"]);
  await assert.rejects(within(0.2, slow), { signal: "SIGKILL" });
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
