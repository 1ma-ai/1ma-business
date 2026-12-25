// Superagent releases itself: one 1ma server runs the plugin, and the plugin installs new commits
// of this repository and of core with their own release scripts. Git and GitHub are local: bare
// repositories stand behind the github.com URLs, and a fake gh answers from fixtures and merges
// there. The author and the reviewer are stub agents.
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import {
  chmodSync,
  existsSync,
  mkdirSync,
  readFileSync,
  readdirSync,
  renameSync,
  rmSync,
  writeFileSync,
} from "node:fs";
import path from "node:path";
import { DatabaseSync } from "node:sqlite";
import { after, before, describe, it } from "node:test";
import { STUB_PROVIDER, Server, requireEnv, waitFor } from "../../core/e2e/lib/servers.mjs";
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
const authorLog = path.join(root, "author.log");
const reviewerLog = path.join(root, "reviewer.log");
// While one of these files exists, a release waits after its dependencies are installed, or
// GitHub keeps the answer to a merge it has already made.
const releaseHold = path.join(root, "release-hold");
const releaseHeld = path.join(root, "release-held");
const answerHold = path.join(root, "answer-hold");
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
    E2E_GH_GIT: JSON.stringify(
      Object.fromEntries(Object.values(repos).map((repo) => [repo.name, repo.bare])),
    ),
    E2E_GH_HOLD: answerHold,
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

let runs = 0;
const DONE = { status: "completed", conclusion: "success" };

// The fixtures are GitHub's whole state, and a merge of the fake gh changes them too: nothing is
// written here while a merge can be on its way.
const github = () => JSON.parse(readFileSync(fixtures, "utf8"));
function answer(routes) {
  writeFileSync(`${fixtures}.next`, JSON.stringify({ ...github(), ...routes }));
  renameSync(`${fixtures}.next`, fixtures);
}

