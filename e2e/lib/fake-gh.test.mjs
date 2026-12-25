import assert from "node:assert/strict";
import { spawn, spawnSync } from "node:child_process";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { after, before, describe, it } from "node:test";
import { setTimeout as sleep } from "node:timers/promises";

import { splitIncluded } from "../../plugins/1ma-superagent/src/release/gh-response.mjs";

const gh = path.resolve(import.meta.dirname, "fake-gh/gh");
const directory = mkdtempSync(path.join(tmpdir(), "fake-gh-"));
const fixtures = path.join(directory, "fixtures.json");
const PULL = "/repos/example/app/pulls/7";
writeFileSync(fixtures, JSON.stringify({ [PULL]: { number: 7 } }));
after(() => rmSync(directory, { recursive: true, force: true }));

function call(...args) {
  return spawnSync(process.execPath, [gh, ...args], {
    encoding: "utf8",
    env: { ...process.env, E2E_GH_FIXTURES: fixtures, E2E_GH_ALLOW: "^/repos/example/app/" },
  });
}

describe("fake gh", () => {
  it("answers the read-only call the plugin makes with the fixture", () => {
    const result = call(
      "api",
      "--method",
      "GET",
      "-H",
      "Accept: application/vnd.github+json",
      PULL,
    );
    assert.equal(result.status, 0);
    assert.deepEqual(JSON.parse(result.stdout), { number: 7 });
  });

  it("answers the call with --include as gh does: status line, headers, body", () => {
    const args = [
      "api",
      "--include",
      "--method",
      "GET",
      "-H",
      "Accept: application/vnd.github+json",
    ];
    const found = call(...args, PULL);
    assert.equal(found.status, 0);
    const parsed = splitIncluded(found.stdout);
    assert.equal(parsed?.httpStatus, 200);
    assert.deepEqual(JSON.parse(parsed.body), { number: 7 });
    const missing = call(...args, "/repos/example/app/pulls/8");
    assert.equal(missing.status, 1);
    assert.equal(splitIncluded(missing.stdout)?.httpStatus, 404);
  });

  it("answers a filtered read with the fixture as it is", () => {
    const result = call("api", "--include", "--method", "GET", PULL, "--jq", "{number}");
    assert.equal(result.status, 0);
    assert.deepEqual(JSON.parse(splitIncluded(result.stdout).body), { number: 7 });
  });

  it("refuses --include given twice", () => {
    assert.equal(call("api", "--include", "--include", PULL).status, 2);
  });

  for (const spelling of [
    ["--method", "POST"],
    ["--method=POST"],
    ["--method=GET"],
    ["-X", "POST"],
    ["-XPOST"],
    ["-X", "GET"],
    ["-f", "title=x"],
    ["-F", "title=x"],
    ["--field", "title=x"],
    ["--raw-field=title=x"],
    ["--input", "body.json"],
    ["--paginate"],
  ])
    it(`refuses ${spelling.join(" ")} on an allowed path`, () => {
      const result = call("api", ...spelling, PULL);
      assert.equal(result.status, 2);
      assert.equal(result.stdout, "");
    });

  it("refuses a second path and a path outside the allowed ones", () => {
    assert.equal(call("api", PULL, "/repos/example/app/pulls/8").status, 2);
    assert.equal(call("api", "/repos/other/app/pulls/7").status, 2);
    assert.equal(call("pr", "view", "7").status, 2);
  });
});

