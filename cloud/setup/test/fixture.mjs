// Loaded only in the isolated Actions network namespace. Telegram is a fake
// transport. Model traffic still crosses a real HTTPS connection.
import { appendFileSync, readFileSync } from "node:fs";
import { createServer } from "node:https";
import { setTimeout as sleep } from "node:timers/promises";

const base = "/var/lib/1ma-proxy/";
const fetchReal = globalThis.fetch;
globalThis.fetch = async (url, options) => {
  if (url === "https://api.telegram.org/bot42:fixture/sendMessage") {
    appendFileSync(base + "sent", options.body + "\n");
    return Response.json({ ok: true });
  }
  return fetchReal(url, options);
};
const read = (name) => readFileSync("/opt/" + name);
createServer({ cert: read("cert.pem"), key: read("key.pem") }, async (req, res) => {
  let body = "";
  for await (const data of req) body += data;
  const input = JSON.parse(body);
  if (
    req.url !== "/v1/chat/completions" ||
    req.headers.authorization !== "Bearer fixture-vendor-never-disclose" ||
    input.model !== "fixture" ||
    !input.stream ||
    !input.stream_options?.include_usage
  ) {
    res.writeHead(401);
    res.end(req.headers.authorization);
    return;
  }
  appendFileSync(base + "calls", "call\n");
  if (body.includes("fixture-vendor-never-disclose")) throw Error("Credential reached model input");
  // OpenCode names a new chat in the background. A slow name keeps the budget's only
  // reservation open while the chat itself asks, so the gateway has to refuse one.
  if (body.includes("FIRST_TURN") && !input.tools) await sleep(1000);
  const tool = input.messages.find((m) => m.role === "tool" && m.tool_call_id === "call_read");
  const readWorkspace =
    body.includes("FIRST_TURN") && !tool && input.tools?.some((t) => t.function.name === "read");
  if (tool) appendFileSync(base + "tool", "read\n");
  const follow = body.includes("SECOND_TURN");
  const content = follow
    ? body.includes("FIRST_ANSWER")
      ? "RESUMED_ANSWER"
      : "NO_HISTORY"
    : "FIRST_ANSWER";
  res.setHeader("content-type", "text/event-stream");
  res.end(
    "data: " +
      JSON.stringify({
        id: "chatcmpl-fixture",
        object: "chat.completion.chunk",
        model: "fixture",
        choices: [
          readWorkspace
            ? {
                index: 0,
                delta: {
                  role: "assistant",
                  content: null,
                  tool_calls: [
                    {
                      index: 0,
                      id: "call_read",
                      type: "function",
                      function: {
                        name: "read",
                        arguments: JSON.stringify({ filePath: "/workspace" }),
                      },
                    },
                  ],
                },
                finish_reason: "tool_calls",
              }
            : { index: 0, delta: { role: "assistant", content }, finish_reason: "stop" },
        ],
        usage: { prompt_tokens: 12, completion_tokens: 1, total_tokens: 13 },
      }) +
      "\n\ndata: [DONE]\n\n",
  );
}).listen(18444, "127.0.0.1");
