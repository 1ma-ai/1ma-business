// Superagent releases itself: one 1ma server runs the plugin, and the plugin installs new commits
// of this repository and of core with their own release scripts. Git and GitHub are local: bare
// repositories stand behind the github.com URLs, and a fake gh answers from fixtures.
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import {
  chmodSync,
  mkdirSync,
  readFileSync,
  readdirSync,
  renameSync,
  rmSync,
  writeFileSync,
} from "node:fs";
import path from "node:path";
import { after, before, describe, it } from "node:test";
import {
  STUB_MODEL,
  STUB_PROVIDER,
  Server,
  requireEnv,
  waitFor,
} from "../../core/e2e/lib/servers.mjs";
import { recordPath } from "../../core/scripts/lib/release/install-record.mjs";
import { runJobsPath, workflowRunsPath } from "../../core/scripts/lib/release/build-verdict.mjs";

const source = path.resolve(import.meta.dirname, "../..");
const root = path.join(requireEnv("E2E_ROOT"), "self-update");
const PLUGIN = "1ma-superagent";
const CORE_PLUGIN = "1ma-gateway";
const DEPLOYED = 15 * 60_000;
const PASSED = 5 * 60_000;

const repos = {
  business: {
    name: "1ma-ai/1ma-business",
    from: source,
    jobs: JSON.parse(readFileSync(path.join(source, "scripts/release-jobs.json"), "utf8")),
    plugin: PLUGIN,
  },
  core: {
    name: "1ma-ai/1ma",
    from: path.join(source, "core"),
    jobs: JSON.parse(readFileSync(path.join(source, "core/scripts/release-jobs.json"), "utf8")),
    plugin: CORE_PLUGIN,
  },
};
for (const [id, repo] of Object.entries(repos))
  Object.assign(repo, {
    id,
    bare: path.join(root, "git", `${id}.git`),
    work: path.join(root, "work", id),
    canonical: path.join(root, "canonical", id),
  });
const { business, core } = repos;

const bin = path.join(root, "bin");
const fixtures = path.join(root, "github.json");
const ghLog = path.join(root, "gh-calls.log");
const stubLog = path.join(root, "stub.log");
mkdirSync(bin, { recursive: true });

const server = new Server({
  name: "linux",
  port: 18_460,
  daemonPort: 18_470,
  root,
  packageDir: path.join(requireEnv("E2E_ROOT"), "server-package"),
  env: {
    PATH: [bin, path.resolve(import.meta.dirname, "../lib/fake-gh"), process.env.PATH].join(":"),
    E2E_GH_FIXTURES: fixtures,
    E2E_GH_LOG: ghLog,
  },
});
const commandEnv = {
  ...Object.fromEntries(
    Object.entries(process.env).filter(([key]) => !/^(BB_|GITHUB_|GH_TOKEN$|XDG_)/.test(key)),
  ),
  ...server.extraEnv,
  HOME: server.home,
};
const recordOf = (repo) => recordPath({ HOME: server.home }, repo.name);

function run(command, args, cwd) {
  const result = spawnSync(command, args, {
    cwd,
    env: commandEnv,
    encoding: "utf8",
    timeout: DEPLOYED,
    maxBuffer: 64 * 1024 * 1024,
  });
  if (result.status !== 0)
    throw new Error(
      `${command} ${args.join(" ")} exited ${result.status ?? result.error}\n${result.stdout}\n${result.stderr}`,
    );
  return result.stdout.trim();
}

function executable(file, lines) {
  mkdirSync(path.dirname(file), { recursive: true });
  writeFileSync(file, `#!/bin/sh\n${lines}\n`);
  chmodSync(file, 0o755);
}

// ---- GitHub

const github = {};
let runs = 0;

function answer(routes) {
  Object.assign(github, routes);
  writeFileSync(`${fixtures}.next`, JSON.stringify(github));
  renameSync(`${fixtures}.next`, fixtures);
}

