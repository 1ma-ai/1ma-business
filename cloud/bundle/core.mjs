import { execFileSync } from "node:child_process";

// The commit of the public repository that a commit of this one is built with.
export function coreCommit(repository, revision = "HEAD") {
  return execFileSync("git", ["-C", repository, "rev-parse", revision + ":core"], {
    encoding: "utf8",
  }).trim();
}
