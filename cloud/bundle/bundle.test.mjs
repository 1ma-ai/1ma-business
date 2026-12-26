import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import {
  existsSync,
  lstatSync,
  mkdirSync,
  mkdtempSync,
  readdirSync,
  readFileSync,
  renameSync,
  symlinkSync,
  writeFileSync,
} from "node:fs";
import { createServer } from "node:http";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { coreCommit } from "./core.mjs";
import { inventory, verify } from "./manifest.mjs";
import {
  agent,
  apply,
  checkAnonymous,
  deliver,
  dropOurs,
  model,
  unfinished,
  withAgent,
} from "./person.mjs";
import { checkPolicy, checkResponse, pluginsReady, routes } from "./policy.mjs";
import { answered } from "./telegram.mjs";

const source = "a".repeat(40);
function fixture() {
  const root = mkdtempSync(join(tmpdir(), "bundle-"));
  mkdirSync(join(root, "bin"));
  writeFileSync(join(root, "bin/node"), "a");
  symlinkSync("node", join(root, "bin/runtime"));
  return { root, manifest: { source, built: 123, files: inventory(root) } };
}

test("refuse a one-byte change and an extra file", () => {
  const { root, manifest } = fixture();
  verify(root, manifest, source);
  for (const built of [undefined, "123", 0])
    assert.throws(() => verify(root, { ...manifest, built }, source), /commit time/);
  writeFileSync(join(root, "bin/node"), "b");
  assert.throws(() => verify(root, manifest, source), /inventory/);
  writeFileSync(join(root, "bin/node"), "a");
  writeFileSync(join(root, "extra"), "");
  assert.throws(() => verify(root, manifest, source), /inventory/);
});

test("refuse a different source revision and links out of the installation", () => {
  const { root, manifest } = fixture();
  assert.throws(() => verify(root, manifest, "b".repeat(40)), /source/);
  symlinkSync("../../elsewhere", join(root, "bin/extra"));
  assert.throws(() => inventory(root), /link/);
});

test("two revisions built with one commit of core are different releases", () => {
  const { root } = fixture();
  const git = (...args) =>
    execFileSync("git", ["-C", root, "-c", "user.name=t", "-c", "user.email=t@t", ...args], {
      encoding: "utf8",
    }).trim();
  const commit = (core) => {
    git("update-index", "--add", "--cacheinfo", `160000,${core},core`);
    git("commit", "--quiet", "--allow-empty", "-m", "x");
    return git("rev-parse", "HEAD");
  };
  git("init", "--quiet");
  const [old, shared] = ["1".repeat(40), "2".repeat(40)];
  const [before, first, second] = [commit(old), commit(shared), commit(shared)];
  assert.equal(coreCommit(root, second), shared);
  for (const other of [before, first])
    assert.throws(() => coreCommit(root, other), /not the commit being released/);
  git("update-ref", "HEAD", before);
  assert.equal(coreCommit(root, before), old);
  const bundle = fixture();
  const release = { ...bundle.manifest, source: first, core: shared };
  verify(bundle.root, release, first);
  for (const other of [second, shared])
    assert.throws(() => verify(bundle.root, release, other), /source/);
});

const settings = {
  experiments: { serverRoutes: true, pluginUpdates: false, mcpGateway: false },
  requireSignIn: true,
  routes: [],
  generalSettings: {
    localNetworkEnabled: false,
    machineServerUrl: null,
    idleProviderSessionTimeoutMinutes: 5,
  },
};
const app = {
  support: { kind: "unsupported", reason: "unmanaged" },
  autoUpdate: false,
  scheduled: null,
};
const switches = { providers: false, plugins: false, otherPlugins: false };
test("read both sign-in controls and reject LAN, automatic and pending updates", () => {
  checkPolicy(settings, app, switches);
  for (const change of [
    { experiments: { ...settings.experiments, serverRoutes: false } },
    { requireSignIn: false },
    { generalSettings: { ...settings.generalSettings, idleProviderSessionTimeoutMinutes: 30 } },
    { routes: [{}] },
    { generalSettings: { localNetworkEnabled: true } },
  ])
    assert.throws(() => checkPolicy({ ...settings, ...change }, app, switches));
  for (const change of [
    { autoUpdate: true },
    { scheduled: {} },
    { support: { kind: "supported" } },
  ])
    assert.throws(() => checkPolicy(settings, { ...app, ...change }, switches));
  for (const key of Object.keys(switches))
    assert.throws(() => checkPolicy(settings, app, { ...switches, [key]: true }));
});