function greenBuild(repo, sha, merged = []) {
  const id = ++runs;
  const done = { status: "completed", conclusion: "success" };
  const api = `/repos/${repo.name}`;
  return {
    [workflowRunsPath(repo.name, "ci.yml", sha)]: {
      total_count: 1,
      workflow_runs: [{ id, head_sha: sha, head_branch: "main", event: "push", ...done }],
    },
    [runJobsPath(repo.name, id)]: {
      total_count: repo.jobs.length,
      jobs: repo.jobs.map((name) => ({ name, ...done })),
    },
    [`${api}/commits/${sha}/pulls`]: merged.map((number) => ({
      number,
      merged_at: new Date().toISOString(),
      merge_commit_sha: sha,
    })),
    [`${api}/commits`]: [{ sha }],
  };
}

const openedAt = new Date(Date.now() - 60 * 60_000).toISOString();

function pull(number, mergeSha = null) {
  const merged = mergeSha !== null;
  return {
    number,
    state: merged ? "closed" : "open",
    draft: true,
    merged,
    merged_at: merged ? new Date().toISOString() : null,
    mergeable_state: "clean",
    merge_commit_sha: mergeSha,
    created_at: openedAt,
    updated_at: new Date().toISOString(),
    user: { login: "linux-bot" },
    head: { ref: "next", sha: "a".repeat(40), repo: { full_name: business.name } },
    base: { ref: "main", repo: { full_name: business.name } },
  };
}

const pulls = (row) => ({
  [`/repos/${business.name}/pulls`]: [row],
  [`/repos/${business.name}/pulls/${row.number}`]: row,
});

// ---- commits of main

// Main moves first, then GitHub names the new commit, as after a real merge.
function push(repo, message, change, routes = () => ({})) {
  change(path.join(repo.work, `plugins/${repo.plugin}`));
  run("git", ["add", "-A"], repo.work);
  run("git", ["commit", "-q", "-m", message], repo.work);
  run("git", ["push", "-q", "origin", "HEAD:main"], repo.work);
  const sha = run("git", ["rev-parse", "HEAD"], repo.work);
  answer({ ...greenBuild(repo, sha), ...routes(sha) });
  return sha;
}

const version = (name) => (folder) =>
  writeFileSync(path.join(folder, "e2e-version.ts"), `export const version = "${name}";\n`);

function serverEntry(code) {
  return (folder) => {
    const manifest = path.join(folder, "package.json");
    const json = JSON.parse(readFileSync(manifest, "utf8"));
    json.bb.server = code === null ? "./server.ts" : "./e2e-server.ts";
    writeFileSync(manifest, `${JSON.stringify(json, null, 2)}\n`);
    if (code === null) rmSync(path.join(folder, "e2e-server.ts"));
    else writeFileSync(path.join(folder, "e2e-server.ts"), `${code}\n`);
  };
}

// It starts, and says so itself: bb takes such a version as installed.
const NEEDS_SETTINGS = `interface Bb {
  status: { needsConfiguration(message: string): void };
}
export default function plugin(bb: Bb): void {
  bb.status.needsConfiguration("e2e: a new setting is missing");
}`;
const DOES_NOT_START = `export default function plugin(): void {
  throw new Error("e2e: this version does not start");
}`;

// ---- what the server says

const record = (repo) => JSON.parse(readFileSync(recordOf(repo), "utf8"));
const attemptsOf = (repo, sha) => record(repo).attempts.filter((attempt) => attempt.commit === sha);

function installed(id) {
  const { plugins } = server.bbJson(["plugin", "list"]);
  return plugins.find((plugin) => plugin.id === id);
}

async function target(repo) {
  const { targets } = await server.rpc(PLUGIN, "releases.v1.view", {});
  return targets.find((row) => row.id === repo.id);
}

function ended(repo, sha) {
  return waitFor(`the release of ${sha.slice(0, 7)} in ${repo.id}`, DEPLOYED, () => {
    const attempt = attemptsOf(repo, sha).at(-1);
    return attempt?.phase === "ended" && attempt.outcome !== "not_run" ? attempt : null;
  });
}

// The plugin itself says so, in a pass that began after the release ended.
async function judged(repo, says) {
  const since = Date.now();
  const row = await waitFor(`${repo.id} says ${says}`, PASSED, async () => {
    const seen = await target(repo);
    return seen.lastPassAt > since && says.test(seen.waiting ?? "") ? seen : null;
  });
  assert.equal(row.held, false, `${repo.id} is held: ${row.holdReason}`);
}