describe("fake gh with repositories behind it", () => {
  const repo = "example/app";
  const bare = path.join(directory, "app.git");
  const work = path.join(directory, "work");
  const table = path.join(directory, "merge.json");
  const log = path.join(directory, "calls.log");
  const hold = path.join(directory, "hold");
  const api = `/repos/${repo}`;
  const env = {
    ...process.env,
    E2E_GH_FIXTURES: table,
    E2E_GH_LOG: log,
    E2E_GH_GIT: JSON.stringify({ [repo]: bare }),
    E2E_GH_HOLD: hold,
  };
  const heads = {};

  function git(cwd, ...args) {
    const identity = ["-c", "user.name=e2e", "-c", "user.email=e2e@example.invalid"];
    const result = spawnSync("git", [...identity, ...args], { cwd, encoding: "utf8" });
    assert.equal(result.status, 0, result.stderr);
    return result.stdout.trim();
  }
  const put = (number, sha) => [
    "api",
    "--include",
    "--method",
    "PUT",
    "-H",
    "Accept: application/vnd.github+json",
    `${api}/pulls/${number}/merge`,
    "-f",
    `sha=${sha}`,
    "-f",
    "merge_method=merge",
  ];
  const merge = (...args) =>
    spawnSync(process.execPath, [gh, ...put(...args)], { encoding: "utf8", env });
  const state = () => JSON.parse(readFileSync(table, "utf8"));

  before(() => {
    git(directory, "init", "-q", "--bare", "-b", "main", bare);
    mkdirSync(work);
    git(work, "init", "-q", "-b", "main");
    const commit = (name) => {
      writeFileSync(path.join(work, name), name);
      git(work, "add", "-A");
      git(work, "commit", "-q", "-m", name);
      return git(work, "rev-parse", "HEAD");
    };
    const main = commit("main");
    git(work, "push", "-q", bare, "main");
    const rows = {};
    for (const number of [1, 2, 3]) {
      git(work, "checkout", "-q", "-B", `pr-${number}`, main);
      heads[number] = commit(`file-${number}`);
      git(work, "push", "-q", bare, `HEAD:refs/pull/${number}/head`);
      rows[number] = {
        number,
        state: "open",
        draft: number === 3,
        merged: false,
        merged_at: null,
        merge_commit_sha: null,
        head: { sha: heads[number] },
      };
    }
    writeFileSync(
      table,
      JSON.stringify({
        ...Object.fromEntries(
          Object.values(rows).map((row) => [`${api}/pulls/${row.number}`, row]),
        ),
        [`${api}/pulls`]: Object.values(rows),
        [`${api}/commits`]: [{ sha: main }],
      }),
    );
  });

  it("refuses a head that is not the pull request's, a draft and an unknown one", () => {
    const main = git(bare, "rev-parse", "main");
    for (const [number, sha, status] of [
      [1, heads[2], 409],
      [3, heads[3], 405],
      [9, heads[1], 404],
    ]) {
      const result = merge(number, sha);
      assert.equal(result.status, 1);
      assert.equal(splitIncluded(result.stdout)?.httpStatus, status);
    }
    assert.equal(git(bare, "rev-parse", "main"), main);
    assert.equal(state()[`${api}/pulls/1`].merged, false);
  });

  it("merges the head into main, says so in every read, and only once", () => {
    const main = git(bare, "rev-parse", "main");
    const result = merge(1, heads[1]);
    assert.equal(result.status, 0, result.stderr);
    const answer = splitIncluded(result.stdout);
    assert.equal(answer?.httpStatus, 200);
    const { sha } = JSON.parse(answer.body);
    assert.equal(git(bare, "rev-parse", "main"), sha);
    assert.equal(git(bare, "log", "-1", "--format=%P", sha), `${main} ${heads[1]}`);
    assert.equal(git(bare, "show", `${sha}:file-1`), "file-1");
    const seen = state();
    for (const row of [
      seen[`${api}/pulls/1`],
      seen[`${api}/pulls`].find((each) => each.number === 1),
    ]) {
      assert.equal(row.state, "closed");
      assert.equal(row.merged, true);
      assert.equal(row.merge_commit_sha, sha);
      assert.ok(Date.parse(row.merged_at) > 0);
    }
    assert.deepEqual(seen[`${api}/commits`], [{ sha }]);
    assert.deepEqual(seen[`${api}/commits/${sha}`], { sha, parents: [main, heads[1]] });
    assert.deepEqual(
      seen[`${api}/commits/${sha}/pulls`].map((each) => [each.number, each.merge_commit_sha]),
      [[1, sha]],
    );
    assert.equal(splitIncluded(merge(1, heads[1]).stdout)?.httpStatus, 405);
    assert.equal(git(bare, "rev-parse", "main"), sha);
  });

  it("merges first and keeps the answer while it is held", async () => {
    writeFileSync(hold, "");
    const child = spawn(process.execPath, [gh, ...put(2, heads[2])], { env });
    let output = "";
    child.stdout.on("data", (chunk) => (output += chunk));
    const closed = new Promise((resolve) => child.on("close", resolve));
    const line = `PUT ${api}/pulls/2/merge`;
    for (let at = 0; at < 100 && !readFileSync(log, "utf8").includes(line); at += 1)
      await sleep(100);
    assert.equal(state()[`${api}/pulls/2`].merged, true);
    await sleep(500);
    assert.equal(output, "");
    assert.equal(child.exitCode, null);
    rmSync(hold);
    assert.equal(await closed, 0);
    assert.equal(splitIncluded(output)?.httpStatus, 200);
    assert.equal(existsSync(hold), false);
  });

  it("merges only with repositories behind it and only in the plugin's own words", () => {
    const { E2E_GH_GIT: _, ...without } = env;
    const call = (args, environment) =>
      spawnSync(process.execPath, [gh, ...args], { encoding: "utf8", env: environment }).status;
    const words = put(3, heads[3]);
    assert.equal(call(words, without), 2);
    assert.equal(call([...words, "-f", "commit_title=x"], env), 2);
    assert.equal(call(words.with(-1, "merge_method=squash"), env), 2);
    assert.equal(call(words.with(3, "POST"), env), 2);
    assert.equal(call(words.with(6, `${api}/pulls/3`), env), 2);
    assert.equal(call(words.with(6, "/repos/other/app/pulls/3/merge"), env), 2);
  });
});
