// Runs as root on a disposable GitHub machine, prepared by person.sh, or by the
// provisioning drill for "company". The model is a stand-in, the rest is real.
import assert from "node:assert/strict";
import { execFile, execFileSync, spawn } from "node:child_process";
import { createHash } from "node:crypto";
import {
  chownSync,
  existsSync,
  mkdirSync,
  readdirSync,
  readFileSync,
  writeFileSync,
} from "node:fs";
import http from "node:http";
import https from "node:https";
import { connect } from "node:net";
import { setTimeout as sleep } from "node:timers/promises";
import { promisify } from "node:util";

assert.equal(process.env.GITHUB_ACTIONS, "true");
const company = process.argv[2] === "company";
const root = "/opt/company/service";
const keys = "/run/1ma-keys/";
const host = readFileSync("/etc/1ma-people/host", "utf8").trim();
const run = promisify(execFile);
const systemctl = (...args) => execFileSync("systemctl", args, { encoding: "utf8" }).trim();
const unit = (slug) => "1ma-person@" + slug + ".service";
const homeOf = (slug) => "/var/lib/1ma-homes/" + slug;
const until = async (what, ms, check) => {
  for (const end = Date.now() + ms; Date.now() < end; await sleep(250)) {
    const value = await check().catch(() => {});
    if (value) return value;
  }
  assert.fail("no " + what + " in time");
};
let part = "";
const proof = async (name, action) => {
  part = name;
  await action();
  console.log("proved: " + name);
};

async function people(request) {
  const running = run(root + "/bin/node", [root + "/cloud/people/people.mjs"]);
  running.child.stdin.end(JSON.stringify(request) + "\n");
  const reply = JSON.parse((await running).stdout);
  // The sweep of every few minutes holds the lock.
  if (reply.error?.startsWith("Updating")) return sleep(1000).then(() => people(request));
  assert.equal(reply.error, undefined, request.verb + ": " + reply.error);
  return reply;
}

// What the person or their agent can do: their account, inside their unit.
async function inside(slug, source) {
  const pid = systemctl("show", "-p", "MainPID", "--value", unit(slug));
  const running = run("nsenter", [
    "-t",
    pid,
    "-m",
    "-n",
    "env",
    "-i",
    "-C",
    "/opt/1ma",
    "PATH=/opt/1ma/bin:/usr/bin:/bin",
    "HOME=" + homeOf(slug),
    "BB_DATA_DIR=" + homeOf(slug) + "/data",
    "setpriv",
    "--no-new-privs",
    "--clear-groups",
    "--reuid",
    "1ma-p-" + slug,
    "--regid",
    "1ma-p-" + slug,
    "node",
    "--input-type=module",
    "-",
  ]);
  // A unit that is not running ends this before it has read anything.
  running.child.stdin.on("error", () => {});
  running.child.stdin.end(source);
  return (await running).stdout;
}
const sdk = `import { BBSdk } from "bb-app";
import { writeFileSync } from "node:fs";
const sdk = new BBSdk({ baseUrl: "http://127.0.0.1:38886" });
const data = process.env.BB_DATA_DIR;
const refused = (action) => action.then(() => "done", () => "refused");\n`;
const access = (slug, action) =>
  inside(
    slug,
    `process.argv[2] = ${JSON.stringify(action)}; await import("/opt/1ma/cloud/people/access.mjs");`,
  );

