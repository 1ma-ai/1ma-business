import { test } from "node:test";
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { request as httpRequest } from "node:http";
import { once } from "node:events";
import { mkdtempSync, writeFileSync, unlinkSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { DatabaseSync } from "node:sqlite";
import { Gateway } from "../gateway.mjs";
import * as servers from "../server.mjs";

const vendor = "fixture-vendor-never-disclose";
const worker = "fixture-worker-key";
const request = { model: "company", messages: [{ role: "user", content: "hello" }] };
const route = "/v1/chat/completions";
const policy = {
  provider: "Fixture",
  endpoint: "https://vendor.example/v1/chat/completions",
  model: "fixture",
  context: 100,
  input: 2,
  output: 3,
  limit: 3750,
};
const event = (delta, finish_reason = null) =>
  "data: " +
  JSON.stringify({
    id: "untrusted",
    model: "untrusted",
    choices: [{ index: 0, delta, finish_reason }],
  }) +
  "\r\n\r\n";
const usage = (prompt_tokens = 12, completion_tokens = 1) =>
  "data: " +
  JSON.stringify({ choices: [], usage: { prompt_tokens, completion_tokens, extra: "untrusted" } }) +
  "\n\n";
const done = "data: [DONE]\n\n";
const ok = event({ role: "assistant", content: "yes" }, "stop") + usage() + done;
function setup(t, send = async () => new Response(ok), options = {}) {
  const people = mkdtempSync(join(tmpdir(), "people-"));
  const file = join(people, "vendor");
  const db = new DatabaseSync(":memory:");
  t.after(() => db.close());
  const open = () => new Gateway(db, { ...policy, ...options }, worker, send, file, people);
  const gateway = open();
  gateway.save(vendor);
  function person(n = 0) {
    const key = createHash("sha256")
      .update("fixture " + n)
      .digest("hex");
    const path = join(people, createHash("sha256").update(key).digest("hex"));
    const slug = "p" + String(n).padStart(7, "0");
    writeFileSync(path, slug);
    return { path, key, slug };
  }
  const ask = (key = worker, body = request) => gateway.chat(route, "Bearer " + key, body);
  const rows = () => db.prepare("SELECT * FROM usage").all();
  return { gateway, open, ask, person, rows };
}
async function serve(t, server) {
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  t.after(() => {
    server.closeAllConnections();
    server.close();
  });
  return (key = worker, body = request, path = route) =>
    fetch("http://127.0.0.1:" + server.address().port + path, {
      method: body ? "POST" : "GET",
      headers: { authorization: "Bearer " + key },
      body: body ? JSON.stringify(body) : undefined,
    });
}
test("a person key survives restart, is chat only and disappears at the next request", async (t) => {
  const { open, person, rows } = setup(t);
  const { key, slug, path } = person();
  const gateway = open();
  const ask = await serve(t, servers.model(gateway));
  assert.equal((await ask(key)).status, 200);
  assert.equal((await ask(key, request, "/key")).status, 403);
  assert.equal((await ask(key, request, "/issue")).status, 403);
  const started = Promise.withResolvers();
  const body = Promise.withResolvers();
  const slow = gateway.chat(route, "Bearer " + key, () => {
    started.resolve();
    return body.promise;
  });
  await started.promise;
  unlinkSync(path);
  body.resolve(request);
  assert.equal((await slow).status, 403);
  assert.equal((await ask(key)).status, 403);
  assert.equal((await ask()).status, 200);
  assert.deepEqual(
    rows().map((r) => r.slug),
    [slug, ""],
  );
});
test("auth precedes parsing, person images fit, bot bodies still stop at 2 MiB", async (t) => {
  let sent;
  const { gateway, person } = setup(t, async (_, init) => {
    sent = init.body;
    return new Response(ok);
  });
  const server = servers.model(gateway);
  const ask = await serve(t, server);
  const body = {
    model: "company",
    messages: [
      {
        role: "user",
        content: [
          {
            type: "image_url",
            image_url: { url: "data:image/png;base64," + "A".repeat(16 * 1024 * 1024 - 256) },
          },
        ],
      },
    ],
  };
  const denied = httpRequest({
    hostname: "127.0.0.1",
    port: server.address().port,
    path: route,
    method: "POST",
    headers: { "content-length": 1024 },
    signal: AbortSignal.timeout(2000),
  });
  denied.flushHeaders();
  const [refusal] = await once(denied, "response");
  assert.equal(refusal.statusCode, 403);
  refusal.resume();
  denied.destroy();
  assert.equal((await ask(worker, body)).status, 400);
  const { key } = person();
  assert.equal((await ask(key, body)).status, 200);
  assert.match(sent, /cannot view/u);
  assert.ok(sent.length < 512);
  assert.equal((await ask(key, { ...body, padding: "a".repeat(512) })).status, 400);
});
test("15 separate simultaneous reservations fit exactly, a 16th cannot dispatch", async (t) => {
  const hold = Promise.withResolvers();
  let calls = 0;
  const { ask, person, rows } = setup(t, async () => {
    calls++;
    await hold.promise;
    return new Response(ok);
  });
  const pending = Array.from({ length: 15 }, (_, i) => ask(person(i).key));
  const extra = ask();
  assert.equal(calls, 15);
  assert.deepEqual(
    rows().map((r) => r.cost),
    Array(15).fill(250),
  );
  hold.resolve();
  assert.equal((await extra).status, 429);
  assert.ok((await Promise.all(pending)).every((r) => r.status === 200));
  assert.equal(calls, 15);
});
test("one person has four slots even with different connections", async (t) => {
  const hold = Promise.withResolvers();
  let calls = 0;
  const { ask, person } = setup(t, async () => {
    calls++;
    await hold.promise;
    return new Response(ok);
  });
  const { key } = person();
  const pending = [ask(key), ask(key), ask(key), ask(key), ask(key), ask(person(1).key)];
  hold.resolve();
  assert.deepEqual(
    (await Promise.all(pending)).map((r) => r.status),
    [200, 200, 200, 200, 429, 200],
  );
  assert.equal(calls, 5);
  assert.equal((await ask(key)).status, 200);
});
test(
  "the first text arrives before finish and a lost client still pays actual usage",
  { timeout: 4000 },
  async (t) => {
    let producer;
    const { gateway, rows, ask } = setup(
      t,
      async () =>
        new Response(
          new ReadableStream({
            start(c) {
              producer = c;
              c.enqueue(Buffer.from(event({ content: "first", extra: "untrusted" })));
            },
          }),
        ),
      { limit: 250 },
    );
    const server = servers.model(gateway);
    const closed = Promise.withResolvers();
    server.once("request", (_, res) => res.once("close", closed.resolve));
    const send = await serve(t, server);
    const response = await send(worker, { ...request, stream: true });
    assert.equal(response.status, 200);
    const reader = response.body.getReader();
    const first = new TextDecoder().decode((await reader.read()).value);
    assert.match(first, /first/u);
    assert.doesNotMatch(first, /untrusted/u);
    await reader.cancel();
    await closed.promise;
    assert.equal((await ask()).status, 429);
    producer.enqueue(Buffer.from(event({ content: "last" }, "stop") + usage(40, 20) + done));
    producer.close();
    await t.waitFor(() => assert.equal(rows()[0].outcome, "ok"));
    assert.equal(rows()[0].cost, 140);
    assert.equal((await ask()).status, 402);
  },
);
test("split UTF-8, reasoning and tool deltas survive both formats without vendor fields", async (t) => {
  const stream =
    event({ role: "assistant", reasoning_content: "think", reasoning: "why", content: "é" }) +
    event({
      tool_calls: [
        {
          index: 0,
          type: "function",
          id: "a",
          extra: "untrusted",
          function: { name: "read", arguments: '{"x":', other: "untrusted" },
        },
      ],
    }) +
    event({ tool_calls: [{ index: 0, function: { arguments: "42}" } }] }, "tool_calls") +
    usage() +
    done;
  const { gateway } = setup(
    t,
    async () =>
      new Response(ReadableStream.from(Array.from(Buffer.from(stream), (v) => Uint8Array.of(v)))),
  );
  const ask = await serve(t, servers.model(gateway));
  const message = (await (await ask()).json()).choices[0].message;
  assert.deepEqual(message, {
    role: "assistant",
    content: "é",
    reasoning_content: "think",
    reasoning: "why",
    tool_calls: [{ id: "a", type: "function", function: { name: "read", arguments: '{"x":42}' } }],
  });
  const raw = await (await ask(worker, { ...request, stream: true })).text();
  assert.doesNotMatch(raw, /untrusted/u);
  const chunks = raw
    .split("\n\n")
    .slice(0, -2)
    .map((s) => JSON.parse(s.slice(6)));
  assert.equal(chunks[1].choices[0].delta.tool_calls[0].function.arguments, '{"x":');
  assert.equal(chunks[2].choices[0].delta.tool_calls[0].function.arguments, "42}");
  assert.equal(chunks[3].usage.total_tokens, 13);
  assert.ok(chunks.every((c) => c.id === chunks[0].id && c.model === "company"));
  assert.ok(raw.endsWith(done));
});
for (const [name, stream] of [
  ["missing usage", event({ content: "hi" }, "stop") + done],
  ["missing end", event({ content: "hi" }, "stop") + usage()],
  ["vendor key", event({ content: "hi" }) + event({ content: vendor }, "stop") + usage() + done],
  ["error", event({ content: "hi" }) + 'data: {"error":"' + vendor + '"}\n\n' + done],
])
  test(name + " keeps the reservation, no key in answer, error or ledger", async (t) => {
    const logs = [];
    for (const name of ["log", "error", "warn"])
      t.mock.method(console, name, (...args) => logs.push(args));
    const { gateway, ask, rows } = setup(t, async () => new Response(stream), { limit: 250 });
    const send = await serve(t, servers.model(gateway));
    const reply = await send(worker, { ...request, stream: true });
    const body = await reply.text();
    assert.ok(!body.includes(vendor));
    assert.ok(!body.includes(done));
    assert.equal(rows()[0].cost, 250);
    assert.equal(rows()[0].outcome, "unknown");
    assert.ok(!JSON.stringify([logs, rows()]).includes(vendor));
    assert.equal((await ask()).status, 402);
  });
for (const [p, c, cost] of [
  [99, 1, 201],
  [50, 50, 250],
  [105, 2, 250],
  [1, 51, 250],
  [100, 50, 350],
])
  test("book at least the reservation for out of bounds usage " + p + "/" + c, async (t) => {
    const { ask, rows } = setup(
      t,
      async () => new Response(event({ content: "ok" }, "stop") + usage(p, c) + done),
      { limit: 250 },
    );
    await ask();
    assert.equal(rows()[0].cost, cost);
    assert.equal((await ask()).status, 402);
  });
for (const [input, output, limit] of [
  [2, 3, 201],
  [3, 2, 300],
])
  test("the enforced request cap covers a full window at input price " + input, async (t) => {
    const { ask, rows } = setup(
      t,
      async () => new Response(event({ content: "ok" }, "stop") + usage(99, 1) + done),
      { input, output, limit },
    );
    const result = await ask(worker, { ...request, max_tokens: 1 });
    assert.equal(result.status, 200);
    assert.equal(rows()[0].cost, input * 99 + output);
  });
test("only a vendor stream with usage can activate the first key", async (t) => {
  const db = new DatabaseSync(":memory:");
  t.after(() => db.close());
  let reply = event({ content: "hi" }, "stop") + done;
  const calls = [];
  const gateway = new Gateway(db, policy, worker, async (_, init) => {
    calls.push(JSON.parse(init.body));
    return new Response(reply);
  });
  assert.equal(await gateway.probe(vendor), 503);
  assert.equal(gateway.key, undefined);
  reply = ok;
  assert.equal(await gateway.probe(vendor), 204);
  assert.equal(calls.length, 2);
  for (const body of calls) {
    assert.equal(body.stream, true);
    assert.deepEqual(body.stream_options, { include_usage: true });
    assert.equal(body.max_tokens, 1);
    assert.ok(!JSON.stringify(body).includes(vendor));
  }
});
const unavailable = "The AI isn’t responding. Try again later.";
for (const [code, status, text, retry] of [
  ["missing", 424, "No AI key yet. Ask your administrator."],
  [401, 424, "The AI key doesn’t work. Ask your administrator."],
  [403, 424, "The AI key doesn’t work. Ask your administrator."],
  ["limit", 402, "Your company has reached its monthly AI limit. Ask your administrator."],
  [429, 429, "The AI isn’t responding. Try again later.", true],
  [503, 503, unavailable, true],
  [504, 503, unavailable, false],
  [524, 503, unavailable, false],
  ["offline", 503, unavailable, true],
  ["lost", 503, unavailable, false],
])
  test("fixed error and retry policy for " + code, async (t) => {
    const { gateway, rows } = setup(
      t,
      async () => {
        if (code === "offline") throw Error(vendor, { cause: { code: "ECONNREFUSED" } });
        if (code === "lost") throw Error(vendor);
        return new Response(vendor, { status: code, headers: { "retry-after": vendor } });
      },
      code === "limit" ? { limit: 1 } : {},
    );
    if (code === "missing") gateway.key = undefined;
    const send = await serve(t, servers.model(gateway));
    const response = await send(worker, { ...request, stream: true });
    assert.equal(response.status, status);
    assert.deepEqual(await response.json(), { error: { message: text } });
    assert.equal(response.headers.get("x-should-retry"), retry === false ? "false" : null);
    assert.ok(!JSON.stringify([Object.fromEntries(response.headers), rows()]).includes(vendor));
    if (code === "offline") assert.equal(rows()[0].cost, 0);
  });
test("admin checks a streaming key without saving it and reports refusal or limit without secrets", async (t) => {
  let reply = () => new Response(event({ content: "no usage" }, "stop") + done);
  const { gateway, open, ask, rows } = setup(t, async () => reply(), { limit: 650 });
  const send = await serve(t, servers.admin(gateway));
  const state = async () => await (await send(worker, null, "/state")).json();
  const replacement = "fixture-replacement-key";
  const check = async (key = replacement) => (await send(worker, { key }, "/check")).status;
  const fine = { provider: "Fixture", connected: true, lastRefused: false, limitReached: false };
  const refuse = () => new Response(vendor, { status: 401 });
  assert.deepEqual(await state(), fine);
  assert.equal(await check(), 503);
  assert.equal(await check("not a key"), 422);
  for (const [answer, status] of [
    [refuse, 422],
    [() => new Response(vendor, { status: 403 }), 422],
    [() => new Response(vendor, { status: 429 }), 503],
    [() => new Response(vendor, { status: 500 }), 503],
    [() => Promise.reject(Error(vendor, { cause: { code: "ECONNREFUSED" } })), 503],
  ]) {
    reply = answer;
    assert.equal(await check(), status);
    // The saved key is still the one that works.
    assert.deepEqual(await state(), fine);
    assert.equal(open().key, vendor);
  }
  reply = refuse;
  await ask();
  assert.deepEqual(await state(), { ...fine, lastRefused: true });
  assert.equal(await check(), 422);
  assert.deepEqual(await state(), { ...fine, lastRefused: true });
  reply = () => new Response(ok);
  assert.equal(await check(), 204);
  assert.equal(open().key, vendor);
  assert.equal((await send(worker, { key: replacement }, "/key")).status, 204);
  assert.deepEqual(await state(), fine);
  assert.equal(open().key, replacement);
  gateway.policy.limit = 1;
  assert.equal(await check(vendor), 429);
  assert.deepEqual(await state(), { ...fine, limitReached: true });
  assert.equal(open().key, replacement);
  assert.ok(![vendor, replacement].some((key) => JSON.stringify(rows()).includes(key)));
});
test("the state reports the limit exactly when an ordinary chat gets 402", async (t) => {
  const { gateway, ask } = setup(t);
  const seen = new Set();
  for (let limit = 200; limit < 700; limit += 10) {
    gateway.policy.limit = limit;
    const { limitReached } = gateway.state();
    assert.equal((await ask()).status, limitReached ? 402 : 200, String(limit));
    seen.add(limitReached);
  }
  assert.equal(seen.size, 2);
  // What a running call holds comes back, so it is not the limit.
  gateway.policy.limit = 1e6;
  const pending = Promise.withResolvers();
  gateway.send = () => pending.promise;
  const running = ask();
  await new Promise(setImmediate);
  const { total } = gateway.db.prepare("SELECT sum(cost) AS total FROM usage").get();
  gateway.policy.limit = total;
  assert.equal((await ask()).status, 429);
  assert.equal(gateway.state().limitReached, false);
  pending.resolve(new Response(ok));
  await running;
});
test("OpenRouter usage trailer settles the key probe and emits no second finish", async (t) => {
  const trailer = {
    choices: [
      {
        index: 0,
        delta: { role: "assistant", content: "" },
        finish_reason: "stop",
        native_finish_reason: "stop",
      },
    ],
    usage: { prompt_tokens: 12, completion_tokens: 1 },
  };
  const { gateway, rows } = setup(
    t,
    async () =>
      new Response(
        event({ content: "ok" }) +
          event({}, "stop") +
          "data: " +
          JSON.stringify(trailer) +
          "\n\n" +
          done,
      ),
  );
  assert.equal(await gateway.probe(vendor), 204);
  const send = await serve(t, servers.model(gateway));
  const body = await (await send(worker, { ...request, stream: true })).text();
  const last = JSON.parse(body.split("\n\n")[2].slice(6));
  assert.deepEqual(last.choices, []);
  assert.equal(last.usage.total_tokens, 13);
  assert.ok(body.endsWith(done));
  assert.deepEqual(
    rows().map((row) => [row.outcome, row.cost]),
    [
      ["ok", 27],
      ["ok", 27],
    ],
  );
});
for (const [name, extra] of [
  ["text", event({ content: "more" })],
  ["reasoning", event({ reasoning: "more" })],
  ["reasoning_content", event({ reasoning_content: "more" })],
  ["tool calls", event({ tool_calls: [{ index: 0 }] })],
  ["finish reason", event({}, "length")],
])
  test("a second finish cannot change " + name, async (t) => {
    const { ask, rows } = setup(
      t,
      async () => new Response(event({ content: "hi" }, "stop") + extra + usage() + done),
    );
    assert.equal((await ask()).status, 503);
    assert.equal(rows()[0].outcome, "unknown");
  });
test("a broken stream sends OpenCode a numeric final rejection after the first piece", async (t) => {
  const { gateway, rows } = setup(t, async () => new Response(event({ content: "hi" })));
  const send = await serve(t, servers.model(gateway));
  const response = await send(worker, { ...request, stream: true });
  assert.equal(response.status, 200);
  const [, ...tail] = (await response.text()).split("\n\n");
  assert.deepEqual(tail, [
    'data: {"error":{"message":"The AI isn’t responding. Try again later.","code":424}}',
    "",
  ]);
  assert.equal(rows()[0].cost, 250);
});
const text = (value) => ({ type: "text", text: value });
const thinking = (...parts) => ({ type: "thinking", thinking: parts.map(text) });
const mistral = { endpoint: "https://api.mistral.ai/v1/chat/completions", provider: "Mistral" };
test("Mistral thinking and text survive the mixed transition and plain answer", async (t) => {
  const stream =
    event({ content: [thinking("a", "b")] }) +
    event({ content: [thinking("c"), text("d"), text("e")] }) +
    event({ content: "f" }, "stop") +
    usage() +
    done;
  const { gateway, ask } = setup(t, async () => new Response(stream), mistral);
  const response = await ask();
  assert.equal(response.status, 200);
  assert.deepEqual(JSON.parse(response.body).choices[0].message, {
    role: "assistant",
    reasoning_content: "abc",
    content: "def",
  });
  const send = await serve(t, servers.model(gateway));
  const raw = await (await send(worker, { ...request, stream: true })).text();
  const deltas = raw
    .split("\n\n")
    .slice(0, 3)
    .map((chunk) => JSON.parse(chunk.slice(6)).choices[0].delta);
  assert.deepEqual(deltas, [
    { reasoning_content: "ab" },
    { reasoning_content: "c", content: "de" },
    { content: "f" },
  ]);
});
test("Mistral history restores thinking parts while DeepSeek keeps reasoning_content", async (t) => {
  const tool_calls = [{ id: "x", type: "function", function: { name: "read", arguments: "{}" } }];
  const history = [
    { role: "assistant", reasoning_content: "abc", content: "def" },
    { role: "assistant", reasoning_content: "ghi", content: null, tool_calls },
  ];
  async function sent(options) {
    let messages;
    const { ask } = setup(
      t,
      async (_, init) => {
        messages = JSON.parse(init.body).messages;
        return new Response(ok);
      },
      options,
    );
    assert.equal((await ask(worker, { ...request, messages: history })).status, 200);
    return messages;
  }
  assert.deepEqual(await sent(mistral), [
    { role: "assistant", content: [thinking("abc"), text("def")] },
    { role: "assistant", content: [thinking("ghi")], tool_calls },
  ]);
  assert.deepEqual(await sent({ provider: "DeepSeek" }), history);
});
const other = { type: "unknown", text: "hidden" };
for (const [name, part] of [
  ["content", other],
  ["thinking", { type: "thinking", thinking: [other] }],
])
  test("Mistral rejects unknown parts inside " + name, async (t) => {
    const { ask } = setup(
      t,
      async () => new Response(event({ content: [text("ok"), part] }, "stop") + usage() + done),
      mistral,
    );
    assert.equal((await ask()).status, 503);
  });
test("content_filter with usage settles even without text, error remains incomplete", async (t) => {
  let reason = "content_filter";
  const { ask, rows } = setup(t, async () => new Response(event({}, reason) + usage() + done));
  const reply = await ask();
  assert.equal(reply.status, 200);
  assert.equal(JSON.parse(reply.body).choices[0].finish_reason, reason);
  assert.equal(rows()[0].cost, 27);
  reason = "error";
  assert.equal((await ask()).status, 503);
  assert.equal(rows()[1].cost, 250);
});
