import { mkdtempSync, readdirSync, readFileSync, renameSync, rmSync, writeFileSync } from "node:fs";
import { createServer, type IncomingMessage } from "node:http";
import { tmpdir } from "node:os";
import path from "node:path";
import { Readable } from "node:stream";
import { createFakePluginHost } from "@get-bb/plugin-sdk/testing";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { connect } from "./server.js";
import { Service } from "./src/service.js";
import { refusal } from "./strings.js";

type Answer = { status?: number; json?: unknown; bytes?: Buffer; version?: string; cut?: boolean };
interface Asked {
  call: string;
  query: Record<string, string>;
  body: Buffer;
}

let folder: string;
let asked: Asked[];
let answer: (asked: Asked) => Answer;
let stop: () => Promise<void>;
let host: ReturnType<typeof createFakePluginHost>;
let preferences: Record<string, { revision: number; value: unknown }>;
let set: unknown[];

const read = async (from: IncomingMessage) => {
  const pieces: Buffer[] = [];
  for await (const piece of from) pieces.push(piece as Buffer);
  return Buffer.concat(pieces);
};

beforeEach(async () => {
  folder = mkdtempSync(path.join(tmpdir(), "1ma-team-"));
  asked = [];
  answer = () => ({ json: {} });
  // Speaks as cloud/team/team.py does; the two meet for real in cloud/team/test/page.mjs.
  const service = createServer(async (call, reply) => {
    const url = new URL(call.url!, "http://service");
    const now = {
      call: `${call.method} ${url.pathname}`,
      query: Object.fromEntries(url.searchParams),
      body: await read(call),
    };
    asked.push(now);
    const { status = 200, json, bytes, version = "", cut } = answer(now);
    const body = bytes ?? Buffer.from(JSON.stringify(json));
    reply.writeHead(status, { "content-length": body.length + (cut ? 1 : 0), version });
    reply.write(body, () => (cut ? reply.destroy() : reply.end()));
  });
  await new Promise<void>((done) => service.listen(path.join(folder, "sock"), done));
  stop = () => new Promise((done) => service.close(() => done()));
  preferences = { "sidebar.visiblePluginPanels": { revision: 4, value: null } };
  set = [];
  host = createFakePluginHost({
    pluginId: "1ma-team",
    sdk: {
      system: {
        uiPreferences: {
          list: async () => ({ preferences }),
          set: async (input: unknown) => void set.push(input),
        },
      },
    } as never,
  });
  connect(host.bb, path.join(folder, "sock"));
});

afterEach(async () => {
  await host.harness.lifecycle.dispose();
  await stop();
  rmSync(folder, { recursive: true });
});

const run = (...argv: string[]) =>
  host.harness.behavior.runCli(argv, { cwd: folder, threadId: "thr_1" } as never);
const said = (result: { stdout?: string; stderr?: string }) =>
  `${result.stdout ?? ""}${result.stderr ?? ""}`;

describe("the page's calls", () => {
  it("passes a refusal on with its facts", async () => {
    answer = () => ({ status: 409, json: { code: "missing" } });
    const { behavior } = host.harness;
    expect(await behavior.callRpc("list", { path: "A", after: null })).toEqual({ code: "missing" });
    expect(asked[0]).toMatchObject({ call: "GET /list", query: { path: "A" } });
  });

  it("tells the page how far the text of a document is", async () => {
    const row = { name: "a.pdf", folder: false, version: "1", size: 1, time: "", who: null };
    const list = { items: [{ ...row, text: "unreadable" }], next: null };
    answer = () => ({ json: list });
    expect(await host.harness.behavior.callRpc("list", { path: "", after: null })).toEqual(list);
  });

  it("answers unavailable when the service is not there", async () => {
    await stop();
    stop = async () => {};
    expect(await host.harness.behavior.callRpc("remove", { path: "A" })).toEqual({
      code: "unavailable",
    });
  });

  it("sends an upload's bytes unchanged, with the version it replaces", async () => {
    answer = () => ({ json: { version: "9" } });
    const bytes = Buffer.from([0, 255, 13, 10, 34, 0]);
    const reply = await host.harness.behavior.fetchHttp("PUT", "/file?path=A/b.bin&from=8&op=o1", {
      method: "PUT",
      headers: { "content-type": "application/json" },
      body: bytes,
    });
    expect([reply.status, await reply.json()]).toEqual([200, { version: "9" }]);
    expect(asked).toEqual([
      { call: "PUT /file", query: { path: "A/b.bin", from: "8", op: "o1" }, body: bytes },
    ]);
  });

  it("gives who saved in between back to the page", async () => {
    const facts = { code: "exists", version: "9", size: 1, time: "t", who: "Boris" };
    answer = () => ({ status: 409, json: facts });
    const reply = await host.harness.behavior.fetchHttp("PUT", "/file?path=a", { body: "x" });
    expect([reply.status, await reply.json()]).toEqual([409, facts]);
  });

  it("offers a download only as a file to save", async () => {
    answer = () => ({ bytes: Buffer.from("<script>"), version: "3" });
    const reply = await host.harness.behavior.fetchHttp("GET", "/file?path=A/it's (1).html");
    expect(await reply.text()).toBe("<script>");
    expect(Object.fromEntries(reply.headers)).toMatchObject({
      "content-type": "application/octet-stream",
      "content-disposition": "attachment; filename*=UTF-8''it%27s%20%281%29.html",
      "content-length": "8",
      "x-content-type-options": "nosniff",
    });
  });

  it("does not pass off half a file as the file", async () => {
    answer = () => ({ bytes: Buffer.from("half"), cut: true });
    const reply = await host.harness.behavior.fetchHttp("GET", "/file?path=a");
    expect([reply.status, await reply.json()]).toEqual([409, { code: "unavailable" }]);
  });
});

