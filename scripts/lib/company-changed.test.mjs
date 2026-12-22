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
  return { root, gitlink, file, merge };
}

test("a merge starts the company jobs for the bundle and for a new core, not for Superagent", () => {
  const { root, gitlink, file, merge } = repository();
  merge(() => gitlink("a".repeat(40)));
  for (const event of ["push", "pull_request"])
    assert.deepEqual(companyChanged(root, event), ["core"]);
  merge(() => file("plugins/1ma-superagent/server.ts"));
  assert.deepEqual(companyChanged(root, "push"), []);
  merge(() => file("cloud/README.md"));
  assert.deepEqual(companyChanged(root, "push"), []);
  merge(() => file("cloud/bundle/install.sh"));
  assert.deepEqual(companyChanged(root, "push"), ["cloud/bundle/install.sh"]);
});

test("a run by hand and a push without a merge start everything", () => {
  const { root, file, merge } = repository();
  assert.equal(companyChanged(root, "push"), null);
  merge(() => file("docs/a.md"));
  assert.equal(companyChanged(root, "workflow_dispatch"), null);
});
