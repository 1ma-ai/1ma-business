// The pages in a real browser with the headers and files of the service's own request
// handler, but without a server: each request goes to the handler in this process.
import assert from "node:assert/strict";
import http from "node:http";
import { duplexPair } from "node:stream";

export const host = "team.example";
const origin = "https://" + host;

export async function service(web) {
  const { entry } = await import(web + "entry.mjs");
  const { load } = await import(web + "page.mjs");
  const pages = load(new URL(web + "pages/dist/"));
  const server = entry({ host, company: "Acme", pages });
  return (method, path) =>
    new Promise((resolve, reject) => {
      const [ours, theirs] = duplexPair();
      server.emit("connection", theirs);
      http
        .request({ createConnection: () => ours, method, path, headers: { host } }, async (res) => {
          const parts = await Array.fromAsync(res);
          resolve({ status: res.statusCode, headers: res.headers, body: Buffer.concat(parts) });
        })
        .on("error", reject)
        .end();
    });
}

// One page. What it asks for is answered by `answers`: a list of replies for each verb, the
// last of which is given again and again; a reply may be a promise. Without a list the page
// waits. Whatever goes wrong in the page fails `close`.
export async function open(browser, serve, path, answers, options) {
  const context = await browser.newContext({ ...options, isMobile: options.hasTouch });
  await context.grantPermissions(["clipboard-write"], { origin });
  await context.addInitScript(() => {
    // Keeps count of what the page holds against the browser's own requests to close.
    const Real = window.CloseWatcher;
    window.watchers = [];
    window.CloseWatcher = class extends Real {
      live = true;
      requests = [];
      constructor() {
        super();
        window.watchers.push(this);
        this.addEventListener("cancel", ({ cancelable }) => this.requests.push(cancelable));
        this.addEventListener("close", () => (this.live = false));
      }
      destroy() {
        this.live = false;
        super.destroy();
      }
    };
    // With this set, Escape reaches the browser but no handler of the page.
    addEventListener(
      "keydown",
      (event) => window.deaf && event.key === "Escape" && event.stopImmediatePropagation(),
      true,
    );
  });
  const page = await context.newPage();
  const wrong = [];
  const asked = [];
  const replies = Object.fromEntries(
    Object.entries(answers).map(([verb, list]) => [verb, [...list]]),
  );
  page.on("pageerror", (error) => wrong.push(error.message));
  page.on("requestfailed", (request) => wrong.push("failed: " + request.url()));
  page.on("console", (message) => {
    // The browser reports the refusals that the test itself or the ended access gives.
    const text = message.text();
    const { pathname } = new URL(message.location().url || origin);
    if (/status of 400/.test(text) && ["/join", "/team"].includes(pathname)) return;
    if (/status of 403/.test(text) && pathname === "/ended") return;
    if (["error", "warning"].includes(message.type())) wrong.push(text);
  });
  await page.route("**/*", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    if (url.origin !== origin) return route.abort();
    if (request.method() === "POST") {
      const { verb = "join" } = request.postDataJSON();
      asked.push(verb);
      const list = replies[verb];
      if (!list) return;
      const answer = await (list.length > 1 ? list.shift() : list[0]);
      return route
        .fulfill({ status: answer.error ? 400 : 200, json: answer })
        .catch(() => assert.ok(page.isClosed()));
    }
    const { status, headers, body } = await serve(request.method(), url.pathname);
    if (url.pathname.startsWith("/_pages/") && status !== 200) wrong.push(`${status} ${url}`);
    return route.fulfill({ status, headers, body });
  });
  await page.goto(origin + path);
  return {
    page,
    asked,
    async close() {
      assert.deepEqual(wrong, []);
      await context.close();
    },
  };
}
