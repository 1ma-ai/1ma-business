import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { parse } from "yaml";
import { GROUPS, problems } from "./ci-result.mjs";

const read = (name) => readFileSync(new URL(`../../${name}`, import.meta.url), "utf8");
const { jobs, on } = parse(read(".github/workflows/ci.yml"));

const off = { company: "false", bundle: "false", superagent: "false" };
const run = (results = {}, outputs = {}) => ({
  check: { result: "success", outputs: { ...off, ...outputs } },
  ...Object.fromEntries(
    [...Object.values(GROUPS).flat(), "company-cleanup"].map((id) => [id, { result: "skipped" }]),
  ),
  ...results,
});
const passed = (...groups) =>
  Object.fromEntries(
    groups.flatMap((name) => GROUPS[name]).map((id) => [id, { result: "success" }]),
  );

test("a release waits for the job that waits for every other one", () => {
  const [name, ...more] = JSON.parse(read("scripts/release-jobs.json"));
  assert.deepEqual(more, []);
  assert.equal(jobs.all.name, name);
  assert.equal(jobs.all.if, "always()");
  assert.deepEqual(
    jobs.all.needs.toSorted(),
    Object.keys(jobs)
      .filter((id) => id !== "all")
      .toSorted(),
  );
});

test("nothing but main itself starts CI on main", () => {
  assert.deepEqual(Object.keys(on), ["push", "pull_request", "workflow_dispatch"]);
});

test("a run is green when what had to run passed", () => {
  assert.deepEqual(problems(run()), []);
  assert.deepEqual(problems(run(passed("superagent"), { superagent: "true" })), []);
  // The bundle is switched off: its jobs do not run.
  assert.deepEqual(problems(run(passed("company"), { company: "true" })), []);
});

test("every job belongs to the group whose decision starts it", () => {
  const starts = Object.entries(GROUPS).flatMap(([name, ids]) => ids.map((id) => [id, name]));
  assert.deepEqual(
    [...starts.map(([id]) => id), "check", "company-cleanup", "all"].toSorted(),
    Object.keys(jobs).toSorted(),
  );
  for (const [id, name] of starts) {
    const before = [jobs[id].needs].flat();
    // Without a condition of its own a job starts when the job before it passed.
    if (jobs[id].if === undefined)
      assert.ok(
        before.every((job) => GROUPS[name].includes(job)),
        id,
      );
    else assert.equal(jobs[id].if, `needs.check.outputs.${name} == 'true'`, id);
  }
  assert.deepEqual(Object.keys(jobs.check.outputs).toSorted(), Object.keys(GROUPS).toSorted());
});

test("no job of the bundle may be skipped while the bundle is switched on", () => {
  const wanted = { company: "true", bundle: "true" };
  const green = passed("company", "bundle");
  assert.deepEqual(problems(run(green, wanted)), []);
  for (const id of GROUPS.bundle)
    assert.deepEqual(problems(run({ ...green, [id]: { result: "skipped" } }, wanted)), [
      `${id} had to run and was skipped`,
    ]);
  assert.equal(problems(run(passed("company"), wanted)).length, GROUPS.bundle.length);
});

test("a cleanup that failed or was cancelled makes the run red, one not started does not", () => {
  const outputs = { company: "true", bundle: "true" };
  const cleanup = (result) =>
    problems(run({ ...passed("company", "bundle"), "company-cleanup": { result } }, outputs));
  assert.deepEqual(cleanup("failure"), ["company-cleanup is failure"]);
  assert.deepEqual(cleanup("cancelled"), ["company-cleanup is cancelled"]);
  assert.deepEqual(cleanup("success"), []);
  // A pull request from a fork cannot delete.
  assert.deepEqual(cleanup("skipped"), []);
});

test("a failed, cancelled or wrongly skipped job makes the run red", () => {
  assert.deepEqual(problems(run({ people: { result: "failure" } }, { company: "true" })), [
    "people is failure",
    "company-files had to run and was skipped",
  ]);
  assert.deepEqual(problems(run({ "superagent-e2e": { result: "cancelled" } })), [
    "superagent-e2e is cancelled",
  ]);
  assert.deepEqual(problems(run({}, { superagent: "true" })), [
    "superagent-e2e had to run and was skipped",
  ]);
  assert.deepEqual(problems(run({}, { superagent: "" })), [
    "check did not say whether superagent has to run",
  ]);
  const { people: _people, ...without } = run(passed("company"), { company: "true" });
  assert.deepEqual(problems(without), ["people had to run and was missing"]);
  assert.deepEqual(problems({ check: { result: "failure", outputs: {} } }), ["check is failure"]);
  assert.deepEqual(problems({}), ["check is missing"]);
});