function greenBuild(repo, sha, merged = []) {
  const id = ++runs;
  const api = `/repos/${repo.name}`;
  return {
    [workflowRunsPath(repo.name, "ci.yml", sha)]: {
      total_count: 1,
      workflow_runs: [{ id, head_sha: sha, head_branch: "main", event: "push", ...DONE }],
    },
    [runJobsPath(repo.name, id)]: {
      total_count: repo.jobs.length,
      jobs: repo.jobs.map((name) => ({ name, ...DONE })),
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

// A ready pull request of the author, and its checks.
function pull({ repo, number, branch, head }) {
  const row = {
    number,
    state: "open",
    draft: false,
    merged: false,
    merged_at: null,
    mergeable_state: "clean",
    merge_commit_sha: null,
    created_at: openedAt,
    updated_at: new Date().toISOString(),
    user: { login: "linux-bot" },
    head: { ref: branch, sha: head, repo: { full_name: repo.name } },
    base: { ref: "main", repo: { full_name: repo.name } },
  };
  const api = `/repos/${repo.name}`;
  const main = run("git", ["rev-parse", "main"], repo.bare);
  return {
    [`${api}/pulls`]: [row],
    [`${api}/pulls/${number}`]: row,
    [`${api}/compare/${main}...${head}`]: { status: "ahead" },
  };
}

function checks({ repo, number, branch, head, run: id }, state) {
  return {
    [`/repos/${repo.name}/actions/workflows/ci.yml/runs?head_sha=${head}&event=pull_request&per_page=100`]:
      {
        total_count: 1,
        workflow_runs: [
          {
            id,
            head_sha: head,
            head_branch: branch,
            event: "pull_request",
            run_attempt: 1,
            pull_requests: [{ number }],
            ...state,
          },
        ],
      },
    [runJobsPath(repo.name, id)]: {
      total_count: repo.jobs.length,
      jobs: repo.jobs.map((name) => ({ name, ...state })),
    },
  };
}

// The merge commit GitHub made of the pull request, or null.
const mergeOf = ({ repo, number }) =>
  github()[`/repos/${repo.name}/pulls/${number}`].merge_commit_sha;

const ghCalls = () => readFileSync(ghLog, "utf8").split("\n");
const mergeCalls = ({ repo, number }) =>
  ghCalls().filter((line) => line === `PUT /repos/${repo.name}/pulls/${number}/merge`);

// ---- commits

function commit(repo, message, change) {
  run("git", ["fetch", "-q", "origin", "main"], repo.work);
  run("git", ["checkout", "-q", "--detach", "origin/main"], repo.work);
  change(path.join(repo.work, `plugins/${repo.plugin}`));
  run("git", ["add", "-A"], repo.work);
  run("git", ["commit", "-q", "-m", message], repo.work);
  return run("git", ["rev-parse", "HEAD"], repo.work);
}

// Main moves first, then GitHub names the new commit, as after a real merge.
function push(repo, message, change) {
  const sha = commit(repo, message, change);
  run("git", ["push", "-q", "origin", "HEAD:refs/heads/main"], repo.work);
  answer(greenBuild(repo, sha));
  return sha;
}

function propose(repo, number, branch, change) {
  const head = commit(repo, branch, change);
  const refs = [`HEAD:refs/heads/${branch}`, `HEAD:refs/pull/${number}/head`];
  run("git", ["push", "-q", "origin", ...refs], repo.work);
  return { repo, number, branch, head, run: ++runs };
}

const version = (name) => (folder) =>
  writeFileSync(path.join(folder, "e2e-version.ts"), `export const version = "${name}";\n`);

// The next version says who it is in what it tells an author.
const MARK = "[e2e: next version]";
function speaksForItself(folder) {
  const file = path.join(folder, "strings.ts");
  const text = readFileSync(file, "utf8");
  const marked = text
    .replace("`${pull} is merged as", `\`${MARK} \${pull} is merged as`)
    .replace("`${pull} влит как", `\`${MARK} \${pull} влит как`);
  assert.equal(marked.split(MARK).length, 3, "both languages carry the mark");
  writeFileSync(file, marked);
}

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

const entries = (log) =>
  existsSync(log)
    ? readFileSync(log, "utf8")
        .split("\n")
        .filter((line) => line !== "")
        .map((line) => JSON.parse(line))
    : [];

// A message to the author's idle task becomes a turn, and the stub agent logs the turn.
const toldAuthor = ({ repo, number }) =>
  entries(authorLog)
    .filter(
      (entry) =>
        entry.kind === "prompt" && new RegExp(`${repo.name}#${number}\\b`).test(entry.text),
    )
    .map((entry) => entry.text);

// What the plugin has written down about its merges, deploys and reviews.
function rows(sql, ...values) {
  const file = path.join(server.dataDir, "plugins", PLUGIN, "data.db");
  const database = new DatabaseSync(file, { readOnly: true });
  try {
    return database.prepare(sql).all(...values);
  } finally {
    database.close();
  }
}
const mergesOf = ({ repo, number }) =>
  rows(
    `SELECT attempt_id AS id, state, answer_status AS answer, merge_sha AS sha FROM release_landings
     WHERE target_id = ? AND kind = 'merge' AND pr = ? ORDER BY created_at`,
    repo.id,
    number,
  ).map((row) => ({ ...row }));

describe("Superagent releases itself", () => {
  let author;
  let good;
  let own;
  let other;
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
    executable(
      path.join(server.home, ".claude/bin/heavy"),
      `shift 2
"$@" || exit $?
while [ -e '${releaseHold}' ]; do touch '${releaseHeld}'; sleep 0.2; done`,
    );
    writeFileSync(fixtures, "{}");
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
    const agent = (id, file, log) => ({
      id,
      displayName: id,
      command: process.execPath,
      args: [path.join(source, file)],
      env: { E2E_STUB_LOG: log },
    });
    server.configurePlugin(
      "provider-acp",
      "customAgents",
      JSON.stringify([
        agent("stub", "core/e2e/lib/stub-acp-agent.mjs", authorLog),
        agent("reviewer", "e2e/lib/reviewer-agent.mjs", reviewerLog),
      ]),
    );
    author = server.bbJson([
      "thread",
      "spawn",
      "--project",
      await server.createProject("author", path.join(root, "author")),
      "--provider",
      STUB_PROVIDER,
      "--model",
      "claude-author",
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
          reviewModels: [
            { providerId: "acp-reviewer", model: "gpt-reviewer", reasoningLevel: "high" },
          ],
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

  it("merges its own next version, is replaced by it, and loses nothing of the other repository", async () => {
    own = propose(business, 1, "next-superagent", speaksForItself);
    other = propose(core, 5, "next-gateway", version("next"));
    // The other repository's merge waits for its checks until this one's release is under way.
    writeFileSync(releaseHold, "");
    answer({
      ...pull(own),
      ...checks(own, DONE),
      ...pull(other),
      ...checks(other, { status: "in_progress", conclusion: null }),
    });
    await server.api("PATCH", `/threads/${author}/plugin-metadata`, {
      pluginId: PLUGIN,
      set: {
        claims: [own, other].map(({ repo, number, branch }) => ({
          repo: repo.name,
          number,
          branch,
          checkoutConfirmed: true,
          claimedAt: Date.now(),
        })),
      },
    });
    await waitFor("both pull requests are reviewed", DEPLOYED, () => {
      const passed = rows("SELECT pr FROM release_reviews WHERE state = 'done' ORDER BY pr");
      return passed.length === 2;
    });
    good = await waitFor("Superagent merges its own next version", PASSED, () => mergeOf(own));
    answer(greenBuild(business, good, [own.number]));
    await waitFor("its release is under way", DEPLOYED, () => existsSync(releaseHeld));
    assert.equal(attemptsOf(business, good)[0].phase, "preparing", "nothing is installed yet");
    assert.equal(mergeOf(other), null, "running checks hold the other merge");

    writeFileSync(answerHold, "");
    answer(checks(other, DONE));
    await waitFor(
      "GitHub has made the other merge",
      PASSED,
      () => mergeCalls(other).length > 0,
      200,
    );
    const [sent] = mergesOf(other);
    assert.deepEqual([sent.state, sent.answer], ["sending", null], "GitHub has not answered");

    rmSync(releaseHold);
    const attempt = await ended(business, good);
    assert.equal(attempt.outcome, "done", attempt.reason);
    assert.ok(installed(PLUGIN).rootDir.includes(`/${good}/`), "the new version runs");
    assert.deepEqual(
      mergesOf(other),
      [sent],
      "the merge is still open when the new version starts",
    );
    rmSync(answerHold);
    await runsAt(business, good);

    const merge = mergeOf(other);
    await waitFor("the new version finds the merge", DEPLOYED, () => {
      const [{ state }] = mergesOf(other);
      return state !== "sending";
    });
    assert.deepEqual(mergesOf(other), [{ ...sent, state: "merged", sha: merge }]);
    answer(greenBuild(core, merge, [other.number]));
    await runsAt(core, merge);
    await waitFor("the author is told of both", PASSED, () =>
      [own, other].every((each) => toldAuthor(each).length > 0),
    );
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
    const gateway = push(core, "a later gateway", version("later"));
    await runsAt(business, good);
    await runsAt(core, gateway);
  });

  it("did each thing once: failed versions, reviews, merges, releases and messages", async () => {
    for (const sha of failed) assert.equal(attemptsOf(business, sha).length, 1);
    assert.equal(entries(reviewerLog).filter((entry) => entry.kind === "prompt").length, 2);
    for (const each of [own, other]) {
      const sha = mergeOf(each);
      assert.equal(mergeCalls(each).length, 1);
      assert.deepEqual(
        mergesOf(each).map((row) => [row.state, row.sha]),
        [["merged", sha]],
      );
      const deploys = rows(
        "SELECT state FROM release_landings WHERE kind = 'deploy' AND commit_sha = ?",
        sha,
      );
      assert.deepEqual(
        deploys.map((row) => row.state),
        ["done"],
      );
      const told = toldAuthor(each);
      assert.equal(told.length, 1, told.join("\n---\n"));
      for (const words of [MARK, sha.slice(0, 7), each.repo.plugin])
        assert.ok(told[0].includes(words), `${words} is missing in: ${told[0]}`);
    }
    assert.deepEqual(
      ghCalls().filter((line) => line.startsWith("REJECTED")),
      [],
    );
  });
});
