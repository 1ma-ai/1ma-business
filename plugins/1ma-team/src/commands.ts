import { constants } from "node:fs";
import { link, lstat, open, rm } from "node:fs/promises";
import path from "node:path";
import { cliCommand, defineCli, PluginCliError, type PluginCliContext } from "@get-bb/plugin-sdk";
import { agent, command, refusal } from "../strings.js";
import { LIMIT, operation } from "./limits.js";
import { Refused, type Service } from "./service.js";

/** An answer of `/undo`. `run` and `finished` are for the next undo: of this one, of later changes. */
export interface Undone {
  run: number;
  finished: string | null;
  left: number;
  undone: number;
  skipped: { path: string; code: string }[];
}

const target = { name: "path", description: agent.path, required: true } as const;
const COUNTED = { min: 1, max: Number.MAX_SAFE_INTEGER } as const;
const inside = (given: string) => given.replace(/^\/company\//, "");

function here(ctx: PluginCliContext, name: string) {
  if (!ctx.cwd) throw new PluginCliError(agent.noFolder, { code: "no_folder" });
  return path.resolve(ctx.cwd, name);
}

/** Turns a refusal into the sentence an agent can act on. */
async function told<T>(work: Promise<T>, own: Record<string, string>): Promise<T> {
  try {
    return await work;
  } catch (error) {
    if (!(error instanceof Refused)) throw error;
    throw new PluginCliError(own[error.code] ?? refusal(error.code), { code: error.code });
  }
}

export const filesCommands = (service: Service) =>
  defineCli({
    name: "files",
    summary: agent.summary,
    commands: {
      get: cliCommand({
        summary: agent.get,
        positionals: [target],
        async run({ positionals }, ctx) {
          const from = inside(positionals.path);
          const name = path.basename(from);
          const to = here(ctx, name);
          const { file, version } = await told(service.get(from), {
            missing: agent.missing(from),
          });
          const inTheWay = () => new PluginCliError(agent.inTheWay(name), { code: "in_the_way" });
          try {
            if (await lstat(to).catch(() => null)) throw inTheWay();
            // Under a name of its own until it is whole: another program may take `to` meanwhile.
            const own = here(ctx, `.company-file-${operation()}`);
            const copy = await open(own, "wx");
            try {
              await copy
                .writeFile(file.createReadStream({ start: 0, autoClose: false }))
                .finally(() => copy.close());
              // Refuses a name that exists; a rename would write over it.
              await link(own, to).catch((error: NodeJS.ErrnoException) => {
                throw error.code === "EEXIST" ? inTheWay() : error;
              });
            } finally {
              await rm(own, { force: true });
            }
          } finally {
            await file.close();
          }
          return { exitCode: 0, stdout: agent.got(name, version) };
        },
      }),
      put: cliCommand({
        summary: agent.put,
        positionals: [{ name: "copy", description: agent.copy, required: true }, target],
        options: { from: { type: "string", description: agent.from } },
        async run({ positionals, options }, ctx) {
          const to = inside(positionals.path);
          const file = await open(
            here(ctx, positionals.copy),
            constants.O_RDONLY | constants.O_NONBLOCK,
          ).catch(() => null);
          const facts = await file?.stat();
          if (!file || !facts?.isFile()) {
            await file?.close();
            throw new PluginCliError(agent.noCopy(positionals.copy), { code: "no_copy" });
          }
          if (facts.size > LIMIT) {
            await file.close();
            throw new PluginCliError(refusal("size"), { code: "size" });
          }
          // Never looked up here: without a version only a new file is saved.
          const stale = options.from ? agent.stale(to) : agent.getFirst(to);
          const { version } = await told(
            service.ask<{ version: string }>(
              "PUT",
              "/file",
              { path: to, from: options.from, op: operation(), chat: ctx.threadId },
              { file, size: facts.size },
            ),
            { exists: stale, missing: stale },
          );
          return { exitCode: 0, stdout: agent.put_(to, version) };
        },
      }),
      rm: cliCommand({
        summary: agent.rm,
        positionals: [target],
        async run({ positionals }, ctx) {
          const from = inside(positionals.path);
          await told(
            service.ask("DELETE", "/item", { path: from, op: operation(), chat: ctx.threadId }),
            { missing: agent.missing(from) },
          );
          return { exitCode: 0, stdout: agent.removed(from) };
        },
      }),
      mv: cliCommand({
        summary: agent.mv,
        positionals: [target, { name: "new-path", description: agent.newPath, required: true }],
        options: { from: { type: "string", description: agent.fromSeen } },
        async run({ positionals, options }, ctx) {
          const from = inside(positionals.path);
          const to = inside(positionals["new-path"]);
          await told(
            service.ask("POST", "/move", {
              path: from,
              to,
              from: options.from,
              op: operation(),
              chat: ctx.threadId,
            }),
            { missing: agent.missing(from), exists: agent.notMoved(from) },
          );
          return { exitCode: 0, stdout: agent.moved(from, to) };
        },
      }),
      undo: cliCommand({
        summary: agent.undo,
        options: {
          since: { type: "string", description: agent.since },
          run: { type: "integer", description: agent.run, placeholder: "number", ...COUNTED },
          skipped: {
            type: "integer",
            description: agent.skipped,
            placeholder: "number",
            ...COUNTED,
          },
          page: { type: "integer", description: agent.page, placeholder: "number", ...COUNTED },
        },
        constraints: [
          { kind: "exactly-one", options: ["since", "run", "skipped"] },
          { kind: "requires", option: "page", needs: ["skipped"] },
        ],
        async run({ options: { since, run, skipped, page } }, ctx) {
          if (skipped) {
            const shown = await told(
              service.ask<Undone>("GET", "/undo", { run: skipped.toString() }),
              { run: agent.noUndo },
            );
            return { exitCode: 0, stdout: agent.undone(shown, page ?? 1) };
          }
          const given = run ? ["--run", run] : ["--since", since!];
          const query = { since, run: run?.toString(), op: operation(), chat: ctx.threadId };
          let done: Undone | undefined;
          // Each call makes a stretch of the changes; the same call goes on with the rest.
          while (!done?.finished) {
            try {
              done = await service.ask<Undone>("POST", "/undo", query);
            } catch (error) {
              if (!(error instanceof Refused)) throw error;
              const { code, facts } = error;
              const why = { time: agent.noTime, run: agent.noRun }[code] ?? refusal(code);
              const lost = code === "unavailable";
              const left = lost ? undefined : ((facts.left as number | undefined) ?? done?.left);
              throw new PluginCliError(
                lost || left !== undefined
                  ? agent.unfinished(why, left, command("undo", ...given))
                  : why,
                { code },
              );
            }
          }
          return { exitCode: 0, stdout: agent.undone(done) };
        },
      }),
    },
  });
