import { execFileSync } from "node:child_process";
import { mkdtempSync, readdirSync, readFileSync, renameSync, rmSync, writeFileSync } from "node:fs";
import { createServer, type IncomingMessage } from "node:http";
import { tmpdir } from "node:os";
import path from "node:path";
import { Readable } from "node:stream";
import { createFakePluginHost } from "@get-bb/plugin-sdk/testing";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { connect } from "./server.js";
import { Service } from "./src/service.js";
import { agent, refusal } from "./strings.js";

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

  const saved = { version: "2", size: 3, time: "t", who: null };
  const path = "A/x",
    item = "id",
    from = "1",
    to = "B/x",
    after = "next";
  const removed = { name: "x", folder: false, path, item, time: "t", who: null };
  it.each([
    ["remove", { path }, "DELETE /item", { item }],
    ["trash", { after }, "GET /trash", { items: [removed], next: null }],
    ["untrash", { item }, "POST /untrash", { path }],
    ["versions", { path }, "GET /versions", { versions: [saved] }],
    ["restore", { path, from, version: "0" }, "POST /restore", { version: "3" }],
    ["move", { path, to }, "POST /move", {}],
    ["move", { path, to, from }, "POST /move", { code: "exists", ...saved }],
  ] as const)("passes %s through with its facts", async (method, input, call, json) => {
    answer = () => ({ status: "code" in json ? 409 : 200, json });
    expect(await host.harness.behavior.callRpc(method, input)).toEqual(json);
    const op = call.startsWith("GET") ? {} : { op: expect.stringMatching(/^[0-9a-f]{32}$/) };
    expect(asked[0]?.call).toBe(call);
    expect(asked[0]?.query).toEqual({ ...input, ...op });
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
      "To replace it, get it first: 1ma files get plan.md",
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

describe("the agents' way back", () => {
  const refused = (code: string) => () => ({ status: 409, json: { code } });

  it("moves, with and without the version that was seen", async () => {
    expect(said(await run("mv", "/company/A/a.md", "/company/B/b.md"))).toBe(
      "/company/A/a.md is now /company/B/b.md",
    );
    expect(said(await run("mv", "A", "B", "--from", "3"))).toBe("/company/A is now /company/B");
    expect(asked[0]).toMatchObject({ call: "POST /move" });
    expect(asked.map(({ query: { op: _op, ...query } }) => query)).toEqual([
      { path: "A/a.md", to: "B/b.md", chat: "thr_1" },
      { path: "A", to: "B", from: "3", chat: "thr_1" },
    ]);
  });

  it.each([
    ["exists", "/company/A was changed since that version. Nothing was moved."],
    ["missing", "There is no /company/A."],
    ["apart", "This folder can't be moved there"],
    ["taken", refusal("taken")],
    ["full", refusal("full")],
  ])("says why nothing was moved: %s", async (code, sentence) => {
    answer = refused(code);
    const result = await run("mv", "A", "B", "--from", "3");
    expect(result.exitCode).not.toBe(0);
    expect(said(result)).toContain(sentence);
  });

  const since = "2026-12-24T10:00:00Z";
  const result = { run: 7, finished: null, left: 300, undone: 200, skipped: [] };

  it("asks until the undo is finished and prints everything that was skipped", async () => {
    const skipped = ["changed", "gone", "taken", "filled", "missing", "name"].map((code) => ({
      path: `${code}.md`,
      code,
    }));
    const answers = [result, { ...result, left: 100, undone: 400 }];
    answer = () => ({
      json: answers.shift() ?? { ...result, finished: "T2", left: 0, undone: 494, skipped },
    });
    const done = await run("undo", "--since", since);
    expect(done.exitCode).toBe(0);
    expect(said(done).split("\n")).toEqual([
      "Files and folders that are as they were: 494",
      "Not taken back: 6",
      "To take this undo back: 1ma files undo --run 7",
      "To undo what was changed after this undo ended: 1ma files undo --since T2",
      "/company/changed.md: it, or something in it, was changed later",
      "/company/gone.md: its folder was deleted",
      "/company/taken.md: another file or folder has its name now",
      "/company/filled.md: there is still something in it",
      "/company/missing.md: not open to this person, or gone",
      "/company/name.md: This name can't be used.",
    ]);
    expect(asked.map((one) => one.call)).toEqual(Array(3).fill("POST /undo"));
    expect(new Set(asked.map((one) => JSON.stringify(one.query))).size).toBe(1);
    expect(asked[0]!.query).toMatchObject({ since, chat: "thr_1" });
  });

  it("says that an undo is not finished and how it goes on", async () => {
    answer = () => (asked.length > 1 ? refused("full")() : { json: result });
    const cut = await run("undo", "--since", since);
    expect(cut.exitCode).not.toBe(0);
    expect(said(cut)).toContain(refusal("full"));
    expect(said(cut)).toContain(
      `The undo is not finished: 300 files and folders are left. Run the same command again: 1ma files undo --since ${since}`,
    );
  });

  it("says so when the first call already made a part", async () => {
    const again = `Run the same command again: 1ma files undo --since ${since}`;
    answer = () => ({ status: 409, json: { code: "full", left: 3 } });
    expect(said(await run("undo", "--since", since))).toContain(
      `${refusal("full")}\nThe undo is not finished: 3 files and folders are left. ${again}`,
    );
    // Its answer is lost: how much is left is not known.
    answer = () => ({ json: result, cut: true });
    expect(said(await run("undo", "--since", since))).toContain(
      `${refusal("unavailable")}\nA part of the undo may be done. ${again}`,
    );
    // Refused before anything was done.
    answer = refused("full");
    expect(said(await run("undo", "--since", since))).not.toContain("Run the same command");
  });

  it("prints a long list in parts, each path once", async () => {
    const skipped = Array.from({ length: 1000 }, (_, at) => ({ path: `${at}.md`, code: "gone" }));
    answer = () => ({ json: { ...result, finished: "T2", left: 0, skipped } });
    const seen: string[] = [];
    let args: string[] | undefined = ["--run", "6"];
    while (args) {
      const first = args[0] === "--run";
      const lines = said(await run("undo", ...args)).split("\n");
      expect(lines.length).toBeLessThanOrEqual(205);
      expect(lines[1]).toBe("Not taken back: 1000");
      expect(lines[2]).toBe("To take this undo back: 1ma files undo --run 7");
      expect(lines.some((line) => line.includes("--since"))).toBe(first);
      seen.push(...lines.filter((line) => line.startsWith("/company/")));
      const next = /^(\d+) more are not shown: 1ma files undo (.+)$/.exec(lines.at(-1)!);
      if (next) expect(Number(next[1])).toBe(1000 - seen.length);
      args = next?.[2]!.split(" ");
    }
    // The pages after the first only read.
    expect(asked.map(({ call }) => call)).toEqual(["POST /undo", ...Array(4).fill("GET /undo")]);
    expect(asked[0]!.query).toMatchObject({ run: "6" });
    expect(asked[1]!.query).toEqual({ run: "7" });
    expect(seen.map((line) => line.split(":")[0])).toEqual(
      skipped.map((one) => `/company/${one.path}`),
    );
  });

  it("prints commands whose arguments a shell gives back unchanged", async () => {
    const words = (result: { stdout?: string; stderr?: string }) => {
      const command = /1ma files (.*)\n?$/.exec(said(result))![1];
      const back = execFileSync("sh", ["-c", `printf '%s\\n' ${command}`]).toString();
      return back.trimEnd().split("\n");
    };
    const spaced = "2026-12-24 10:00:00+00:00";
    answer = () => ({ status: 409, json: { code: "full", left: 3 } });
    expect(words(await run("undo", "--since", spaced))).toEqual(["undo", "--since", spaced]);
    const name = "A b/$HOME `id` $(id) it's.md";
    answer = refused("exists");
    writeFileSync(path.join(folder, "copy.md"), "x");
    expect(words(await run("put", "copy.md", name))).toEqual(["get", name]);
  });

  it("needs a moment or a number, and says when there is nothing to take back", async () => {
    expect((await run("undo")).exitCode).not.toBe(0);
    for (const more of [
      ["--run", "7"],
      ["--skipped", "7"],
      ["--page", "2"],
    ])
      expect((await run("undo", "--since", since, ...more)).exitCode).not.toBe(0);
    expect(asked).toEqual([]);
    answer = refused("time");
    expect(said(await run("undo", "--since", "10:00"))).toContain("with its time zone");
    answer = refused("run");
    expect(said(await run("undo", "--run", "8"))).toContain("no finished undo with this number");
    answer = () => ({ json: { ...result, finished: "T2", left: 0, undone: 0 } });
    expect(said(await run("undo", "--since", since))).toBe(
      "Nothing was changed since then.\n" +
        "To undo what was changed after this undo ended: 1ma files undo --since T2",
    );
  });

  it("shows an undo again without a change, also one that is not finished", async () => {
    answer = () => ({ json: result });
    expect(said(await run("undo", "--skipped", "7")).split("\n")).toEqual([
      "The undo is not finished: 300 files and folders are left.",
      "Files and folders that are as they were: 200",
      "Not taken back: 0",
    ]);
    answer = refused("run");
    expect(said(await run("undo", "--skipped", "8"))).toContain("no undo with this number");
    expect(asked.map(({ call, query }) => [call, query])).toEqual([
      ["GET /undo", { run: "7" }],
      ["GET /undo", { run: "8" }],
    ]);
  });

  it("is in the agents' instruction", () => {
    expect(agent.instruction).toContain("only selected people can open restricted folders");
    expect(agent.put).toBe("Save a file to the company folder");
    for (const command of ["mv", "undo --since"])
      expect(agent.instruction).toContain(`1ma files ${command}`);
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
