import { mediaReply, mediaTurns, tableTurn } from "../bundle/media-smoke.mjs";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { once } from "node:events";
import { appendFileSync, readFileSync, writeFileSync } from "node:fs";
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

// Every link and session of this run, for the search of smoke.sh. One in a line.
const keep = (secret) =>
  appendFileSync(process.env.TMPDIR + "/links", secret + "\n", { mode: 0o600 });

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

export function linkFailure(message, run = spawnSync) {
  const units = ["1ma-web.service", "1ma-entry.service", "1ma-people.socket", "1ma-proxy.service"];
  console.error("The administrator link was not sent at the first try");
  report(message);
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
// What the browser asks the company's address: a page, or what one of its buttons does.
function visit(host, path, body, cookie) {
  return new Promise((resolve, reject) => {
    const req = request(
      {
        hostname: "127.0.0.1",
        servername: host,
        ca: cert(),
        agent: false,
        method: body ? "POST" : "GET",
        path,
        headers: {
          host,
          origin: "https://" + host,
          "content-type": "application/json",
          ...(cookie && { cookie }),
        },
        signal: AbortSignal.timeout(300000),
      },
      async (res) => {
        let text = "";
        for await (const chunk of res) text += chunk;
        if (res.statusCode !== 200) return reject(Error(path + " returned " + res.statusCode));
        resolve({
          answer: body ? JSON.parse(text) : text,
          cookie: res.headers["set-cookie"]?.[0].split(";")[0],
        });
      },
    );
    req.on("error", reject);
    req.end(body && JSON.stringify(body));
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
  const messages = (from, check) =>
    telegram
      .sent()
      .map((c) => c.params)
      .filter((p) => p.chat_id === from.id && check(p));
  const contact = (from, user, number) =>
    telegram.sendFiles(
      from,
      { contact: { first_name: from.first_name, phone_number: number, user_id: user.id } },
      {},
    );
  const prompts = (from) =>
    messages(from, (p) => p.reply_markup?.keyboard?.[0][0].request_contact).length;
  async function enroll(person, pairCode, number) {
    const welcomes = () => messages(person, (p) => p.reply_markup?.remove_keyboard).length;
    const asked = prompts(person);
    const welcomed = welcomes();
    telegram.send(person, pairCode);
    await until("contact request", () => prompts(person) > asked);
    contact(person, person, number);
    await until("enrollment", () => welcomes() > welcomed);
  }
  const inviteOf = (host, url) => {
    const [address, token] = url.split("#");
    assert.equal(address, "https://" + host + "/join");
    assert.match(token, /^[a-f0-9]{64}$/);
    keep(token);
    return token;
  };
  // Opens the link of the newest message to this person: their Team page.
  async function openTeam(host, person) {
    const { reply_markup } = messages(person, (p) => JSON.stringify(p).includes("/join#")).at(-1);
    const [[button]] = reply_markup.inline_keyboard;
    assert.equal(button.text, "Open");
    const joined = await visit(host, "/join", { invite: inviteOf(host, button.url) });
    assert.equal(joined.answer.url, "/team");
    keep(joined.cookie.split("=")[1]);
    assert.match((await visit(host, "/team")).answer, /html/i);
    return async (body) => (await visit(host, "/team", body, joined.cookie)).answer;
  }
  return {
    telegram,
    enroll,
    openTeam,
    async stop() {
      model.close();
      // Also those that nobody has opened: a run can end before.
      const sent = JSON.stringify(telegram.sent());
      for (const [link] of sent.matchAll(/(?<=\/join#)[a-f0-9]{64}/g)) keep(link);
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
      const stranger = { id: 6006, is_bot: false, first_name: "Stranger", language_code: "en" };
      // The code alone, somebody else's contact and another number enroll nobody.
      telegram.send(stranger, "Hello");
      telegram.send(stranger, pairCode);
      await until("contact request", () => prompts(stranger) === 1);
      contact(stranger, owner, phone);
      contact(stranger, stranger, "+10000000001");
      await until("both refusals", () => prompts(stranger) === 3);
      await enroll(owner, pairCode, phone);
      telegram.send(stranger, "Hello again");
      await until("answer to the stranger", () =>
        sent((p) => p.chat_id === stranger.id && p.reply_markup?.inline_keyboard),
      );
      await sleep(61000);
      const execute = controller.execute;
      controller.execute = async (order, input) => {
        try {
          const answer = await execute(order, input);
          if (input.op === "admin_link" && answer.reason) linkFailure(answer.reason);
          return answer;
        } catch (error) {
          if (input.op === "admin_link") linkFailure(error.message);
          throw error;
        }
      };
      try {
        await controller.tick();
      } finally {
        controller.execute = execute;
      }
      const { linkFailures } = controller.get("lipa");
      if (linkFailures || controller.watcher.alerts(0).length)
        throw Error("The administrator link was not sent at the first try");
      assert.equal((await status()).pairCode, undefined);
      const links = telegram
        .sent()
        .map((c) => c.params)
        .filter((p) => JSON.stringify(p).includes("/join#"));
      assert.deepEqual(
        links.map((p) => p.chat_id),
        [owner.id],
      );
      assert.equal(
        links[0].text,
        "1ma for lipa is ready. Add your AI key and invite your team. This link is only for you.",
      );
      const host = controller.get("lipa").generation + ".setup.example";
      assert.ok(fake.dns.has(host) && fake.dns.has("*." + host));
      assert.match((await visit(host, "/join")).answer, /html/i);
      const team = await openTeam(host, owner);
      const [first, ...others] = (await team({ verb: "list" })).people;
      assert.deepEqual([first.name, first.admin, others], [owner.first_name, true, []]);
      await team({ verb: "key", key });
      // person.mjs opens this one, as the employee.
      const { invite } = await team({ verb: "add", name: "Employee" });
      writeFileSync(process.env.RUNNER_TEMP + "/employee", inviteOf(host, invite), { mode: 0o600 });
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
        "Company creation through Telegram enrollment, the Team page and staff answer in seconds",
        Math.ceil((Date.now() - start) / 1000),
      );
    },
  };
}
