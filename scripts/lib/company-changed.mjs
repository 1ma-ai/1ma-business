import { execFileSync } from "node:child_process";
import { appendFileSync } from "node:fs";
import { pathToFileURL } from "node:url";
import { changedFiles } from "../../core/scripts/lib/changed-paths.mjs";

// What the company bundle and its virtual machine are made of.
export const PATHS = [
  "cloud/**",
  "plugins/1ma-cloud/**",
  "core",
  ".gitmodules",
  ".nvmrc",
  "package.json",
  "pnpm-lock.yaml",
  "pnpm-workspace.yaml",
  "scripts/lib/company-changed.mjs",
  ".github/workflows/ci.yml",
  "!cloud/**/*.md",
  "!plugins/1ma-cloud/**/*.md",
];

// Both a pull request's checkout and a push to main are a merge, so the first
// parent is main as it was. Anything else runs everything.
export function companyChanged(repository, event) {
  const parents = execFileSync("git", ["-C", repository, "rev-list", "--parents", "-n1", "HEAD"], {
    encoding: "utf8",
  });
  const merge = parents.trim().split(" ").length === 3;
  if (!["push", "pull_request"].includes(event) || !merge) return null;
  return changedFiles(repository, PATHS);
}

if (import.meta.url === pathToFileURL(process.argv[1] ?? "").href) {
  const files = companyChanged(process.cwd(), process.env.GITHUB_EVENT_NAME);
  console.log(files === null ? "everything runs" : files.join("\n") || "no company file changed");
  appendFileSync(process.env.GITHUB_OUTPUT, `company=${files === null || files.length > 0}\n`);
}
