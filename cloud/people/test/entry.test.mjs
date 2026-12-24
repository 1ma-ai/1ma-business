import { after, test } from "node:test";
import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import http from "node:http";
import { createServer } from "node:net";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
import { ask, entry } from "../../web/entry.mjs";
import { load } from "../../web/page.mjs";

const folder = mkdtempSync(join(tmpdir(), "entry-"));
const token = "a".repeat(64);
const session = "b".repeat(64);
const origin = "https://team.example";
const day = 86400000;
let calls = [];
let helper = () => ({});
const path = join(folder, "entry.sock");
// A small stand-in for what the build makes.
const built = join(folder, "built");
const made = {
  "pages.json": JSON.stringify({
    script: "/_pages/pages-1.js",
    style: "/_pages/pages-2.css",
    files: ["pages-1.js", "pages-2.css", "font-3.woff2"],
    ended: ["<main>", " Your access has ended</main>"],
  }),
  "pages-1.js": "the script",
  "pages-1.js.br": "small script",
  "pages-2.css": "the style",
  "pages-2.css.br": "small style",
  "font-3.woff2": "the font",
};
mkdirSync(built);
for (const [name, text] of Object.entries(made)) writeFileSync(join(built, name), text);
const pages = load(pathToFileURL(built + "/"));
const server = entry({
  host: "team.example",
  company: 'Ж$&A<b>"&',
  pages,
  helper: async (req, sender) => {
    calls.push(req);
    return helper(req, sender);
  },
});
await new Promise((resolve) => server.listen(path, resolve));
after(() => server.close());

function send(method, url, body, headers = {}) {
  return new Promise((resolve, reject) => {
    const req = http.request(
      { socketPath: path, method, path: url, agent: false, headers },
      async (res) => {
        let text = "";
        for await (const chunk of res.setEncoding("utf8")) text += chunk;
        resolve({ status: res.statusCode, headers: res.headers, text });
      },
    );
    req.on("error", reject);
    req.end(body);
  });
}
const good = { origin, "content-type": "application/json", cookie: `x=1; __Host-team=${session}` };
async function post(url, body, headers) {
  calls = [];
  const res = await send("POST", url, JSON.stringify(body), { ...good, ...headers });
  // Accepted or refused, an answer is never kept.
  assert.equal(res.headers["cache-control"], "no-store");
  return { ...res, reply: res.text && JSON.parse(res.text) };
}

test("opening a page asks the helper nothing, and every answer keeps the strict headers", async () => {
  calls = [];
  const nonces = new Set();
  for (const [method, url, status] of [
    ["GET", "/join", 200],
    ["HEAD", "/join", 200],
    ["GET", "/team?x=1", 200],
    ["GET", "/ended", 403],
    ["POST", "/ended", 403],
    ["PUT", "/ended", 403],
    ["PUT", "/team", 405],
    ["GET", "/", 404],
    ["GET", "/join/x", 404],
  ]) {
    const { headers, text, ...res } = await send(method, url);
    assert.equal(res.status, status, method + " " + url);
    assert.equal(headers["cache-control"], "no-store");
    assert.equal(headers["referrer-policy"], "no-referrer");
    if (!headers["content-type"]) continue;
    const csp = headers["content-security-policy"];
    const [, nonce] = /script-src 'nonce-([^']+)'/.exec(csp);
    nonces.add(nonce);
    assert.equal(
      csp,
      `default-src 'none'; script-src 'nonce-${nonce}'; style-src 'nonce-${nonce}'; font-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'`,
    );
    if (method === "HEAD") continue;
    assert.ok(text.includes("Ж$&#38;A&#60;b&#62;&#34;&#38;"));
    assert.equal(text.includes("Your access has ended"), url === "/ended");
    const tags = [...text.matchAll(/<(script|style|link)[^>]*>/g)].map(([tag]) => tag);
    for (const tag of tags) assert.ok(tag.includes(`nonce="${nonce}"`));
    assert.ok(tags.some((tag) => tag.includes('href="/_pages/pages-2.css"')));
    assert.equal(tags.filter((tag) => tag.includes("src=")).length, url === "/ended" ? 0 : 1);
    assert.doesNotMatch(text, /<style| style=| class=/);
  }
  assert.equal(nonces.size, 6);
  assert.deepEqual(calls, []);
});

