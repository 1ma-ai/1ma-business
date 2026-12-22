import type { BbPluginApi } from "@get-bb/plugin-sdk";
import { z } from "zod";
import { strings } from "./strings.js";
import { randomBytes } from "node:crypto";
import {
  closeSync,
  constants,
  fstatSync,
  mkdirSync,
  mkdtempSync,
  rmSync,
  openSync,
  readFileSync,
  unlinkSync,
  writeFileSync,
} from "node:fs";
import { join } from "node:path";

export function prepare(directory: string, purpose: "token" | "connector" | "ai" = "token") {
  const ticket = randomBytes(16).toString("hex");
  const dir = join(directory, purpose + "-forms");
  mkdirSync(dir, { recursive: true, mode: 0o700 });
  const path = join(dir, ticket);
  writeFileSync(path, "", { mode: 0o600, flag: "wx" });
  return { ticket, file: path + ".env" };
}

function consume(directory: string, ticket: string, purpose: "token" | "connector" | "ai") {
  if (!/^[a-f0-9]{32}$/.test(ticket)) throw Error();
  const path = join(directory, purpose + "-forms", ticket);
  const file = path + ".env";
  const fd = openSync(file, constants.O_RDONLY | constants.O_NOFOLLOW | constants.O_NONBLOCK);
  try {
    unlinkSync(file);
    unlinkSync(path);
    const info = fstatSync(fd);
    if (!info.isFile() || info.size > (purpose === "token" ? 1024 : 4096) || info.nlink !== 0)
      throw Error();
    return readFileSync(fd, "utf8");
  } finally {
    closeSync(fd);
  }
}

export function take(directory: string, ticket: string) {
  const match = /^TELEGRAM_BOT_TOKEN=(['"])(\d{5,15}:[A-Za-z0-9_-]{30,64})\1(?:\r?\n)?$/u.exec(
    consume(directory, ticket, "token"),
  );
  if (!match) throw Error();
  return match[2]!;
}
export function connectorForm(directory: string, ticket: string, kind: "email" | "webhook") {
  const content = consume(directory, ticket, "connector");
  const names = new Set(
    kind === "email"
      ? ["SMTP_HOST", "SMTP_FROM", "SMTP_USER", "SMTP_PASSWORD"]
      : ["WEBHOOK_URL", "WEBHOOK_TOKEN"],
  );
  for (const line of content.replace(/\r?\n$/u, "").split(/\r?\n/u)) {
    const index = line.indexOf("=");
    if (index < 1 || !names.delete(line.slice(0, index))) throw Error();
  }
  if (names.size) throw Error();
  return content;
}

export async function aiKey(
  bb: BbPluginApi,
  threadId: string,
  company: string,
  signal?: AbortSignal,
) {
  const { host } = z
    .object({ host: z.object({ id: z.string().min(1) }) })
    .parse(await bb.sdk.threads.get({ threadId, include: "host" }));
  // Secrets writes a dotenv file on the selected host. Prove it shares this
  // private RAM directory before asking for a value.
  const directory = mkdtempSync("/dev/shm/1ma-cloud-");
  try {
    const { ticket, file } = prepare(directory, "ai");
    const path = file.slice(0, -4);
    const nonce = randomBytes(16).toString("hex");
    writeFileSync(path, nonce);
    const marker = await bb.sdk.files.read({ hostId: host.id, path });
    if (marker.content !== nonce) throw Error();
    await bb.sdk.plugins.callRpc({
      pluginId: "secrets",
      method: "request",
      signal,
      input: {
        threadId,
        host: host.id,
        names: ["AI_KEY"],
        writeEnv: file,
        purpose: strings.aiPurpose(company),
        describe: { AI_KEY: strings.aiDescription },
      },
      outputSchema: z.object({ path: z.literal(file) }),
    });
    const text = consume(directory, ticket, "ai");
    const match = /^AI_KEY=(['"])([!-~]{12,512})\1(?:\r?\n)?$/u.exec(text);
    if (!match) throw Error();
    return match[2]!;
  } finally {
    rmSync(directory, { recursive: true, force: true });
  }
}
