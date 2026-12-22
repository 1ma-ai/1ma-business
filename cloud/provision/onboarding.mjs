import { mediaReply, mediaTurns, tableTurn } from "../bundle/media-smoke.mjs";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { createHmac } from "node:crypto";
import { once } from "node:events";
import { readFileSync } from "node:fs";
import { createServer, request } from "node:https";
import { setTimeout as sleep } from "node:timers/promises";
import {
  BOT_TOKEN,
  BOT_USER,
  fakeTelegram,
  TELEGRAM_API_BASE,
} from "../../core/e2e/bots/telegram.mjs";

const key = "fixture-vendor-never-disclose";
const phone = "+10000000000";
const cert = () => readFileSync("/opt/cert.pem");
export const telegramRequest = (url, init) =>
  fetch(url.replace("https://api.telegram.org/", TELEGRAM_API_BASE + "/"), init);

export function clean(value) {
  const serialized = JSON.stringify(value);
  for (const secret of [key, BOT_TOKEN, phone]) {
    if (serialized.includes(secret)) throw Error("Credential in output");
  }
  return value;
}

function report(output) {
  for (const line of output.split("\n")) {
    if (!line || /https?:|[a-f0-9]{64}/iu.test(line)) continue;
    if ([key, BOT_TOKEN, phone].some((secret) => line.includes(secret))) continue;
    console.error(line);
  }
}

export function keyLinkFailure(error, run = spawnSync) {
  const units = ["1ma-setup.service", "1ma-gate.socket", "1ma-gate@*.service", "1ma-proxy.service"];
  console.error("First key link attempt failed");
  report(error.message);
  for (const args of [
    ["systemctl", "status", "--no-pager", "--full", ...units],
    ["journalctl", "--no-pager", "-n", "50", ...units.flatMap((unit) => ["-u", unit])],
    ["ss", "-ltnp", "sport", "=", ":443"],
  ]) {
    const { stdout, stderr } = run("sudo", args, { encoding: "utf8" });
    report(stdout ?? "");
    report(stderr ?? "");
  }
}

async function until(label, read, timeout = 15000) {
  const deadline = Date.now() + timeout;
  do {
    const found = read();
    if (found) return found;
    await sleep(200);
  } while (Date.now() < deadline);
  throw Error("Timed out waiting for " + label);
}
function visit(url, body) {
  return new Promise((resolve, reject) => {
    const req = request(
      {
        hostname: "127.0.0.1",
        servername: url.hostname,
        ca: cert(),
        agent: false,
        method: body ? "POST" : "GET",
        path: url.pathname,
        headers: { host: url.hostname, origin: url.origin, "content-type": "application/json" },
        signal: AbortSignal.timeout(15000),
      },
      async (res) => {
        let text = "";
        for await (const chunk of res) text += chunk;
        if (res.statusCode !== 200) reject(Error("Setup returned " + res.statusCode));
        else resolve(text);
      },
    );
    req.on("error", reject);
    req.end(JSON.stringify(body));
  });
}
function webhookReply({ messages, tools }) {
  const request = messages.findLast((m) => m.role === "user");
  if (!JSON.stringify(request ?? "").includes("WEBHOOK_TURN")) return;
  const result = messages.find((m) => m.role === "tool" && m.tool_call_id === "call_webhook");
  if (result) {
    const reply = JSON.stringify(result.content);
    console.log("Webhook proposal result", {
      pending: reply.includes("pending"),
      refused: reply.includes("No approval card"),
      denied: reply.includes("Denied by worker policy"),
      missing: reply.includes("not a function") || reply.includes("undefined"),
    });
    return "Proposal complete";
  }
  // OpenCode 2.6.4 exposes the conversation MCP server through Code Mode.
  if (!tools?.some((t) => t.function.name === "execute")) {
    if (tools?.length) console.log("Webhook proposal missing Code Mode");
    return "Webhook tool unavailable";
  }
  const code = 'return await tools.conversation.bot_propose_webhook({ body: "{}" })';
  return {
    role: "assistant",
    content: null,
    tool_calls: [
      {
        id: "call_webhook",
        type: "function",
        function: { name: "execute", arguments: JSON.stringify({ code }) },
      },
    ],
  };
}