test("a file of the pages is answered by its exact name and may be kept", async () => {
  calls = [];
  const br = { "accept-encoding": "gzip, br" };
  for (const [url, headers, text, type, encoding, vary] of [
    [
      "pages-1.js",
      {},
      "the script",
      "text/javascript; charset=utf-8",
      undefined,
      "accept-encoding",
    ],
    [
      "pages-1.js?x=1",
      br,
      "small script",
      "text/javascript; charset=utf-8",
      "br",
      "accept-encoding",
    ],
    ["pages-2.css", br, "small style", "text/css; charset=utf-8", "br", "accept-encoding"],
    [
      "pages-2.css",
      { "accept-encoding": "br;q=0, gzip" },
      "the style",
      "text/css; charset=utf-8",
      undefined,
      "accept-encoding",
    ],
    ["font-3.woff2", br, "the font", "font/woff2", undefined, undefined],
  ])
    for (const method of ["GET", "HEAD"]) {
      const res = await send(method, "/_pages/" + url, undefined, headers);
      assert.deepEqual([res.status, res.text], [200, method === "GET" ? text : ""], url);
      assert.deepEqual(
        [
          "content-type",
          "content-length",
          "content-encoding",
          "vary",
          "cache-control",
          "x-content-type-options",
        ].map((name) => res.headers[name]),
        [type, undefined, encoding, vary, "public, max-age=31536000, immutable", "nosniff"],
      );
    }
  for (const [accepts, encoding] of [
    ["br", "br"],
    ["BR", "br"],
    ["gzip;q=0, Br ; Q=0.001", "br"],
    ["br;q=1.0,gzip;q=0", "br"],
    ["br;q=0", undefined],
    ["gzip, br;Q=0", undefined],
    ["BR ; q=0.000 , gzip", undefined],
    ["x-br", undefined],
    ["br-x, gzip", undefined],
    ["gzip;br", undefined],
    ["", undefined],
  ])
    for (const method of ["GET", "HEAD"]) {
      const headers = { "accept-encoding": accepts };
      const res = await send(method, "/_pages/pages-1.js", undefined, headers);
      const text = method === "HEAD" ? "" : encoding ? "small script" : "the script";
      assert.deepEqual([res.headers["content-encoding"], res.text], [encoding, text], accepts);
    }
  for (const [method, url] of [
    ["GET", "/_pages/"],
    ["GET", "/_pages/pages.json"],
    ["GET", "/_pages/pages-1.js.br"],
    ["GET", "/_pages/pages-1.js/"],
    ["GET", "/_pages/../entry.mjs"],
    ["GET", "/_pages/x/../pages-1.js"],
    ["GET", "/_pages/%2e%2e%2fentry.mjs"],
    ["GET", "/_pages%2Fpages-1.js"],
    ["GET", "/_pages/toString"],
    ["GET", "/pages-1.js"],
    ["POST", "/_pages/pages-1.js"],
    ["PUT", "/_pages/pages-1.js"],
    ["DELETE", "/_pages/pages-1.js"],
  ]) {
    const { status, text, headers } = await send(method, url);
    const what = method + " " + url;
    assert.deepEqual([status, text, headers["cache-control"]], [404, "", "no-store"], what);
  }
  assert.deepEqual(calls, []);
});

test("the service does not start without one of the files", () => {
  const start = () => load(pathToFileURL(built + "/"));
  for (const [name, text] of Object.entries(made)) {
    rmSync(join(built, name));
    assert.throws(start, { code: "ENOENT" }, name);
    writeFileSync(join(built, name), text);
  }
  for (const change of [{ files: ["pages-1.js"] }, { files: ["pages-2.css"] }, { ended: ["x"] }]) {
    const list = { ...JSON.parse(made["pages.json"]), ...change };
    writeFileSync(join(built, "pages.json"), JSON.stringify(list));
    assert.throws(start, /incomplete/);
  }
  writeFileSync(join(built, "pages.json"), made["pages.json"]);
  start();
});