test("reject anonymous REST and socket success, wrong plugin responses and public data leaks", async () => {
  for (const route of routes) {
    await assert.rejects(checkResponse(route, new Response("private")));
  }
  assert.ok(routes.some((r) => r.path === "/ws"));
  assert.ok(routes.some((r) => r.path === "/api/v1/threads"));
  assert.ok(routes.some((r) => r.path.endsWith("/http/hooks")));
});

test("a reply must reach the right Telegram chat and match the requested message", () => {
  const sent = [{ params: { chat_id: 12, text: "sentinel" } }];
  assert.equal(answered(sent, 12, "sentinel"), true);
  assert.equal(answered(sent, 13, "sentinel"), false);
  assert.equal(answered(sent, 12, "other"), false);
});

test("the service refuses a missing WP2 configuration, missing launcher or fallback", async () => {
  const { provider } = await import("./provider.mjs");
  const file = join(mkdtempSync(join(tmpdir(), "worker-")), "provider.json");
  assert.throws(() => provider(file), /ENOENT/);
  for (const command of ["/missing/launcher", "opencode", "/bin/opencode"]) {
    writeFileSync(file, JSON.stringify([{ id: "opencode", command, displayName: "Worker" }]));
    assert.throws(() => provider(file));
  }
  assert.equal(
    provider(join(import.meta.dirname, "fixture/provider.json"))[0].command,
    "/usr/bin/false",
  );
});

test("bootstrap waits for settings and the end of the plugin load pass", () => {
  const embedded = ["1ma-auto-updates"];
  const running = { status: "running", hasSettings: true };
  const plugins = new Map([[embedded[0], running]]);
  assert.equal(pluginsReady(plugins, embedded), false);
  plugins.set("provider-acp", { status: "starting" });
  assert.equal(pluginsReady(plugins, embedded), false);
  plugins.set("provider-acp", { status: "running", hasSettings: false });
  assert.equal(pluginsReady(plugins, embedded), false);
  plugins.set("provider-acp", running);
  plugins.set("tasks", { status: "starting" });
  assert.equal(pluginsReady(plugins, embedded), false);
  plugins.set("tasks", { status: "disabled" });
  assert.equal(pluginsReady(plugins, embedded), true);
});

test("the launcher must return ACP version 1 and create a real session without a prompt", async () => {
  const { startSession } = await import("./worker.mjs");
  const calls = [];
  await startSession(async (id, method) => {
    calls.push(method);
    return id === 1 ? { protocolVersion: 1 } : { sessionId: "sentinel" };
  });
  assert.deepEqual(calls, ["initialize", "session/new"]);
  await assert.rejects(startSession(async () => ({ protocolVersion: 2 })));
  await assert.rejects(startSession(async () => ({ protocolVersion: 1, sessionId: "" })));
});

test("only what our start decides leaves the person's settings files", () => {
  const data = mkdtempSync(join(tmpdir(), "person-"));
  const other = "https://other.example";
  const saved = (name) => JSON.parse(readFileSync(join(data, name), "utf8"));
  writeFileSync(
    join(data, "config.json"),
    JSON.stringify({ config: { BB_APP_URL: other, BB_LOG_LEVEL: "debug" }, serverUrl: other }),
  );
  writeFileSync(
    join(data, "env.json"),
    JSON.stringify({
      env: {
        BB_APP_URL: other,
        BB_DATA_DIR: "/elsewhere",
        BB_HOST_DAEMON_PORT: "2",
        BB_SERVER_BIND_HOST: "0.0.0.0",
        BB_SERVER_PORT: "1",
        BB_SKIP_ONBOARDING: "0",
        BB_TELEMETRY: "true",
        MINE: "1",
      },
    }),
  );
  writeFileSync(join(data, "chats"), "kept");
  for (const name of ["config.json.tmp", "env.json.tmp"])
    symlinkSync(join(data, "chats"), join(data, name));
  dropOurs(data);
  assert.equal(readFileSync(join(data, "chats"), "utf8"), "kept");
  assert.deepEqual(readdirSync(data).sort(), [
    "chats",
    "config.json",
    "config.json.tmp",
    "env.json",
    "env.json.tmp",
  ]);
  assert.deepEqual(saved("config.json"), { config: { BB_LOG_LEVEL: "debug" }, serverUrl: other });
  assert.deepEqual(saved("env.json"), { env: { MINE: "1" } });
  dropOurs(mkdtempSync(join(tmpdir(), "person-")));
});

test("our agent is put back whatever the person made of the list", () => {
  const theirs = { id: "theirs", displayName: "Theirs", command: "/bin/theirs", args: [] };
  const changed = { ...agent, command: "/bin/other" };
  assert.deepEqual(
    JSON.parse(JSON.stringify(withAgent(JSON.stringify([theirs, changed, changed])))),
    [agent, theirs],
  );
  for (const broken of [undefined, "", "{", "null", "{}"])
    assert.deepEqual(withAgent(broken), [agent]);
});

