import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdirSync, mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { test } from "node:test";
import { companyChanged } from "./company-changed.mjs";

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

test("a merge starts the company jobs for the bundle, the page and a new core, not for Superagent", () => {
  const { root, git, gitlink, file, merge } = repository();
  const pushed = () => companyChanged(root, "push", git("rev-parse", "HEAD^1"));
  merge(() => gitlink("a".repeat(40)));
  assert.deepEqual(companyChanged(root, "pull_request"), ["core"]);
  assert.deepEqual(pushed(), ["core"]);
  merge(() => file("plugins/1ma-superagent/server.ts"));
  assert.deepEqual(pushed(), []);
  merge(() => file("cloud/README.md"));
  assert.deepEqual(pushed(), []);
  merge(() => file("plugins/1ma-team/README.md"));
  assert.deepEqual(pushed(), []);
  merge(() => file("plugins/1ma-team/app.tsx"));
  assert.deepEqual(pushed(), ["plugins/1ma-team/app.tsx"]);
  merge(() => file("cloud/finder/rules.py"));
  assert.deepEqual(pushed(), []);
  merge(() => file("cloud/bundle/install.sh"));
  assert.deepEqual(pushed(), ["cloud/bundle/install.sh"]);
});

test("a run by hand and a push without a merge start everything", () => {
  const { root, file, merge } = repository();
  assert.equal(companyChanged(root, "push"), null);
  merge(() => file("docs/a.md"));
  assert.equal(companyChanged(root, "workflow_dispatch"), null);
});

test("a push of several merges starts everything, whatever the last one brought", () => {
  const { root, git, file, merge } = repository();
  const before = git("rev-parse", "HEAD");
  merge(() => file("cloud/bundle/install.sh"));
  merge(() => file("plugins/1ma-superagent/server.ts"));
  assert.equal(companyChanged(root, "push", before), null);
  assert.equal(companyChanged(root, "push", undefined), null);
});