test("only a small JSON request from the company's own page reaches the helper", async () => {
  const fine = { verb: "add", name: "Example" };
  assert.equal((await post("/team", fine)).status, 200);
  for (const [headers, status] of [
    [{ origin: "https://someone.team.example" }, 403],
    [{ origin: origin + ":8443" }, 403],
    [{ origin: "http://team.example" }, 403],
    [{ origin: "null" }, 403],
    [{ "content-type": "text/plain" }, 403],
  ]) {
    assert.equal((await post("/team", fine, headers)).status, status, JSON.stringify(headers));
    assert.deepEqual(calls, []);
  }
  const { origin: _, ...without } = good;
  assert.equal((await send("POST", "/team", JSON.stringify(fine), without)).status, 403);
  assert.equal((await post("/team", { ...fine, more: "x".repeat(2048) })).status, 413);
  assert.equal((await send("POST", "/team", "{", good)).status, 400);
  for (const body of [null, 1, "x", []]) assert.equal((await post("/team", body)).status, 400);
  assert.deepEqual(calls, []);
});

test("a link or a session of another form does not reach the helper", async () => {
  for (const invite of [undefined, "", token + "a", token.toUpperCase(), [token]]) {
    const { reply } = await post("/join", { invite });
    assert.deepEqual([reply, calls], [{ error: "Denied" }, []], JSON.stringify(invite));
  }
  for (const cookie of ["", "__Host-team=", `team=${session}`, `__Host-team=${session}x`]) {
    const { reply } = await post("/team", { verb: "list" }, { cookie });
    assert.deepEqual([reply, calls], [{ error: "Denied" }, []], cookie);
  }
  for (const verb of ["admin", "sweep", "redeem", "toString", undefined]) {
    const { reply } = await post("/team", { verb });
    assert.deepEqual([reply, calls], [{ error: "Denied" }, []], verb);
  }
});

const bounded = { timeout: 10000 };
test(
  "a field that is no text is a wrong one, and a failing request fails alone",
  bounded,
  async () => {
    const held = Promise.withResolvers();
    helper = () => held.promise;
    calls = [];
    const body = JSON.stringify({ verb: "remove", slug: "person00" });
    const waiting = send("POST", "/team", body, good);
    while (!calls.length) await new Promise((resolve) => setTimeout(resolve, 5));
    for (const value of [null, 1, true, [], ["list"], {}, { toString: 1, valueOf: 1 }]) {
      const bodies = [{ verb: value }];
      for (const name of ["slug", "name", "key"]) bodies.push({ verb: "link", [name]: value });
      for (const [url, body] of [
        ["/join", { invite: value }],
        ...bodies.map((b) => ["/team", b]),
      ]) {
        const { status, reply } = await post(url, body);
        const what = url + " " + JSON.stringify(body);
        assert.deepEqual([status, reply, calls], [400, { error: "Denied" }, []], what);
      }
    }
    helper = () => null;
    await assert.rejects(post("/team", { verb: "list" }));
    held.resolve({});
    assert.equal((await waiting).status, 200);
  },
);

test("a link leads a person to their 1ma and the administrator to Team", async () => {
  helper = () => ({ slug: "person00", code: "AB CD" });
  const person = await post("/join", { invite: token });
  assert.deepEqual(person.reply, { url: "https://person00.team.example/pair#code=AB%20CD" });
  assert.equal(person.headers["set-cookie"], undefined);
  assert.deepEqual(calls, [{ verb: "redeem", invite: token }]);
  helper = () => ({ slug: "admin000", code: "ABCD", session });
  const admin = await post("/join", { invite: token });
  // Neither the session nor the code is for the page.
  assert.equal(admin.text, '{"url":"/team"}');
  assert.deepEqual(admin.headers["set-cookie"], [
    `__Host-team=${session}; Max-Age=2592000; Path=/; Secure; HttpOnly; SameSite=Strict`,
  ]);
});