test("the start waits until our agent lists its model", async () => {
  const lists = [
    { models: [], modelLoadError: { code: "failed" } },
    { models: [], modelLoadError: null },
    { models: [{ model: "company" }], modelLoadError: null },
  ];
  await model({
    plugins: {
      list: async () => ({ plugins: [{ id: "provider-acp", enabled: true }] }),
      getSettings: async () => ({ values: { customAgents: "[]" } }),
      updateSettings: async () => {},
    },
    providers: { setEnabled: async () => {}, models: async () => lists.shift() },
  });
  assert.equal(lists.length, 0);
});

test("a setting that cannot be applied does not keep the next one from it", async () => {
  const done = [];
  const steps = {
    first: async () => {
      throw new Error("refused");
    },
    second: async (sdk) => void done.push(sdk),
  };
  await apply("sdk", steps);
  assert.deepEqual(done, ["sdk"]);
});

test("a first-start default that failed is tried again, one that worked is not", async () => {
  const folder = join(mkdtempSync(join(tmpdir(), "person-")), "defaults");
  const done = [];
  let refused = true;
  const steps = {
    fails: async () => {
      if (refused) throw new Error("refused");
      done.push("fails");
    },
    works: async () => void done.push("works"),
  };
  await apply("sdk", unfinished(steps, folder));
  refused = false;
  await apply("sdk", unfinished(steps, folder));
  await apply("sdk", unfinished(steps, folder));
  assert.deepEqual(done, ["works", "fails"]);
});

test("every release brings its copy of the plugin once and takes away only older ones", async () => {
  const place = mkdtempSync(join(tmpdir(), "person-"));
  const release = join(place, "release");
  mkdirSync(join(release, "plugins/1ma-team/bin"), { recursive: true });
  writeFileSync(join(release, "plugins/1ma-team/bin/tool"), "tool");
  symlinkSync("tool", join(release, "plugins/1ma-team/bin/link"));
  const installs = [];
  let state;
  const sdk = {
    plugins: {
      list: async () => ({ plugins: state ? [{ id: "1ma-team", ...state }] : [] }),
      install: async ({ source }) => {
        installs.push(source);
        state = { source, status: "running" };
      },
    },
  };
  const data = join(place, "data");
  const own = join(data, "1ma-plugins");
  const start = (version) => {
    writeFileSync(join(release, "manifest.json"), version);
    return deliver(sdk, data, release);
  };

  await start("one");
  const [first] = readdirSync(own);
  assert.match(first, /^[0-9a-f]{16}$/);
  assert.deepEqual(installs, ["path:" + join(own, first, "1ma-team")]);
  assert.ok(lstatSync(join(own, first, "1ma-team/bin/link")).isSymbolicLink());
  assert.equal(readFileSync(join(own, first, "1ma-team/bin/link"), "utf8"), "tool");
  await start("one");
  assert.equal(installs.length, 1);
  state.status = "failed";
  await start("one");
  assert.equal(installs.length, 2);

  // Beside the copies: another's name, a file, a link, and a copy that was cut off.
  const outside = join(place, "outside");
  mkdirSync(outside);
  writeFileSync(join(outside, "kept"), "");
  mkdirSync(join(own, "notes"));
  writeFileSync(join(own, "a".repeat(16)), "");
  symlinkSync(outside, join(own, "b".repeat(16)));
  mkdirSync(join(own, "c".repeat(16) + ".part"));
  await start("two");
  const left = readdirSync(own);
  const second = left.find((name) => installs[2] === "path:" + join(own, name, "1ma-team"));
  assert.deepEqual(left, [second, "notes", "a".repeat(16), "b".repeat(16)].sort());
  assert.ok(existsSync(join(outside, "kept")));

  renameSync(own, join(place, "moved"));
  symlinkSync(outside, own);
  await assert.rejects(start("three"));
  assert.deepEqual(readdirSync(outside), ["kept"]);
  assert.equal(installs.length, 3);
});

test("only 401 for a request and for a WebSocket passes the sign-in check", async () => {
  let [rest, socket] = [401, 401];
  const server = createServer((req, res) => res.writeHead(rest).end());
  server.on("upgrade", (req, client) => client.end(`HTTP/1.1 ${socket} X\r\n\r\n`));
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  const base = "http://127.0.0.1:" + server.address().port;
  try {
    await checkAnonymous(base, 1000);
    for ([rest, socket] of [
      [200, 401],
      [401, 101],
      [302, 401],
      [500, 401],
    ])
      await assert.rejects(checkAnonymous(base, 1000), /was not refused/);
  } finally {
    server.closeAllConnections();
    server.close();
  }
  await assert.rejects(checkAnonymous(base, 1), /got no answer/);
});