function answer(req, res) {
  let text = "";
  req.on("data", (chunk) => (text += chunk));
  req.on("end", () => {
    const body = JSON.parse(text);
    const who = existsSync(keys)
      ? readdirSync(keys).find(
          (slug) => req.headers.authorization === "Bearer " + readFileSync(keys + slug, "utf8"),
        )
      : undefined;
    if (!who && !company) return res.writeHead(401).end();
    asked.push(who);
    const last = body.messages.at(-1);
    const said = [last.content]
      .flat()
      .map((p) => p?.text ?? p)
      .join("\n");
    const order = /run: (.+)/.exec(said)?.[1];
    const call =
      last.role === "user" && order && body.tools?.some((t) => t.function.name === "shell");
    const message = {
      role: "assistant",
      content: call ? "" : last.role === "tool" ? "done: " + said.trim() : "hello from the model",
      ...(call && {
        tool_calls: [
          {
            index: 0,
            id: "call_" + asked.length,
            type: "function",
            function: {
              name: "shell",
              arguments: JSON.stringify({ command: order, description: "Run the command" }),
            },
          },
        ],
      }),
    };
    const finish_reason = call ? "tool_calls" : "stop";
    const usage = { prompt_tokens: 10, completion_tokens: 5, total_tokens: 15 };
    const base = { id: "drill", created: 1, model: body.model };
    if (!body.stream) {
      res.setHeader("content-type", "application/json");
      return res.end(
        JSON.stringify({ ...base, choices: [{ index: 0, message, finish_reason }], usage }),
      );
    }
    res.setHeader("content-type", "text/event-stream");
    for (const part of [
      { choices: [{ index: 0, delta: message, finish_reason: null }] },
      { choices: [{ index: 0, delta: {}, finish_reason }] },
      { choices: [], usage },
    ])
      res.write("data: " + JSON.stringify({ ...base, ...part }) + "\n\n");
    res.end("data: [DONE]\n\n");
  });
}
const asked = [];

// A client behind the door, the way the company's web server will forward it.
const headers = (slug, cookie) => ({
  host: slug + "." + host,
  "x-forwarded-proto": "https",
  origin: `https://${slug}.${host}`,
  ...(cookie && { cookie }),
});
function door(slug, path, { method = "GET", cookie, body, ...extra } = {}) {
  return new Promise((resolve, reject) => {
    const req = http.request({
      socketPath: "/run/1ma-door/" + slug + ".sock",
      path,
      method,
      headers: {
        ...headers(slug, cookie),
        ...(body && { "content-type": "application/json" }),
        ...extra.headers,
      },
    });
    req.setTimeout(20000, () => req.destroy(new Error("door timeout")));
    req.on("error", reject);
    req.on("upgrade", (res, socket) => resolve({ status: res.statusCode, socket }));
    req.on("response", (res) => {
      let text = "";
      res.on("data", (chunk) => (text += chunk));
      res.on("error", reject);
      res.on("end", () => resolve({ status: res.statusCode, headers: res.headers, text }));
    });
    req.end(body && JSON.stringify(body));
  });
}
const websocket = (slug, cookie) =>
  door(slug, "/ws", {
    cookie,
    headers: {
      connection: "Upgrade",
      upgrade: "websocket",
      "sec-websocket-version": "13",
      "sec-websocket-key": "ZHJpbGwtZHJpbGwtZHJpbA==",
    },
  });
async function api(slug, cookie, path, body, method = body ? "POST" : "GET") {
  const res = await door(slug, "/api/v1" + path, { method, cookie, body });
  assert.ok(res.status < 300, `${method} ${path}: ${res.status} ${res.text.slice(0, 400)}`);
  return JSON.parse(res.text);
}
async function signIn(slug, code) {
  const res = await door(slug, "/api/v1/access/pairings/redeem", {
    method: "POST",
    body: { kind: "browser", code },
  });
  assert.ok(res.status < 300, "sign-in with the code: " + res.status + " " + res.text);
  return res.headers["set-cookie"][0].split(";")[0];
}
async function chat(slug, cookie, text) {
  const thread = await api(slug, cookie, "/threads", {
    projectId: "proj_personal",
    origin: "app",
    input: [{ type: "text", text, mentions: [] }],
    permissionMode: "full",
    environment: { type: "project-default" },
  });
  let seen;
  const output = await until("answer in a chat of " + slug, 90000, async () => {
    seen = await api(slug, cookie, "/threads/" + thread.id);
    if (seen.status === "error") {
      const events = await api(slug, cookie, `/threads/${thread.id}/events`);
      for (const event of events.filter((e) => /error|failed/.test(JSON.stringify(e))))
        console.log("chat failed:", JSON.stringify(event).slice(0, 1500));
      return "failed";
    }
    return (await api(slug, cookie, `/threads/${thread.id}/output`)).output;
  }).catch((error) => {
    console.log("chat ended as", seen?.status, "after", asked.length, "model calls");
    throw error;
  });
  return { id: thread.id, output };
}