test("each button asks the helper for its own operation and nothing else", async () => {
  const extra = {
    slug: "person00",
    name: "Example",
    key: "vendor-key",
    standing: "removed",
    root: true,
    invite: token,
  };
  helper = ({ verb }) =>
    ({ open: { slug: "admin000", code: "ABCD" }, list: { admin: null, people: [], key: null } })[
      verb
    ] ?? (["add", "link"].includes(verb) ? { slug: "person00", invite: token } : {});
  for (const [verb, fields, answer] of [
    ["list", {}, { people: [], key: null }],
    ["open", {}, { url: "https://admin000.team.example/pair#code=ABCD" }],
    ["add", { name: "Example" }, { invite: `${origin}/join#${token}` }],
    ["link", { slug: "person00", standing: "removed" }, { invite: `${origin}/join#${token}` }],
    ["remove", { slug: "person00" }, {}],
    ["key", { key: "vendor-key" }, {}],
  ]) {
    const { reply } = await post("/team", { ...extra, verb });
    assert.deepEqual([calls, reply], [[{ verb, session, ...fields }], answer], verb);
  }
});

test("a new link says which row it is about", async () => {
  helper = () => ({ slug: "person00", invite: token });
  for (const standing of [undefined, null, true, "", "active", ["joined"], { joined: 1 }]) {
    const { status, reply } = await post("/team", { verb: "link", slug: "person00", standing });
    assert.deepEqual([status, reply, calls], [400, { error: "Denied" }, []], String(standing));
  }
  for (const standing of ["invited", "joined", "removed"]) {
    await post("/team", { verb: "link", slug: "person00", standing });
    assert.deepEqual(calls, [{ verb: "link", session, slug: "person00", standing }]);
  }
});

test("the page gets the people it shows, the administrator first and the removed last", async () => {
  const now = Date.now();
  const left = (eraseAt) => ({ state: "removed", removedAt: 1, eraseAt, standing: "removed" });
  const key = { provider: "Example", connected: true, lastRefused: false, limitReached: false };
  helper = () => ({
    admin: "admin000",
    key,
    people: [
      { slug: "gone0000", n: 1, name: "Last day", ...left(now + day / 2) },
      { slug: "gone0001", n: 2, name: "Just removed", ...left(now + 30 * day) },
      { slug: "gone0002", n: 3, name: "Due", ...left(now - 1) },
      { slug: "gone0003", n: 4, state: "erasing", eraseAt: now - 1, standing: "invited" },
      { slug: "going000", n: 8, name: "Not ended", ...left(now - 1), standing: "joined" },
      { slug: "gone0004", n: 5, state: "erased", eraseAt: now - 1, standing: "invited" },
      { slug: "person00", n: 6, name: "One", state: "active", signedInAt: 5, standing: "joined" },
      { slug: "admin000", n: 7, name: "Boss", state: "active", signedInAt: 5, standing: "joined" },
    ],
  });
  const { reply } = await post("/team", { verb: "list" });
  assert.deepEqual(reply, {
    key,
    // Whose access has not ended stays, whatever the date, without days.
    people: [
      { slug: "admin000", name: "Boss", admin: true, standing: "joined" },
      { slug: "going000", name: "Not ended", admin: false, standing: "joined" },
      { slug: "person00", name: "One", admin: false, standing: "joined" },
      { slug: "gone0000", name: "Last day", admin: false, standing: "removed", days: 1 },
      { slug: "gone0001", name: "Just removed", admin: false, standing: "removed", days: 30 },
    ],
  });
});

test("a failure passes in the helper's words; a lost helper is a failure too", async () => {
  for (const error of ["Denied", "Full", "Key refused", "Limit reached", "Try again in a minute"]) {
    helper = () => ({ error });
    const res = await post("/team", { verb: "list" });
    assert.deepEqual([res.status, res.reply], [400, { error }]);
  }
  helper = () => Promise.reject(new Error("secret"));
  assert.deepEqual((await post("/join", { invite: token })).reply, { error: "Unavailable" });
});

