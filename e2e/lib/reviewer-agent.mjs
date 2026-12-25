#!/usr/bin/env node
// A reviewer that finds nothing: core's stub agent, told with each prompt to give that verdict.
// It waits a little first, as a real reviewer's first call never comes in the same instant.
import { spawn } from "node:child_process";
import path from "node:path";
import { createInterface } from "node:readline";

const VERDICT = '[stub:wait 2] [stub:call sa_review_verdict {"blockers":[]}]';
const stub = path.resolve(import.meta.dirname, "../../core/e2e/lib/stub-acp-agent.mjs");
const child = spawn(process.execPath, [stub], { stdio: ["pipe", "inherit", "inherit"] });

function told(line) {
  try {
    const message = JSON.parse(line);
    if (message.method !== "session/prompt") return line;
    message.params.prompt.push({ type: "text", text: VERDICT });
    return JSON.stringify(message);
  } catch {
    return line;
  }
}

const lines = createInterface({ input: process.stdin, terminal: false });
lines.on("line", (line) => child.stdin.write(`${told(line)}\n`));
lines.on("close", () => child.stdin.end());
child.on("exit", (code) => process.exit(code ?? 1));