async function browser(slug, code) {
  const { chromium } = await import(process.env.TMPDIR + "/node_modules/playwright/index.mjs");
  const socketPath = "/run/1ma-door/" + slug + ".sock";
  const front = https.createServer({
    key: readFileSync(process.env.TMPDIR + "/door.key"),
    cert: readFileSync(process.env.TMPDIR + "/door.crt"),
  });
  const forward = (req) =>
    http.request({
      socketPath,
      path: req.url,
      method: req.method,
      headers: { ...req.headers, "x-forwarded-proto": "https" },
    });
  front.on("request", (req, res) => {
    const up = forward(req);
    up.on("response", (reply) => {
      res.writeHead(reply.statusCode, reply.headers);
      reply.pipe(res);
    });
    up.on("error", () => res.destroy());
    req.pipe(up);
  });
  front.on("upgrade", (req, client) => {
    const up = forward(req);
    up.on("upgrade", (reply, server) => {
      client.write(
        "HTTP/1.1 101 Switching Protocols\r\n" +
          Object.entries(reply.headers)
            .map(([k, v]) => k + ": " + v + "\r\n")
            .join("") +
          "\r\n",
      );
      server.pipe(client).pipe(server);
      server.on("error", () => client.destroy());
      client.on("error", () => server.destroy());
    });
    up.on("response", () => client.destroy());
    up.on("error", () => client.destroy());
    up.end();
  });
  await new Promise((resolve) => front.listen(443, "127.0.0.1", resolve));
  const chrome = await chromium.launch({
    chromiumSandbox: false,
    // Its pages run without root's rights and cannot use our private folder.
    env: { ...process.env, TMPDIR: "/tmp" },
    args: ["--host-resolver-rules=MAP *." + host + " 127.0.0.1"],
  });
  try {
    const context = await chrome.newContext({ ignoreHTTPSErrors: true });
    const page = await context.newPage();
    const address = `https://${slug}.${host}`;
    await page.goto(address + "/pair#code=" + code);
    await page.waitForURL(address + "/", { timeout: 30000 });
    for (const [name, width, height] of [
      ["desktop", 1440, 900],
      ["phone", 390, 844],
    ]) {
      await page.setViewportSize({ width, height });
      await page.reload({ waitUntil: "load" });
      await page
        .getByText(/company/i)
        .first()
        .waitFor({ timeout: 30000 })
        .catch(() => console.log("no model name on the screen"));
      await sleep(1000);
      await page.screenshot({ path: `${process.env.RUNNER_TEMP}/screens/${name}.png` });
    }
    const cookies = await context.cookies();
    assert.ok(
      cookies.every((c) => c.secure && c.httpOnly),
      "a cookie that is not secure",
    );
    return cookies.map((c) => c.name + "=" + c.value).join("; ");
  } finally {
    await chrome.close();
    front.closeAllConnections();
    front.close();
  }
}

const memory = (slug) =>
  Math.round(systemctl("show", "-p", "MemoryCurrent", "--value", unit(slug)) / 2 ** 20);
const seconds = (since) => ((Date.now() - since) / 1000).toFixed(1);

