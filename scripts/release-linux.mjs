import { homedir } from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

// The release of core with this repository's plugins, in a worktree of its own.
process.env.ONEMA_RELEASE_SOURCE = fileURLToPath(new URL("..", import.meta.url));
process.env.ONEMA_REPO = "1ma-ai/1ma-business";
process.env.ONEMA_RELEASE_WORKTREE ??= path.join(homedir(), ".local/share/1ma/release-business");
await import("../core/scripts/release-linux.mjs");
