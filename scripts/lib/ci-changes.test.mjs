import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdirSync, mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { test } from "node:test";
import { baseOf, changedSince, PATHS } from "./ci-changes.mjs";

function repository() {
  const root = mkdtempSync(path.join(tmpdir(), "changed-"));
  const git = (...args) =>
    execFileSync(
      "git",
      ["-C", root, "-c", "user.name=t", "-c", "user.email=t@example.test", ...args],
      { encoding: "utf8" },
    ).trim();
  git("init", "-q", "-b", "main");
  git("commit", "-q", "--allow-empty", "-m", "start");
  const gitlink = (commit) => git("update-index", "--add", "--cacheinfo", `160000,${commit},core`);
  const file = (name) => {
    mkdirSync(path.dirname(path.join(root, name)), { recursive: true });
    writeFileSync(path.join(root, name), "");
    git("add", name);
  };
  const merge = (change) => {
    git("checkout", "-q", "-b", "side");
    change();
    git("commit", "-q", "-m", "change");
    git("checkout", "-q", "main");
    git("merge", "-q", "--no-ff", "-m", "merge", "side");
    git("branch", "-q", "-D", "side");
  };
  return { root, git, gitlink, file, merge };
}

test("a merge starts the jobs its files need", () => {
  const { root, git, gitlink, file, merge } = repository();
  const wanted = () => {
    const base = baseOf(root, "pull_request", () => assert.fail("a pull request has its own base"));
    assert.equal(base, git("rev-parse", "HEAD^1"));
    return Object.entries(PATHS)
      .filter(([, patterns]) => changedSince(root, base, patterns).length > 0)
      .map(([name]) => name);
  };
  merge(() => gitlink("a".repeat(40)));
  assert.deepEqual(wanted(), ["company", "superagent"]);
  for (const [name, jobs] of [
    ["plugins/1ma-superagent/server.ts", ["superagent"]],
    ["plugins/1ma-superagent/README.md", []],
    ["e2e/superagent/bot.test.mjs", ["superagent"]],
    ["cloud/README.md", []],
    ["plugins/1ma-team/README.md", []],
    ["plugins/1ma-team/app.tsx", ["company"]],
    ["cloud/finder/rules.py", []],
    ["cloud/bundle/install.sh", ["company"]],
    [".github/workflows/ci.yml", ["company", "superagent"]],
  ]) {
    merge(() => file(name));
    assert.deepEqual(wanted(), jobs, name);
  }
});

test("what a red run of main did not pass stays wanted by the pushes after it", () => {
  const { root, git, file, merge } = repository();
  const green = git("rev-parse", "HEAD");
  merge(() => file("plugins/1ma-superagent/server.ts"));
  merge(() => file("docs/a.md"));
  const base = baseOf(root, "push", () => green);
  assert.equal(base, green);
  assert.deepEqual(changedSince(root, base, PATHS.superagent), [
    "plugins/1ma-superagent/server.ts",
  ]);
  assert.deepEqual(changedSince(root, base, PATHS.company), []);
});

test("a run by hand and a push without a green main before it start everything", () => {
  const { root, file, merge } = repository();
  assert.equal(
    baseOf(root, "push", () => null),
    null,
  );
  assert.equal(baseOf(root, "pull_request"), null);
  merge(() => file("docs/a.md"));
  assert.equal(baseOf(root, "workflow_dispatch"), null);
});