export async function fixtures() {
  assert.equal(process.env.GITHUB_ACTIONS, "true");
  const telegram = fakeTelegram();
  await telegram.start();
  let asked = false;
  const model = createServer(
    { cert: cert(), key: readFileSync(process.env.TMPDIR + "/model-key.pem") },
    async (req, res) => {
      let body = "";
      for await (const chunk of req) body += chunk;
      clean(body);
      assert.ok(req.headers.authorization === "Bearer " + key);
      assert.equal(req.url, "/v1/chat/completions");
      const input = JSON.parse(body);
      assert.equal(input.model, "fixture");
      const media = webhookReply(input) ?? mediaReply(input);
      asked ||= body.includes("How many minutes in two hours");
      assert.equal(input.stream, true);
      assert.equal(input.stream_options?.include_usage, true);
      const delta = media?.tool_calls
        ? { ...media, tool_calls: media.tool_calls.map((call, index) => ({ ...call, index })) }
        : { role: "assistant", content: media ?? (asked ? "120 minutes" : "OK") };
      res.setHeader("content-type", "text/event-stream");
      const send = (chunk) => res.write("data: " + JSON.stringify(chunk) + "\n\n");
      send({ choices: [{ index: 0, delta, finish_reason: null }] });
      send({
        choices: [
          { index: 0, delta: {}, finish_reason: media?.tool_calls ? "tool_calls" : "stop" },
        ],
      });
      send({ choices: [], usage: { prompt_tokens: 12, completion_tokens: 1, total_tokens: 13 } });
      res.end("data: [DONE]\n\n");
    },
  );
  model.listen(18444, "127.0.0.1");
  await once(model, "listening");
  return {
    telegram,
    async stop() {
      model.close();
      await telegram.stop();
    },
    async create(controller) {
      const start = Date.now();
      const answered = await controller.request({ op: "add_token", token: BOT_TOKEN });
      assert.equal(clean(answered).freeTokens, 1);
      const created = await controller.request({
        op: "create",
        company: "lipa",
        requestId: "request-lipa",
        cents: 899,
        phone,
        timezone: "America/New_York",
      });
      assert.equal(clean(created).state, "installing");
      return start;
    },
    async onboard(controller, fake, start) {
      const status = async () => clean(await controller.request({ company: "lipa", op: "status" }));
      const { pairCode, username } = await status();
      assert.match(pairCode, /^pair \d{6}$/);
      assert.equal(username, BOT_USER.username);
      const owner = { id: 5005, is_bot: false, first_name: "Owner", language_code: "en" };
      const sent = (check) =>
        telegram
          .sent()
          .map((c) => c.params)
          .find(check);
      telegram.send(owner, pairCode);
      await until("contact request", () =>
        sent((p) => p.reply_markup?.keyboard?.[0][0].request_contact),
      );
      telegram.sendFiles(
        owner,
        { contact: { first_name: "Owner", phone_number: phone, user_id: owner.id } },
        {},
      );
      await until("enrollment", () => sent((p) => p.reply_markup?.remove_keyboard));
      await sleep(61000);
      const execute = controller.execute;
      controller.execute = async (order, input) => {
        try {
          return await execute(order, input);
        } catch (error) {
          if (input.op === "key_link") keyLinkFailure(error);
          throw error;
        }
      };
      try {
        await controller.tick();
      } finally {
        controller.execute = execute;
      }
      if (controller.get("lipa").linkFailures)
        throw Error("Setup unavailable on the first key link attempt");
      assert.equal((await status()).pairCode, undefined);
      const invite = await until("key link", () =>
        sent((p) => p.reply_markup?.inline_keyboard?.[0][0].web_app),
      );
      assert.equal(invite.chat_id, owner.id);
      const url = new URL(invite.reply_markup.inline_keyboard[0][0].web_app.url);
      assert.equal(url.hostname, controller.get("lipa").generation + ".setup.example");
      assert.ok(fake.dns.has(url.hostname));
      assert.match(await visit(url), /html/i);
      const auth_date = String(Math.floor(Date.now() / 1000));
      const user = JSON.stringify({ id: owner.id });
      const secret = createHmac("sha256", "WebAppData").update(BOT_TOKEN).digest();
      const hash = createHmac("sha256", secret)
        .update("auth_date=" + auth_date + "\nuser=" + user)
        .digest("hex");
      const data = new URLSearchParams({ auth_date, user, hash }).toString();
      assert.match(await visit(url, { data }), /lipa/);
      assert.equal(await visit(url, { data, key }), "saved");
      await until("key confirmation", () =>
        sent((p) => p.chat_id === owner.id && p.text.includes("Key saved")),
      );
      const saved = await controller.request({ op: "ai_key", company: "lipa", key });
      assert.equal(clean(saved).ok, true);
      const group = { id: -555, type: "group", title: "Team" };
      telegram.join(owner, group);
      await until("group greeting", () => sent((p) => p.chat_id === group.id));
      const staff = { ...owner, id: 5006, first_name: "Staff" };
      telegram.sendIn(group, staff, "@" + username + " How many minutes in two hours?");
      await until(
        "coworker answer",
        () => sent((p) => p.chat_id === group.id && p.text.includes("120 minutes")),
        90000,
      );
      assert.ok(asked);
      await mediaTurns(telegram, owner, until);
      await tableTurn(telegram, group, staff, until);
      clean(telegram.calls);
      clean(controller.db.prepare("select * from audit").all());
      assert.ok(Date.now() - start < 900000);
      console.log(
        "Company creation through Telegram enrollment, HTTPS key submission and staff answer in seconds",
        Math.ceil((Date.now() - start) / 1000),
      );
    },
  };
}
