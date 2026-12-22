import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";

// The commit of the public repository that the commit being released is built
// with. The files packed are those of the checkout, so it has to be that commit.
export function coreCommit(repository, source) {
  const git = (revision) =>
    execFileSync("git", ["-C", repository, "rev-parse", revision], { encoding: "utf8" }).trim();
  assert.equal(git("HEAD"), source, "the checkout is not the commit being released");
  return git(source + ":core");
}
