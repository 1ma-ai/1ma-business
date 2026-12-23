import { execFileSync } from "node:child_process";
import { appendFileSync } from "node:fs";
import { pathToFileURL } from "node:url";
import { changedFiles } from "../../core/scripts/lib/changed-paths.mjs";

// What the company bundle, its virtual machine and the page of company files are made of.
export const PATHS = [
  "cloud/**",
  "plugins/1ma-cloud/**",
  "plugins/1ma-team/**",
  "core",
  ".gitmodules",
  ".nvmrc",
  "package.json",
  "pnpm-lock.yaml",
  "pnpm-workspace.yaml",
  "scripts/lib/company-changed.mjs",
  ".github/workflows/ci.yml",
  "!cloud/finder/**",
  "!cloud/**/*.md",
  "!plugins/1ma-cloud/**/*.md",
  "!plugins/1ma-team/**/*.md",
];

// A pull request's checkout is a merge into main, and so is a push that brings
// one pull request: the first parent is main as it was. Anything else, also a
// push of several merges at once, runs everything.
export function companyChanged(repository, event, before) {
  const parents = execFileSync("git", ["-C", repository, "rev-list", "--parents", "-n1", "HEAD"], {
    encoding: "utf8",
  });
  const [, main, ...merged] = parents.trim().split(" ");
  if (merged.length !== 1) return null;
  if (event !== "pull_request" && !(event === "push" && main === before)) return null;
  return changedFiles(repository, PATHS);
}

if (import.meta.url === pathToFileURL(process.argv[1] ?? "").href) {
  const files = companyChanged(process.cwd(), process.env.GITHUB_EVENT_NAME, process.env.BEFORE);
  console.log(files === null ? "everything runs" : files.join("\n") || "no company file changed");
  appendFileSync(process.env.GITHUB_OUTPUT, `company=${files === null || files.length > 0}\n`);
}
