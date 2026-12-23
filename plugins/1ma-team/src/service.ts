import { mkdtemp, open, rm, type FileHandle } from "node:fs/promises";
import { request, type IncomingMessage } from "node:http";
import { tmpdir } from "node:os";
import path from "node:path";
import { pipeline } from "node:stream/promises";

/** The service said no, or there was no answer ("unavailable"). */
export class Refused extends Error {
  constructor(
    readonly code: string,
    readonly facts: Record<string, unknown> = {},
  ) {
    super(code);
  }
}

export interface Bytes {
  file: FileHandle;
  size: number;
}
type Query = Record<string, string | null | undefined>;
type Body = Bytes | string;

/**
 * Keeps bytes in a file that has no name any more, so nothing is left after a crash. The service
 * gives a request one minute; a slow connection to the browser must not count against it.
 */
export async function keep(source: AsyncIterable<Uint8Array>, limit = Infinity): Promise<Bytes> {
  const folder = await mkdtemp(path.join(tmpdir(), "company-files-"));
  const file = await open(path.join(folder, "bytes"), "wx+", 0o600).finally(() =>
    rm(folder, { recursive: true }),
  );
  let size = 0;
  try {
    for await (const piece of source) {
      size += piece.length;
      if (size > limit) throw new Refused("size");
      await file.writeFile(piece);
    }
    return { file, size };
  } catch (error) {
    await file.close();
    throw error;
  }
}

export class Service {
  constructor(private readonly socket: string) {}

  /** The answer's bytes; every refusal and every failure is thrown. Closes a given file. */
  async send(method: string, route: string, query: Query = {}, body?: Body) {
    const given = Object.entries(query).filter((entry): entry is [string, string] => !!entry[1]);
    const size = typeof body === "string" ? Buffer.byteLength(body) : (body?.size ?? 0);
    let answer: IncomingMessage;
    try {
      answer = await new Promise<IncomingMessage>((resolve, reject) => {
        const call = request({
          socketPath: this.socket,
          method,
          path: `${route}?${new URLSearchParams(given)}`,
          headers: { "content-length": size },
        });
        call.on("response", resolve).on("error", reject);
        if (typeof body === "object")
          pipeline(body.file.createReadStream({ start: 0 }), call).catch(reject);
        else call.end(body);
      });
    } catch {
      throw new Refused("unavailable");
    }
    if (answer.statusCode === 200) return answer;
    const { code, ...facts } = await read<{ code: string }>(answer);
    throw new Refused(code, facts);
  }

  async ask<T>(method: string, route: string, query?: Query, body?: Body) {
    return read<T>(await this.send(method, route, query, body));
  }

  async get(file: string) {
    const answer = await this.send("GET", "/file", { path: file });
    try {
      return { ...(await keep(answer)), version: String(answer.headers["version"]) };
    } catch {
      throw new Refused("unavailable");
    }
  }
}

async function read<T>(answer: IncomingMessage): Promise<T> {
  try {
    const pieces: Buffer[] = [];
    for await (const piece of answer) pieces.push(piece as Buffer);
    return JSON.parse(Buffer.concat(pieces).toString()) as T;
  } catch {
    throw new Refused("unavailable");
  }
}
