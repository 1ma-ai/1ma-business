import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { parse } from "yaml";
import { problems } from "./ci-result.mjs";

const read = (name) => readFileSync(new URL(`../../${name}`, import.meta.url), "utf8");
const { jobs, on } = parse(read(".github/workflows/ci.yml"));

const run = (results = {}, outputs = {}) => ({
  check: { result: "success", outputs: { company: "false", superagent: "false", ...outputs } },
  "company-files": { result: "skipped" },
  people: { result: "skipped" },
  "superagent-e2e": { result: "skipped" },
  ...results,
});

test("a release waits for the job that waits for every other one", () => {
  const [name, ...more] = JSON.parse(read("scripts/release-jobs.json"));
  assert.deepEqual(more, []);
  assert.equal(jobs.all.name, name);
  assert.equal(jobs.all.if, "always()");
  assert.deepEqual(
    jobs.all.needs.toSorted(),
    Object.keys(jobs)
      .filter((id) => id !== "all" && id !== "company-cleanup")
      .toSorted(),
  );
});

test("nothing but main itself starts CI on main", () => {
  assert.deepEqual(Object.keys(on), ["push", "pull_request", "workflow_dispatch"]);
});

test("a run is green when what had to run passed", () => {
  assert.deepEqual(problems(run()), []);
  const passed = { "superagent-e2e": { result: "success" } };
  assert.deepEqual(problems(run(passed, { superagent: "true" })), []);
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
  assert.deepEqual(problems({ check: { result: "failure", outputs: {} } }), ["check is failure"]);
  assert.deepEqual(problems({}), ["check is missing"]);
});
