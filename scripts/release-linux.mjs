import { spawnSync } from "node:child_process";
import { existsSync } from "node:fs";
import { homedir } from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const source = fileURLToPath(new URL("..", import.meta.url));

// The release service starts this file from a fresh worktree, which has no submodule yet.
if (!existsSync(path.join(source, "core/scripts/release-linux.mjs"))) {
  const fetched = spawnSync("git", ["-C", source, "submodule", "update", "--quiet", "--init"], {
    encoding: "utf8",
  });
  if (fetched.status !== 0) {
    console.error(`core cannot be fetched: ${fetched.error?.message ?? fetched.stderr.trim()}`);
    process.exit(12);
  }
}

// The release of core with this repository's plugins, in a worktree of its own.
process.env.ONEMA_RELEASE_SOURCE = source;
process.env.ONEMA_REPO = "1ma-ai/1ma-business";
process.env.ONEMA_RELEASE_WORKTREE ??= path.join(homedir(), ".local/share/1ma/release-business");
await import("../core/scripts/release-linux.mjs");
