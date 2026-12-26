import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { after, it } from "node:test";

const directory = mkdtempSync(path.join(tmpdir(), "reviewer-agent-"));
after(() => rmSync(directory, { recursive: true, force: true }));

it("adds the verdict call to a prompt, passes everything else on and ends with its input", async () => {
  const log = path.join(directory, "stub.log");
  const child = spawn(process.execPath, [path.resolve(import.meta.dirname, "reviewer-agent.mjs")], {
    env: { ...process.env, E2E_STUB_LOG: log },
  });
  let output = "";
  child.stdout.on("data", (chunk) => (output += chunk));
  const answered = new Promise((resolve) =>
    child.stdout.on("data", () => {
      if (output.includes("end_turn")) resolve();
    }),
  );
  const closed = new Promise((resolve) => child.on("close", resolve));
  const send = (message) =>
    child.stdin.write(`${JSON.stringify({ jsonrpc: "2.0", ...message })}\n`);
  send({ id: 1, method: "session/new", params: { mcpServers: [] } });
  const prompt = [{ type: "text", text: "Review #1" }];
  send({ id: 2, method: "session/prompt", params: { sessionId: "one", prompt } });
  await answered;
  child.stdin.end();
  assert.equal(await closed, 0);
  assert.match(output, /"id":1,"result":\{"sessionId"/);
  // Without tools the stub says so, and only when it was told to call one.
  assert.match(output, /no tools/);
  const entries = readFileSync(log, "utf8")
    .trim()
    .split("\n")
    .map((line) => JSON.parse(line));
  const { parts } = entries.find((entry) => entry.kind === "prompt");
  assert.equal(parts[0], "Review #1");
  assert.match(parts[1], /\[stub:call sa_review_verdict \{"blockers":\[\]\}\]$/);
});
