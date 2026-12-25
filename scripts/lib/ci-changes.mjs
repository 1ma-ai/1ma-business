import { execFileSync } from "node:child_process";
import { appendFileSync } from "node:fs";
import { pathToFileURL } from "node:url";
import { pathspecs } from "../../core/scripts/lib/changed-paths.mjs";

const SHARED = [
  "core",
  ".gitmodules",
  ".nvmrc",
  "package.json",
  "pnpm-lock.yaml",
  "pnpm-workspace.yaml",
  "scripts/lib/ci-changes.mjs",
  ".github/workflows/ci.yml",
];

export const PATHS = {
  // What the company bundle, its virtual machine and the page of company files are made of.
  company: [
    ...SHARED,
    "cloud/**",
    "plugins/1ma-cloud/**",
    "plugins/1ma-team/**",
    "!cloud/finder/**",
    "!cloud/**/*.md",
    "!plugins/1ma-cloud/**/*.md",
    "!plugins/1ma-team/**/*.md",
  ],
  // What the end-to-end test of Superagent runs. A release installs the plugin again for any file
  // of it, so its Markdown counts too.
  superagent: [
    ...SHARED,
    "e2e/**",
    "plugins/1ma-superagent/**",
    ".github/workflows/superagent-e2e.yml",
  ],
};

const git = (repository, ...args) =>
  execFileSync("git", ["-C", repository, ...args], { encoding: "utf8" }).trim();

// A pull request is compared with the main it is merged into. A push is compared with the last main
// whose run was green, so what a red, cancelled or replaced run did not test stays wanted until a
// run tests it. Without such a commit everything runs.
export function baseOf(repository, event, lastGreen) {
  if (event === "push") return lastGreen();
  if (event !== "pull_request") return null;
  const [, main, ...merged] = git(repository, "rev-list", "--parents", "-n1", "HEAD").split(" ");
  return merged.length === 1 ? main : null;
}

export function changedSince(repository, base, patterns) {
  return git(repository, "diff", "--name-only", base, "HEAD", "--", ...pathspecs(patterns))
    .split("\n")
    .filter((line) => line !== "");
}

// Which groups of jobs run. The bundle signs with a public log, so it also waits for the
// repository variable COMPANY_BUILD; the end-to-end test takes half an hour, so a pull request
// leaves it to main.
export function wantedJobs(changed, event, companyBuild) {
  const company = changed.includes("company");
  return {
    company,
    bundle: company && companyBuild === "on",
    superagent: changed.includes("superagent") && event !== "pull_request",
  };
}

function lastGreenMain() {
  try {
    const sha = execFileSync(
      "gh",
      [
        "api",
        `repos/${process.env.GITHUB_REPOSITORY}/actions/workflows/ci.yml/runs?branch=main&event=push&status=success&per_page=1`,
        "--jq",
        ".workflow_runs[0].head_sha // empty",
      ],
      { encoding: "utf8" },
    ).trim();
    if (sha === "") return null;
    git(process.cwd(), "cat-file", "-e", `${sha}^{commit}`);
    return sha;
  } catch (error) {
    console.log(`the last green main is not known: ${error.message}`);
    return null;
  }
}

if (import.meta.url === pathToFileURL(process.argv[1] ?? "").href) {
  const event = process.env.GITHUB_EVENT_NAME;
  const base = baseOf(process.cwd(), event, lastGreenMain);
  console.log(base === null ? "everything runs" : `compared with ${base}`);
  const changed = Object.entries(PATHS)
    .filter(([name, patterns]) => {
      if (base === null) return true;
      const files = changedSince(process.cwd(), base, patterns);
      console.log(`${name}: ${files.join(", ") || "not changed"}`);
      return files.length > 0;
    })
    .map(([name]) => name);
  const wanted = wantedJobs(changed, event, process.env.COMPANY_BUILD);
  for (const [name, runs] of Object.entries(wanted))
    appendFileSync(process.env.GITHUB_OUTPUT, `${name}=${runs}\n`);
}
