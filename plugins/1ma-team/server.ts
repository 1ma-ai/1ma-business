import { Readable } from "node:stream";
import type { BbPluginApi } from "@get-bb/plugin-sdk";
import type { z } from "zod";
import { agent } from "./strings.js";
import { filesCommands } from "./src/commands.js";
import {
  filesRpc,
  type Checked,
  type Deleted,
  type listSchema,
  type Saved,
} from "./src/contract.js";
import { LIMIT, operation } from "./src/limits.js";
import { keep, Refused, Service } from "./src/service.js";

const PANELS = "sidebar.visiblePluginPanels";
// What bb shows before the person has chosen anything.
const FIRST_PANELS = ["__bb__/new-thread", "__bb__/search-threads"];

/** A refusal is an answer; anything else is a fault and goes to the log. */
async function answered<T>(work: Promise<T>): Promise<T | { code: string }> {
  try {
    return await work;
  } catch (error) {
    if (error instanceof Refused) return { code: error.code, ...error.facts };
    throw error;
  }
}

export function connect(bb: BbPluginApi, socket: string) {
  const service = new Service(socket);

  bb.rpc.register(filesRpc, {
    list: (input) => answered(service.ask<z.infer<typeof listSchema>>("GET", "/list", input)),
    check: ({ files }) =>
      answered(service.ask<{ files: Checked[] }>("POST", "/check", {}, JSON.stringify(files))),
    createFolder: ({ path }) =>
      answered(service.ask<object>("POST", "/folder", { path, op: operation() })),
    remove: ({ path }) =>
      answered(service.ask<{ item: string }>("DELETE", "/item", { path, op: operation() })),
    trash: (input) =>
      answered(service.ask<{ items: Deleted[]; next: string | null }>("GET", "/trash", input)),
    untrash: (input) =>
      answered(service.ask<{ path: string }>("POST", "/untrash", { ...input, op: operation() })),
    move: (input) => answered(service.ask<Checked>("POST", "/move", { ...input, op: operation() })),
    versions: (input) => answered(service.ask<{ versions: Saved[] }>("GET", "/versions", input)),
    restore: (input) =>
      answered(service.ask<{ version: string }>("POST", "/restore", { ...input, op: operation() })),
  });

  // The bytes come as they are, under the JSON header bb asks of its own page (README.md).
  bb.http.route("PUT", "/file", async ({ req }) => {
    const { path, from, op } = req.query();
    const body = req.raw.body;
    const result = await answered(
      keep(body ? Readable.fromWeb(body as never) : Readable.from([]), LIMIT).then((bytes) =>
        service.ask<{ version: string }>("PUT", "/file", { path, from, op }, bytes),
      ),
    );
    return Response.json(result, { status: "code" in result ? 409 : 200 });
  });

  bb.http.route("GET", "/file", async ({ req }) => {
    const path = req.query("path") ?? "";
    const result = await answered(service.get(path));
    if ("code" in result) return Response.json(result, { status: 409 });
    const name = encodeURIComponent(path.split("/").at(-1) ?? "").replace(
      /['()*]/g,
      (sign) => `%${sign.charCodeAt(0).toString(16)}`,
    );
    const bytes = Readable.toWeb(result.file.createReadStream({ start: 0 }));
    return new Response(bytes as ReadableStream, {
      headers: {
        "content-type": "application/octet-stream",
        "content-length": String(result.size),
        "content-disposition": `attachment; filename*=UTF-8''${name}`,
        "x-content-type-options": "nosniff",
        "cache-control": "no-store",
      },
    });
  });

  bb.cli.register(filesCommands(service));
  bb.agents.contributeInstructions(() => agent.instruction);

  // Once: a person who hides the entry keeps it hidden.
  bb.onInstall(async () => {
    const { preferences } = await bb.sdk.system.uiPreferences.list();
    const now = preferences[PANELS];
    if (!now) return;
    await bb.sdk.system.uiPreferences.set({
      key: PANELS,
      value: [...((now.value as string[] | null) ?? FIRST_PANELS), "1ma-team/files"],
      expectedRevision: now.revision,
    });
  });
}

export default function plugin(bb: BbPluginApi) {
  connect(bb, "/run/1ma-team/sock");
}