async function runsAt(repo, sha) {
  const attempt = await ended(repo, sha);
  assert.equal(attempt.outcome, "done", attempt.reason);
  assert.equal(attemptsOf(repo, sha).length, 1, "one start for one commit");
  const plugin = installed(repo.plugin);
  assert.ok(plugin.rootDir.includes(`/${sha}/`), `${repo.plugin} runs from ${plugin.rootDir}`);
  await judged(repo, new RegExp(`Up to date at ${sha.slice(0, 7)}`));
}

async function returnsTo(good, sha, why) {
  const attempt = await ended(business, sha);
  assert.equal(attempt.outcome, "failed", attempt.reason);
  assert.match(attempt.reason, why);
  assert.equal(attempt.restoredTo, good);
  const plugin = installed(PLUGIN);
  assert.equal(plugin.status, "running");
  assert.ok(plugin.rootDir.includes(`/${good}/`), `the plugin runs from ${plugin.rootDir}`);
  await judged(business, new RegExp(`Not deployable: ${sha.slice(0, 7)} failed to install`));
}

function pluginHosts() {
  return readdirSync("/proc")
    .filter((name) => /^\d+$/.test(name))
    .filter((pid) => {
      try {
        const command = readFileSync(`/proc/${pid}/cmdline`, "utf8");
        return (
          command.includes("bb-plugin-host-worker") &&
          command.includes(server.dataDir) &&
          command.split("\0").includes(PLUGIN)
        );
      } catch {
        return false;
      }
    })
    .map(Number);
}

