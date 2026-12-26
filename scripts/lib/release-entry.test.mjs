import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { cpSync, existsSync, mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { afterEach, beforeEach, test } from "node:test";
import { fileURLToPath } from "node:url";

const entry = fileURLToPath(new URL("../release-linux.mjs", import.meta.url));
let temp;

// Git refuses a submodule from a local folder unless it is told otherwise.
const env = {
  ...process.env,
  GIT_CONFIG_COUNT: "3",
  GIT_CONFIG_KEY_0: "protocol.file.allow",
  GIT_CONFIG_VALUE_0: "always",
  GIT_CONFIG_KEY_1: "user.name",
  GIT_CONFIG_VALUE_1: "test",
  GIT_CONFIG_KEY_2: "user.email",
  GIT_CONFIG_VALUE_2: "test@example.com",
};

function git(directory, ...args) {
  const result = spawnSync("git", ["-C", directory, ...args], { encoding: "utf8", env });
  assert.equal(result.status, 0, result.stderr);
  return result.stdout.trim();
}

function repository(name, files) {
  const directory = path.join(temp, name);
  for (const [file, content] of Object.entries(files)) {
    mkdirSync(path.dirname(path.join(directory, file)), { recursive: true });
    writeFileSync(path.join(directory, file), content);
  }
  git(temp, "init", "--quiet", "--initial-branch=main", directory);
  git(directory, "add", ".");
  git(directory, "commit", "--quiet", "--message", name);
  return directory;
}

// A tree as the release service makes it: a worktree, its submodules not there yet.
function freshTree() {
  const core = repository("core", {
    "scripts/release-linux.mjs":
      "console.log(JSON.stringify({ args: process.argv.slice(2), repo: process.env.ONEMA_REPO }));\n",
  });
  const closed = repository("closed", { "README.md": "closed\n" });
  mkdirSync(path.join(closed, "scripts"));
  cpSync(entry, path.join(closed, "scripts/release-linux.mjs"));
  git(closed, "submodule", "--quiet", "add", core, "core");
  git(closed, "add", ".");
  git(closed, "commit", "--quiet", "--message", "core");
  const tree = path.join(temp, "tree");
  git(closed, "worktree", "add", "--quiet", "--detach", tree, "HEAD");
  assert.equal(existsSync(path.join(tree, "core/scripts")), false);
  return { tree, core };
}

const release = (tree) =>
  spawnSync(process.execPath, ["scripts/release-linux.mjs", "--attempt=a1"], {
    cwd: tree,
    encoding: "utf8",
    env,
  });

beforeEach(() => {
  temp = mkdtempSync(path.join(tmpdir(), "release-entry-"));
});

afterEach(() => {
  rmSync(temp, { recursive: true, force: true });
});

test("a release from a fresh worktree gets core first and leaves the tree clean", () => {
  const { tree } = freshTree();
  const result = release(tree);
  assert.equal(result.status, 0, result.stderr);
  assert.deepEqual(JSON.parse(result.stdout), {
    args: ["--attempt=a1"],
    repo: "1ma-ai/1ma-business",
  });
  assert.equal(git(tree, "status", "--porcelain", "--untracked-files=all"), "");
  assert.match(git(tree, "submodule", "status"), /^[0-9a-f]{40} core/);
});

test("a core that cannot be fetched ends the release with the reason", () => {
  const { tree, core } = freshTree();
  rmSync(core, { recursive: true, force: true });
  const result = release(tree);
  assert.equal(result.status, 12);
  assert.match(result.stderr, /core cannot be fetched/);
  assert.equal(result.stdout, "");
});