test("no more than eight requests are with the helper at once", async () => {
  const held = Promise.withResolvers();
  helper = () => held.promise;
  calls = [];
  const body = JSON.stringify({ verb: "remove", slug: "person00" });
  const waiting = Array.from({ length: 8 }, () => send("POST", "/team", body, good));
  while (calls.length < 8) await new Promise((resolve) => setTimeout(resolve, 5));
  const { text } = await send("POST", "/team", body, good);
  assert.deepEqual([text, calls.length], ['{"error":"Unavailable"}', 8]);
  held.resolve({});
  for (const { status } of await Promise.all(waiting)) assert.equal(status, 200);
  assert.equal((await send("POST", "/team", body, good)).status, 200);
});

test(
  "a request that is left ends its input, and its place is free when the helper ends",
  { timeout: 10000 },
  async (t) => {
    const socket = join(folder, "left.sock");
    const clients = [];
    // As the helper: it ends when its input does, unless the operation has begun.
    const people = createServer({ allowHalfOpen: true }, (client) => {
      clients.push(client.on("data", () => {}));
      client.gone = new Promise((resolve) => client.on("end", resolve));
    });
    await new Promise((resolve) => people.listen(socket, resolve));
    helper = (req, sender) => ask(req, sender, socket);
    const body = JSON.stringify({ verb: "open" });
    const waiting = Array.from({ length: 8 }, () => {
      const options = {
        socketPath: path,
        method: "POST",
        path: "/team",
        agent: false,
        headers: good,
      };
      const req = http.request(options).on("error", () => {});
      req.end(body);
      return req;
    });
    t.after(() => {
      for (const end of [...waiting, ...clients]) end.destroy();
      people.close();
    });
    while (clients.length < 8) await new Promise((resolve) => setTimeout(resolve, 5));
    waiting[0].destroy();
    const left = await Promise.race(clients.map((client) => client.gone.then(() => client)));
    // Its operation has begun: the process is still there, and so is its place.
    assert.equal((await send("POST", "/team", body, good)).text, '{"error":"Unavailable"}');
    left.end();
    await new Promise((resolve) => left.on("close", () => setTimeout(resolve, 20)));
    const next = send("POST", "/team", body, good);
    while (clients.length < 9) await new Promise((resolve) => setTimeout(resolve, 5));
    clients[8].end('{"slug":"admin000","code":"ABCD"}\n');
    assert.equal((await next).status, 200);
  },
);

test("one line goes to the helper's socket and one comes back", async () => {
  const socket = join(folder, "helper.sock");
  const { signal } = new AbortController();
  let answer = '{"slug":"person00"}\n';
  let got = "";
  const people = createServer((client) =>
    client.setEncoding("utf8").on("data", (chunk) => {
      got += chunk;
      if (chunk.endsWith("\n")) client.end(answer);
    }),
  );
  await new Promise((resolve) => people.listen(socket, resolve));
  assert.deepEqual(await ask({ verb: "list" }, signal, socket), { slug: "person00" });
  assert.equal(got, '{"verb":"list"}\n');
  answer = "";
  await assert.rejects(ask({ verb: "list" }, signal, socket));
  await new Promise((resolve) => people.close(resolve));
  await assert.rejects(ask({ verb: "list" }, signal, socket));
});

test("a request that is refused is answered when its body is here", async () => {
  calls = [];
  const req = http.request({
    socketPath: path,
    method: "POST",
    path: "/team",
    agent: false,
    headers: { ...good, origin: "https://someone.team.example", "content-length": 2 },
  });
  let sent = false;
  const answered = new Promise((resolve, reject) =>
    req.on("error", reject).on("response", (res) => {
      res.resume();
      resolve([res.statusCode, sent]);
    }),
  );
  req.flushHeaders();
  setTimeout(() => {
    sent = true;
    req.end("{}");
  }, 100);
  assert.deepEqual(await answered, [403, true]);
  assert.deepEqual(calls, []);
});