// The author is a stub agent: a message to its idle task becomes a turn, and the turn is logged.
function toldAuthor() {
  return readFileSync(stubLog, "utf8")
    .split("\n")
    .filter((line) => line !== "")
    .map((line) => JSON.parse(line))
    .filter((entry) => entry.kind === "prompt" && /#1\b/.test(entry.text));
}

describe("Superagent releases itself", () => {
  let author;
  let good;
  const failed = [];

  before(async () => {
    mkdirSync(server.home, { recursive: true });
    const urls = Object.values(repos)
      .map((repo) => `[url "${repo.bare}"]\n\tinsteadOf = https://github.com/${repo.name}.git`)
      .join("\n");
    writeFileSync(
      path.join(server.home, ".gitconfig"),
      `${urls}\n[protocol "file"]\n\tallow = always\n[user]\n\tname = e2e\n\temail = e2e@example.invalid\n`,
    );
    const bb = `BB_SERVER_URL='${server.url}' BB_DATA_DIR='${server.dataDir}'`;
    executable(path.join(bin, "1ma"), `${bb} exec '${process.execPath}' '${server.bbCli}' "$@"`);
    // The queue for heavy commands on a workstation: --wait <seconds> <command>.
    executable(path.join(server.home, ".claude/bin/heavy"), 'shift 2\nexec "$@"');
    answer({});
    for (const repo of Object.values(repos)) {
      run("git", ["init", "-q", "--bare", "-b", "main", repo.bare], root);
      run("git", ["push", "-q", repo.bare, "HEAD:refs/heads/main"], repo.from);
      for (const clone of [repo.work, repo.canonical])
        run("git", ["clone", "-q", `https://github.com/${repo.name}.git`, clone], root);
      answer({
        ...greenBuild(repo, run("git", ["rev-parse", "HEAD"], repo.work)),
        [`/repos/${repo.name}/pulls`]: [],
      });
    }
    good = run("git", ["rev-parse", "HEAD"], business.work);

    server.start();
    await server.waitReady();
    for (const repo of Object.values(repos)) {
      run("node", ["scripts/release-linux.mjs", `--add=${repo.plugin}`], repo.canonical);
      const args = ["--name", repo.id, "--root", repo.canonical, "--machine"];
      repo.project = server.bbJson(["project", "create", ...args, await server.hostId()]).id;
    }
    // The canonical clones name a local folder as their remote here, so the author works in a
    // folder without one and claims with a confirmed checkout.
    server.registerStubAgent(stubLog);
    author = server.bbJson([
      "thread",
      "spawn",
      "--project",
      await server.createProject("author", path.join(root, "author")),
      "--provider",
      STUB_PROVIDER,
      "--model",
      STUB_MODEL,
      "--prompt",
      "[stub:reply opened the pull request]",
      "--title",
      "author",
    ]).id;
    await waitFor("the author's first turn", 120_000, async () => {
      const events = await server.api(
        "GET",
        `/threads/${author}/events?types=turn/completed&limit=10`,
      );
      return events.length > 0;
    });
    const settings = {
      role: "control",
      serverName: "linux",
      repos: JSON.stringify(
        Object.values(repos).map(({ name }) => ({
          repo: name,
          accounts: { linux: ["linux-bot"] },
        })),
      ),
      releaseTargets: JSON.stringify(
        Object.values(repos).map((repo) => ({
          id: repo.id,
          repo: repo.name,
          repoPath: repo.canonical,
          projectId: repo.project,
          mode: "live",
          landing: "github",
          workflow: "ci.yml",
          buildJobs: repo.jobs,
          installRecord: recordOf(repo),
          deployScript: "scripts/release-linux.mjs",
          reviewModels: [{ providerId: "codex", model: "astra", reasoningLevel: "high" }],
        })),
      ),
    };
    for (const [key, value] of Object.entries(settings)) server.configurePlugin(PLUGIN, key, value);
  });

  after(async () => {
    await server.stop();
  });

  it("takes over both repositories as the hand-made first release left them", async () => {
    for (const repo of Object.values(repos)) {
      const { commit } = record(repo).verified;
      await judged(repo, new RegExp(`Up to date at ${commit.slice(0, 7)}`));
    }
  });

  it("installs its own next version and tells the author once", async () => {
    answer(pulls(pull(1)));
    await server.api("PATCH", `/threads/${author}/plugin-metadata`, {
      pluginId: PLUGIN,
      set: {
        claims: [
          {
            repo: business.name,
            number: 1,
            branch: "next",
            checkoutConfirmed: true,
            claimedAt: Date.now(),
          },
        ],
      },
    });
    await waitFor("the claim is linked", PASSED, async () => {
      const list = await server.rpc(PLUGIN, "work.v1.pullRequests", {});
      return list.pullRequests.find((row) => row.number === 1)?.link.kind === "claim";
    });
    good = push(business, "next version", version("next"), (sha) => ({
      ...greenBuild(business, sha, [1]),
      ...pulls(pull(1, sha)),
    }));
    await runsAt(business, good);
    await waitFor("the author is told", PASSED, () => toldAuthor().length > 0);
  });

  it("finishes a release during which its own host process is killed", async () => {
    good = push(business, "a version installed without the host", version("killed host"));
    await waitFor(
      "the release has started",
      PASSED,
      () => attemptsOf(business, good).length > 0,
      200,
    );
    const hosts = pluginHosts();
    assert.notEqual(hosts.length, 0, "the plugin has a host process");
    assert.equal(attemptsOf(business, good)[0].phase, "preparing", "nothing is installed yet");
    for (const pid of hosts) process.kill(pid, "SIGKILL");
    await runsAt(business, good);
  });

  it("goes back when its new version waits for a setting", async () => {
    const sha = push(business, "a version with a new setting", serverEntry(NEEDS_SETTINGS));
    failed.push(sha);
    await returnsTo(good, sha, /it ran before and is needs-configuration/);
  });

  it("goes back when its new version does not start", async () => {
    const sha = push(business, "a version that does not start", serverEntry(DOES_NOT_START));
    failed.push(sha);
    await returnsTo(good, sha, /this version does not start/);
  });

  it("installs the repair, and a commit of core that lands at the same moment", async () => {
    good = push(business, "the repair", (folder) => {
      serverEntry(null)(folder);
      version("repaired")(folder);
    });
    const other = push(core, "next gateway", version("next"));
    await runsAt(business, good);
    await runsAt(core, other);
  });

  it("started each failed version once and told the author once", async () => {
    for (const sha of failed) assert.equal(attemptsOf(business, sha).length, 1);
    assert.equal(toldAuthor().length, 1);
    const calls = readFileSync(ghLog, "utf8").split("\n");
    assert.deepEqual(
      calls.filter((line) => line.startsWith("REJECTED")),
      [],
    );
  });
});
