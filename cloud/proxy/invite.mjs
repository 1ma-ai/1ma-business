import { get } from "node:https";
import { setTimeout as sleep } from "node:timers/promises";
import { bounded } from "./gateway.mjs";

const copy = {
  en: {
    text: (company) =>
      `1ma for ${company} is ready. Add your AI key and invite your team. This link is only for you.`,
    open: "Open",
  },
  ru: {
    text: (company) =>
      `1ма для ${company} готова. Добавьте ключ ИИ и пригласите команду. Ссылка только для вас.`,
    open: "Открыть",
  },
};

// The status that a name answers here on the server. None without a valid certificate.
function answer(host, path) {
  return new Promise((resolve) => {
    get(
      {
        hostname: "127.0.0.1",
        servername: host,
        headers: { host },
        path,
        agent: false,
        signal: AbortSignal.timeout(3000),
      },
      (res) => {
        res.resume();
        resolve(res.statusCode);
      },
    ).once("error", () => resolve());
  });
}
// A new name gets its certificate within seconds. The link leads through both.
async function ready(host, slug, ask) {
  for (const end = Date.now() + 30000; ; await sleep(500)) {
    const [page, own] = await Promise.all([ask(host, "/join"), ask(slug + "." + host, "/")]);
    if (page === 200 && own) return true;
    if (Date.now() >= end) return false;
  }
}

// 204: sent. 409: not sent. 502: nobody can tell.
export async function invite(
  { bot, host, company },
  { user, language, slug, invite: token },
  { send = fetch, ask = answer } = {},
) {
  const { text, open } = copy[language];
  if (!(await ready(host, slug, ask))) return 409;
  try {
    const res = await send("https://api.telegram.org/bot" + bot + "/sendMessage", {
      method: "POST",
      redirect: "error",
      signal: AbortSignal.timeout(10000),
      headers: { "content-type": "application/json" },
      body: JSON.stringify({
        chat_id: user,
        text: text(company),
        reply_markup: {
          inline_keyboard: [[{ text: open, url: "https://" + host + "/join#" + token }]],
        },
      }),
    });
    if (res.status >= 400 && res.status < 500) return 409;
    return res.ok && (await bounded(res.body, 32768)).ok === true ? 204 : 502;
  } catch {
    return 502;
  }
}
