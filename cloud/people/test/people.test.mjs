import { test } from "node:test";
import assert from "node:assert/strict";
import { createHash, randomBytes } from "node:crypto";
import { allocate, allowed, valid } from "../people.mjs";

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
