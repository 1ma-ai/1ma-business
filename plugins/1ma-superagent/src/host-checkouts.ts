import { execFile } from "node:child_process";
import { lstat, opendir, realpath } from "node:fs/promises";
import { isAbsolute, join, relative, resolve, sep } from "node:path";
import { promisify } from "node:util";
import type { Checkout } from "./host-contract.js";

const run = promisify(execFile);
const MAX_ENTRIES = 128;

function contains(root: string, path: string): boolean {
  const offset = relative(root, path);
  return offset !== ".." && !offset.startsWith(".." + sep) && !isAbsolute(offset);
}

// The checkout may be anywhere on this machine; its Git directory must be the environment's or the
// project's own. `projectPaths`: the project's folders here, where its worktrees keep theirs.
export async function inspectCheckout(
  environmentPath: string,
  checkout: string,
  signal: AbortSignal,
  projectPaths: readonly string[] = [],
): Promise<Checkout | null> {
  try {
    if (!isAbsolute(environmentPath)) return null;
    const root = await realpath(environmentPath);
    const cwd = await realpath(resolve(environmentPath, checkout));
    // Avoid Git discovering a repository above the supplied folder.
    await lstat(join(cwd, ".git"));
    const git = async (...args: string[]) =>
      (
        await run("git", args, {
          cwd,
          signal,
          timeout: 3000,
          maxBuffer: 8192,
          env: {
            PATH: process.env.PATH,
            SystemRoot: process.env.SystemRoot,
            GIT_TERMINAL_PROMPT: "0",
          },
        })
      ).stdout.replace(/\n$/, "");
    if ((await realpath(await git("rev-parse", "--show-toplevel"))) !== cwd) return null;
    const places = [root];
    for (const path of projectPaths) {
      const place = isAbsolute(path) ? await realpath(path).catch(() => null) : null;
      if (place !== null) places.push(place);
    }
    const known = (path: string) => places.some((place) => contains(place, path));
    if (!known(await realpath(await git("rev-parse", "--absolute-git-dir")))) return null;
    const commonDir = await realpath(
      await git("rev-parse", "--path-format=absolute", "--git-common-dir"),
    );
    if (!known(commonDir)) return null;
    const origin = await git("remote", "get-url", "origin");
    const ref = await git("symbolic-ref", "--quiet", "HEAD").catch(() => null);
    const head = await git("rev-parse", "--quiet", "--verify", "HEAD^{commit}").catch(() => null);
    return {
      origin,
      branch: ref?.startsWith("refs/heads/") ? ref.slice("refs/heads/".length) : null,
      head,
    };
  } catch {
    return null;
  }
}

export async function checkoutOrigins(
  environmentPath: string,
  signal: AbortSignal,
): Promise<string[]> {
  if (!isAbsolute(environmentPath)) return [];
  const origins = new Set<string>();
  const collect = async (checkout: string) => {
    const found = await inspectCheckout(environmentPath, checkout, signal);
    if (found) origins.add(found.origin);
  };
  await collect(".");
  const dir = await opendir(environmentPath);
  let entries = 0;
  for await (const entry of dir) {
    signal.throwIfAborted();
    if (++entries > MAX_ENTRIES) break;
    if (entry.isDirectory() || entry.isSymbolicLink()) await collect(entry.name);
  }
  return [...origins];
}