async function companyServer() {
  let slug;
  await proof("one person on a company server", async () => {
    const boss = await people({ verb: "admin", name: "Boss" });
    slug = boss.slug;
    // What the helper will do itself with package 5: tell the gateway whose key it is.
    const gateway = Number(execFileSync("id", ["-g", "1ma-proxy"], { encoding: "utf8" }));
    const known = "/run/1ma-model-people";
    mkdirSync(known, { recursive: true, mode: 0o750 });
    chownSync(known, 0, gateway);
    const file =
      known +
      "/" +
      createHash("sha256")
        .update(readFileSync(keys + slug))
        .digest("hex");
    writeFileSync(file, slug, { mode: 0o640 });
    chownSync(file, 0, gateway);
    const { code } = await people({ verb: "redeem", invite: boss.invite });
    await access(slug, "health");
    const cookie = await signIn(slug, code);
    const { output } = await chat(slug, cookie, "Hello");
    assert.equal(output, "hello from the model");
    console.log("memory of the person's unit, MiB:", memory(slug));
  });
  await proof("bots' OpenCode is closed to the company's service", async () => {
    for (const file of ["/opt/company/worker/opencode", "/opt/1ma-worker/opencode"])
      await assert.rejects(
        run("setpriv", [
          "--reuid=cloud-service",
          "--regid=cloud-service",
          "--init-groups",
          "test",
          "-x",
          file,
        ]),
      );
  });
}