describe("the agents' command", () => {
  it("copies a file here and prints its version", async () => {
    answer = () => ({ bytes: Buffer.from("text"), version: "3" });
    const result = await run("get", "/company/A/plan.md");
    expect([result.exitCode, said(result)]).toEqual([0, "Copied to plan.md\nVersion 3"]);
    expect(asked[0]!.query).toEqual({ path: "A/plan.md" });
    expect(readFileSync(path.join(folder, "plan.md"), "utf8")).toBe("text");
  });

  it("never writes over a file that is here", async () => {
    writeFileSync(path.join(folder, "plan.md"), "mine");
    answer = () => ({ bytes: Buffer.from("text"), version: "3" });
    const result = await run("get", "plan.md");
    expect(result.exitCode).not.toBe(0);
    expect(said(result)).toContain("plan.md exists here already.");
    expect(readFileSync(path.join(folder, "plan.md"), "utf8")).toBe("mine");
  });

  it("leaves nothing here when the copy did not arrive whole", async () => {
    answer = () => ({ bytes: Buffer.from("half"), cut: true });
    const result = await run("get", "plan.md");
    expect(said(result)).toContain(refusal("unavailable"));
    expect(readdirSync(folder)).toEqual(["sock"]);
  });

  it.each([
    ["fails", true],
    ["arrives whole", false],
  ])("leaves a file that took the name alone when the copy %s", async (_, fails) => {
    const plan = path.join(folder, "plan.md");
    const bytes = async function* () {
      yield Buffer.from("half");
      // Another program saves its own file under the name while the copy runs.
      writeFileSync(path.join(folder, "theirs"), "theirs");
      renameSync(path.join(folder, "theirs"), plan);
      if (fails) throw new Error("the disk is full");
      yield Buffer.from("the rest");
    };
    const file = { createReadStream: () => Readable.from(bytes()), close: async () => {} };
    const get = vi.spyOn(Service.prototype, "get");
    get.mockResolvedValue({ file: file as never, size: 12, version: "3" });
    const result = await run("get", "plan.md").catch((error: Error) => ({
      exitCode: 1,
      stderr: error.message,
    }));
    get.mockRestore();
    expect(result.exitCode).not.toBe(0);
    expect(said(result)).toContain(fails ? "the disk is full" : "plan.md exists here already.");
    expect(readFileSync(plan, "utf8")).toBe("theirs");
    expect(readdirSync(folder)).toEqual(["plan.md", "sock"]);
  });

  it("saves over exactly the version it was given, and names the chat", async () => {
    writeFileSync(path.join(folder, "plan.md"), "new");
    answer = () => ({ json: { version: "4" } });
    const result = await run("put", "plan.md", "A/plan.md", "--from", "3");
    expect([result.exitCode, said(result)]).toEqual([0, "Saved to /company/A/plan.md\nVersion 4"]);
    expect(asked[0]).toMatchObject({
      call: "PUT /file",
      query: { path: "A/plan.md", from: "3", chat: "thr_1" },
      body: Buffer.from("new"),
    });
  });

  it("tells what to do when the file exists or has changed", async () => {
    writeFileSync(path.join(folder, "plan.md"), "new");
    answer = () => ({ status: 409, json: { code: "exists", version: "4" } });
    expect(said(await run("put", "plan.md", "plan.md"))).toContain(
      'To replace it, get it first: 1ma files get "plan.md"',
    );
    expect(asked[0]!.query).not.toHaveProperty("from");
    expect(said(await run("put", "plan.md", "plan.md", "--from", "3"))).toContain(
      "was changed or deleted since that version. Nothing was saved.",
    );
  });

  it("deletes, or says there is nothing", async () => {
    expect(said(await run("rm", "/company/A"))).toBe("/company/A moved to the trash");
    expect(asked[0]).toMatchObject({ call: "DELETE /item", query: { path: "A", chat: "thr_1" } });
    answer = () => ({ status: 409, json: { code: "missing" } });
    expect(said(await run("rm", "A"))).toContain("There is no /company/A.");
  });
});

describe("the entry in the sidebar", () => {
  it("is added to what bb shows at first", async () => {
    await host.harness.lifecycle.install();
    expect(set).toEqual([
      {
        key: "sidebar.visiblePluginPanels",
        value: ["__bb__/new-thread", "__bb__/search-threads", "1ma-team/files"],
        expectedRevision: 4,
      },
    ]);
  });

  it("is added to the person's own choice", async () => {
    preferences = { "sidebar.visiblePluginPanels": { revision: 5, value: ["x/y"] } };
    await host.harness.lifecycle.install();
    expect(set).toMatchObject([{ value: ["x/y", "1ma-team/files"], expectedRevision: 5 }]);
  });
});
