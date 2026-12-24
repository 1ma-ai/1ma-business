import test from "node:test";
import assert from "node:assert/strict";
import { once } from "node:events";
import { admin } from "../server.mjs";
import { invite } from "../invite.mjs";

const config = { bot: "1:bot-secret", host: "gen.zone.example", company: "acme" };
const token = "a".repeat(64);
const request = { user: 42, language: "en", slug: "person00", invite: token };
const reply = (body, status = 200) => Response.json(body, { status });
const names = (page, own) => async (host) => (host === config.host ? page : own);

// The whole way of a request through the admin socket's handler, over a port of this test.
async function answer(t, options, body = request) {
  const output = ["log", "error"].map((name) => t.mock.method(console, name, () => {}));
  const server = admin({}, (body) => invite(config, body, options)).listen(0, "127.0.0.1");
  await once(server, "listening");
  t.after(() => server.close());
  const res = await fetch(`http://127.0.0.1:${server.address().port}/invite`, {
    method: "POST",
    body: JSON.stringify(body),
  });
  assert.doesNotMatch((await res.text()) + JSON.stringify([...res.headers]), /a{64}|bot-secret/);
  for (const { mock } of output) assert.equal(mock.callCount(), 0);
  return res.status;
}

for (const [language, text, open] of [
  [
    "en",
    "1ma for acme is ready. Add your AI key and invite your team. This link is only for you.",
    "Open",
  ],
  [
    "ru",
    "1ма для acme готова. Добавьте ключ ИИ и пригласите команду. Ссылка только для вас.",
    "Открыть",
  ],
])
  test(
    "the link goes to the person alone, behind one button, in their language: " + language,
    async (t) => {
      const sent = [];
      const send = async (url, { body, redirect }) => {
        sent.push([url, redirect, JSON.parse(body)]);
        return reply({ ok: true, result: {} });
      };
      assert.equal(await answer(t, { send, ask: names(200, 401) }, { ...request, language }), 204);
      const url = "https://gen.zone.example/join#" + token;
      assert.deepEqual(sent, [
        [
          "https://api.telegram.org/bot1:bot-secret/sendMessage",
          "error",
          { chat_id: 42, text, reply_markup: { inline_keyboard: [[{ text: open, url }]] } },
        ],
      ]);
    },
  );
for (const [name, ask] of [
  ["the page does not answer", names(502, 200)],
  ["the person's name has no certificate", names(200, undefined)],
])
  test("nothing is sent while " + name, async (t) => {
    t.mock.timers.enable({ apis: ["Date"] });
    const late = (host) => {
      t.mock.timers.tick(5000);
      return ask(host);
    };
    const send = () => assert.fail("sent");
    assert.equal(await answer(t, { send, ask: late }), 409);
  });
test("the message waits for both names", async (t) => {
  let asked = 0;
  const ask = async () => (++asked > 2 ? 200 : undefined);
  assert.equal(await answer(t, { send: async () => reply({ ok: true }), ask }), 204);
  assert.equal(asked, 4);
});
for (const [name, status, send] of [
  ["a refusal", 409, async () => reply({ ok: false, description: token }, 403)],
  ["a failure of the other side", 502, async () => reply({ ok: false }, 500)],
  ["an answer that says neither", 502, async () => new Response("bot-secret " + token)],
  ["a lost answer", 502, async () => Promise.reject(Error("bot-secret " + token))],
])
  test("only a refusal says that nothing was sent: " + name, async (t) => {
    assert.equal(await answer(t, { send, ask: names(200, 401) }), status);
  });