async function twoPeople() {
  let started = Date.now();
  const admin = await people({ verb: "admin", name: "Boss" });
  console.log("seconds until the administrator is ready:", seconds(started));
  const boss = admin.slug;
  const first = await people({ verb: "redeem", invite: admin.invite });
  const { session } = first;
  const bossCookie = await signIn(boss, first.code);
  started = Date.now();
  const added = await people({ verb: "add", name: "Worker", session });
  console.log("seconds until the person is ready:", seconds(started));
  const slug = added.slug;
  let cookie, thread;

  await proof("sign-in through the door", async () => {
    assert.equal((await door(slug, "/api/v1/threads")).status, 401);
    const { code } = await people({ verb: "redeem", invite: added.invite });
    cookie = await browser(slug, code);
    assert.equal((await api(slug, cookie, "/access/session")).via, "credential");
    assert.equal(
      (await door(slug, "/api/v1/threads", { headers: { host: "other.example" } })).status,
      403,
    );
  });

  await proof("a chat with a tool call in the own home", async () => {
    thread = await chat(slug, cookie, 'run: echo mine > "$HOME/note" && echo written');
    assert.match(thread.output, /^done: [^]*written/);
    assert.equal(readFileSync(homeOf(slug) + "/note", "utf8"), "mine\n");
    assert.ok(asked.length > 1 && asked.every((who) => who === slug));
  });

  await proof("the other person sees none of it", async () => {
    assert.ok(
      !(await door(boss, "/api/v1/threads", { cookie: bossCookie })).text.includes(thread.id),
    );
    assert.equal((await door(boss, "/api/v1/threads", { cookie })).status, 401);
    const other = await chat(boss, bossCookie, `run: cat ${homeOf(slug)}/note; echo tried`);
    assert.match(other.output, /tried/);
    assert.doesNotMatch(other.output, /mine/);
    assert.equal(asked.at(-1), boss);
  });

  await proof("the agent reads no other model key", async () => {
    const places = "/run /etc /opt/1ma-worker /opt/company /var/lib /proc/[0-9]*/environ";
    // The chat keeps this command in the home, so the pattern must not match itself.
    await chat(
      slug,
      cookie,
      `run: grep -rsHaoE "[0-9a-f]{64}|key-of-the-[b]ots" ${places} > "$HOME/keys"; echo looked`,
    );
    const found = readFileSync(homeOf(slug) + "/keys", "utf8");
    const none = (secret, whose) => {
      const places = found.split("\n").filter((line) => line.endsWith(":" + secret));
      assert.ok(!places.length, whose + " in " + places.map((line) => line.split(":")[0]));
    };
    const key = (who) => readFileSync(keys + who, "utf8");
    assert.ok(found.includes(key(slug)), "the search does not find the own key");
    none(key(boss), "the other person's key");
    none("key-of-the-bots", "the bots' key");
  });

  await proof("the sign-in holds against its owner", async () => {
    const seen = new Set();
    let watch = true;
    const watching = (async () => {
      for (; watch; await sleep(100)) {
        const { status } = await door(slug, "/api/v1/threads").catch(() => ({ status: "none" }));
        const socket = await websocket(slug).catch(() => ({ status: "none" }));
        socket.socket?.destroy();
        seen.add(status).add(socket.status);
      }
    })();
    try {
      await inside(
        slug,
        sdk +
          `
        await refused(sdk.experimental_access.setRequireSignIn({ enabled: false }));
        await refused(sdk.system.updateExperiments({ serverRoutes: false }));
        const { generalSettings } = await sdk.system.config();
        await sdk.system.updateGeneralSettings({ ...generalSettings, idleProviderSessionTimeoutMinutes: 60 });
        await sdk.plugins.disable({ pluginId: "1ma-theme" });
        await sdk.plugins.updateSettings({ pluginId: "provider-acp", values: { customAgents: "[]" } });
        await sdk.plugins.disable({ pluginId: "provider-acp" });
        const other = "https://other.example";
        writeFileSync(data + "/.env", "BB_APP_URL=" + other + "\\nBB_LOG_LEVEL=debug\\n");
        writeFileSync(data + "/config.json", JSON.stringify({ config: { BB_APP_URL: other, BB_LOG_LEVEL: "debug" } }));
        writeFileSync(data + "/env.json", JSON.stringify({ env: { BB_APP_URL: other, BB_SERVER_PORT: "38999", BB_HOST_DAEMON_PORT: "38998", MINE: "kept" } }));`,
      );
      await sleep(2000);
      systemctl("restart", unit(slug));
      await until("complete start", 90000, async () => {
        await access(slug, "health");
        return true;
      });
      await sleep(1000);
    } finally {
      watch = false;
      await watching;
    }
    seen.delete("none");
    assert.deepEqual([...seen], [401], "anonymous requests: " + [...seen]);
  });

  await proof("a changed 1ma starts with ours in place and theirs kept", async () => {
    assert.equal((await api(slug, cookie, "/access/session")).via, "credential");
    const state = JSON.parse(
      await inside(
        slug,
        sdk +
          `
      const { plugins } = await sdk.plugins.list();
      const on = (id) => plugins.find((p) => p.id === id).enabled;
      const config = await sdk.system.config();
      console.log(JSON.stringify({ theme: on("1ma-theme"), acp: on("provider-acp"),
        idle: config.generalSettings.idleProviderSessionTimeoutMinutes,
        updates: config.experiments.pluginUpdates }));`,
      ),
    );
    assert.deepEqual(state, { theme: false, acp: true, idle: 5, updates: false });
    assert.deepEqual(JSON.parse(readFileSync(homeOf(slug) + "/data/env.json")), {
      env: { MINE: "kept" },
    });
    assert.deepEqual(JSON.parse(readFileSync(homeOf(slug) + "/data/config.json")), {
      config: { BB_LOG_LEVEL: "debug" },
    });
    assert.equal(
      (await api(slug, cookie, "/threads/" + thread.id + "/output")).output,
      thread.output,
    );
    // They chose no default after ours went away, so the chat names it.
    const model = await chat(slug, cookie, "Hello");
    assert.equal(model.output, "hello from the model");
  });

  await proof("a new link ends every way in", async () => {
    const code = await access(slug, "mint");
    const live = await websocket(slug, cookie);
    assert.equal(live.status, 101);
    const closed = new Promise((resolve) => live.socket.once("close", () => resolve(true)));
    live.socket.on("error", () => {});
    live.socket.resume();
    const plugin = await inside(
      slug,
      sdk +
        `
      await sdk.plugins.install({ source: "builtin:tasks" });
      const { readFileSync } = await import("node:fs");
      const local = readFileSync(data + "/local-access-token", "utf8").trim();
      const res = await fetch("http://127.0.0.1:38886/api/v1/plugins/tasks/token", {
        method: "POST", headers: { authorization: "Bearer bbl_" + local, "content-type": "application/json" }, body: "{}" });
      console.log(JSON.stringify({ local, token: (await res.json()).token }));`,
    );
    const { local, token } = JSON.parse(plugin);
    const upload = () =>
      door(slug, "/api/v1/plugins/tasks/http/attachments/upload", {
        method: "POST",
        body: {},
        headers: { "x-bb-plugin-token": token },
      });
    assert.equal((await upload()).status, 400, "the plugin's token does not work before");
    const byToken = () =>
      inside(
        slug,
        `const res = await fetch("http://127.0.0.1:38886/api/v1/threads",
        { headers: { authorization: "Bearer bbl_${local}" } }); console.log(res.status);`,
      );
    assert.equal((await byToken()).trim(), "200");

    const { invite } = await people({ verb: "link", slug, session });
    assert.ok(await Promise.race([closed, sleep(1000)]), "the open WebSocket lives");
    assert.equal(
      (await door(slug, "/api/v1/threads", { cookie })).status,
      401,
      "the old cookie lives",
    );
    assert.equal(
      (
        await door(slug, "/api/v1/access/pairings/redeem", {
          method: "POST",
          body: { kind: "browser", code },
        })
      ).status >= 400,
      true,
      "the unused code lives",
    );
    assert.equal((await byToken()).trim(), "401", "the old local token lives");
    assert.equal((await upload()).status, 401, "the plugin's token lives");
    const again = await people({ verb: "redeem", invite });
    cookie = await signIn(slug, again.code);
    assert.equal(
      (await api(slug, cookie, "/threads/" + thread.id + "/output")).output,
      thread.output,
    );
  });

  await proof("the journal holds no content", async () => {
    const lines = execFileSync("journalctl", ["-b", "-o", "cat", "-u", unit(slug)], {
      encoding: "utf8",
    });
    assert.doesNotMatch(lines, /[\w-]{43}|"|other\.example/);
    for (const line of lines.split("\n").filter((l) => l.startsWith("1ma: ")))
      console.log("journal:", line);
  });

  if (process.env.REST) {
    await sleep(Number(process.env.REST) * 1000);
    console.log("memory at rest, MiB:", memory(slug), "and", memory(boss));
  }

  await proof("removed", async () => {
    const id = execFileSync("id", ["-u", "1ma-p-" + slug], { encoding: "utf8" }).trim();
    // Killed, this process stays listed until its parent ends.
    spawn("sh", ["-c", `setpriv --reuid ${id} --clear-groups sleep 600 & exec sleep 4`]);
    await until("process of the person", 2000, () => run("pgrep", ["-u", id, "-x", "sleep"]));
    started = Date.now();
    await people({ verb: "remove", slug, session });
    console.log("seconds to stop:", seconds(started));
    await assert.rejects(run("systemctl", ["is-active", unit(slug)]));
    await assert.rejects(run("pgrep", ["-u", id]));
    await assert.rejects(
      new Promise((resolve, reject) => {
        connect("/run/1ma-door/" + slug + ".sock")
          .on("connect", resolve)
          .on("error", reject);
      }),
    );
    assert.equal((await door(boss, "/api/v1/threads", { cookie: bossCookie })).status, 200);
  });
}

const model = company
  ? https.createServer(
      { key: readFileSync("/opt/test-key.pem"), cert: readFileSync("/opt/cert.pem") },
      answer,
    )
  : http.createServer(answer);
await new Promise((resolve) => model.listen(company ? 18444 : 18443, "127.0.0.1", resolve));
let failed = false;
try {
  await (company ? companyServer() : twoPeople());
} catch (error) {
  console.log("FAILED: " + part + ": " + error.message);
  failed = true;
}
// A failed proof can leave a connection open that would keep this process.
process.exit(failed ? 1 : 0);
