import { test } from "node:test";
import assert from "node:assert/strict";
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { tmpdir } from "node:os";
import { createServer } from "node:http";
import { connect } from "node:net";
import { once } from "node:events";
import { Controller, operation } from "../controller/controller.mjs";
import { FakeHosting, config, desired, seed } from "./fake.mjs";
import { Hetzner } from "./hetzner.mjs";
import { assistantVersion } from "./operations.mjs";

const company = "lipa";
const health = {
  time: 23,
  overall: "ok",
  checks: Object.fromEntries(
    ["server", "proxy", "key", "budget", "telegram", "disk", "memory", "backup"].map((k) => [
      k,
      { code: "ok", message: "MESSAGE_SENTINEL" },
    ]),
  ),
  lastRepair: { unit: "company.service", time: 19, fixed: true, name: "NAME_SENTINEL" },
  key: "KEY_SENTINEL",
};
function setup(t, execute) {
  const fake = new FakeHosting();
  const controller = new Controller({
    file: ":memory:",
    desired,
    hosting: new Hetzner(config, fake.call.bind(fake)),
    register: async (o) => (o.company === company ? config.key : config.key.replaceAll("A", "B")),
    install: async () => {},
    execute: (order, body) =>
      body.op === "connect"
        ? { pairCode: "pair 999999", username: "team_bot" }
        : execute(order, body),
  });
  seed(controller);
  t.after(() => controller.close());
  const request = (op, extra = {}) => controller.request({ company, op, ...extra });
  async function create(id = company) {
    await request("create", {
      company: id,
      requestId: "order-" + id,
      cents: 899,
      phone: "+10000000000",
    });
    await controller.tick();
    assert.equal(controller.get(id).state, "active");
  }
  return { request, create, controller, fake };
}
test("typed fleet operations reject unknown fields on both sides, including managed overrides", async () => {
  const bodies = [
    { op: "exec" },
    { op: "restart", unit: "other" },
    { op: "change_responsible", phone: "bad" },
    { op: "change_responsible", phone: "+10000000000", timezone: "UTC" },
    { op: "change_responsible", phone: "+10000000000", request: 5 },
    { op: "access", port: 80 },
    { op: "diagnostics", lines: 51 },
    { op: "pause", paused: false },
    { op: "restore_settings", settings: {}, template: "v1" },
  ];
  for (const input of bodies) assert.throws(() => operation({ ...input, company }));
  assert.equal(operation({ op: "restart", company }).op, "restart");
  const { forced } = await import("./operations.mjs");
  for (const body of [
    ...bodies.slice(0, -1),
    { op: "connect", phone: "+10000000000", timezone: "Europe/Unknown" },
    { op: "restore_settings", settings: { shell: true }, template: "v1" },
  ])
    assert.throws(() => forced(body));
  assert.deepEqual(forced({ op: "pause" }), { op: "pause" });
});
test("VM only emits bounded health fields and classified journal entries", async () => {
  const { readHealth, diagnostics } = await import("./vm.mjs");
  const path = join(tmpdir(), "status.json");
  assert.equal(readHealth(path), "unknown");
  writeFileSync(path, JSON.stringify(health));
  assert.equal(readHealth(path).time, 23);
  assert.doesNotMatch(JSON.stringify(readHealth(path)), /SENTINEL/);
  for (const value of [
    "{",
    " ".repeat(20000) + JSON.stringify(health),
    JSON.stringify({ ...health, overall: "TOKEN_SENTINEL" }),
  ]) {
    writeFileSync(path, value);
    assert.equal(readHealth(path), "unknown");
  }
  const report = diagnostics(1, (cmd) =>
    cmd === "systemctl"
      ? "ActiveState=active\nNRestarts=3\n"
      : JSON.stringify({
          _SYSTEMD_UNIT: "company.service",
          PRIORITY: "3",
          MESSAGE: "TOKEN_SENTINEL",
          SYSLOG_IDENTIFIER: "NAME_SENTINEL",
        }),
  );
  assert.equal(report.units[0].restarts, 3);
  assert.deepEqual(report.errors, [{ unit: "company.service", code: "error" }]);
  assert.doesNotMatch(JSON.stringify(report), /SENTINEL/);
});
test("controller binds the host and generation, bounds results, audits once even on refusal", async (t) => {
  const seen = [];
  const { controller, create, request, fake } = setup(t, async (order, body) => {
    seen.push({ order, body });
    if (body.op === "restart") throw Error("TOKEN_SENTINEL");
    if (body.op === "status") return { release: desired.release, health, token: "TOKEN_SENTINEL" };
    if (body.op === "diagnostics")
      return {
        units: [{ unit: "company.service", state: "active", restarts: 0, name: "NAME_SENTINEL" }],
        errors: [{ unit: "company.service", code: "error", text: "MESSAGE_SENTINEL" }],
      };
    if (body.op === "change_responsible") return { pairCode: "pair 123456" };
    if (body.op === "restore_settings") return { changed: ["template", "people-units"] };
    return { ok: true };
  });
  await create();
  await create("other");
  const result = await request("status");
  assert.equal(result.release, desired.release);
  assert.equal(result.vm, "running");
  assert.equal(result.health.overall, "ok");
  const logs = await request("diagnostics", { lines: 1 });
  assert.equal(logs.errors.length, 1);
  assert.doesNotMatch(JSON.stringify([result, logs]), /SENTINEL/);
  for (const op of ["pause", "resume"]) assert.equal((await request(op)).ok, true);
  assert.deepEqual((await request("restore_settings")).changed, ["template", "people-units"]);
  assert.equal(
    (await request("change_responsible", { phone: "+10000000000" })).pairCode,
    "pair 123456",
  );
  assert.equal((await request("restart")).reason, "unavailable");
  await assert.rejects(request("exec_SENTINEL"));
  fake.servers[0].labels.generation = "unknown";
  assert.equal((await request("pause")).reason, "unavailable");
  assert.equal((await request("status")).vm, "unknown");
  assert.equal(seen.length, 7);
  for (const { order } of seen) assert.equal(order.hostKey, config.key);
  assert.equal(seen[4].body.template, "v1");
  const audit = controller.db.prepare("select * from audit").all();
  assert.equal(audit.length, 12);
  assert.deepEqual(Object.keys(audit[0]).sort(), ["actor", "at", "company", "op", "result"]);
  assert.doesNotMatch(JSON.stringify(audit), /SENTINEL|123456|10000000000/);
  assert.equal(audit.at(-1).result, "unavailable");
});
test("SSH uses only the target pin and identity, never an address from arguments", async () => {
  const { pinned } = await import("./transport.mjs");
  const target = { ip: "127.0.0.1", hostKey: config.key, generation: "a".repeat(32) };
  await pinned("identity-a", target, async (args) => {
    const file = args.find((a) => a.startsWith("UserKnownHostsFile=")).split("=")[1];
    assert.equal(readFileSync(file, "utf8"), target.ip + " " + config.key + "\n");
    assert.ok(args.includes("StrictHostKeyChecking=yes"));
    assert.ok(args.includes("GlobalKnownHostsFile=/dev/null"));
    assert.ok(args.includes("identity-a"));
    assert.ok(args.includes("cloud-operator@" + target.ip));
  });
  await assert.rejects(
    pinned("identity-a", { ...target, hostKey: config.key + "\nsecond" }, () => assert.fail()),
  );
});
test("forward conveys no sign-in, closes live sockets and refuses a public endpoint", async (t) => {
  const { forward } = await import("./transport.mjs");
  let status = 401;
  const service = createServer((req, res) => {
    assert.equal(req.headers.authorization, undefined);
    res.writeHead(status);
    res.end();
  });
  service.listen(0, "127.0.0.1");
  await once(service, "listening");
  t.after(() => service.close());
  const open = () =>
    forward((socket) => {
      const dest = connect(service.address().port, "127.0.0.1");
      socket.pipe(dest).pipe(socket);
      socket.on("close", () => dest.destroy());
    });
  const session = await open();
  t.after(() => session.close());
  const response = await fetch("http://127.0.0.1:" + session.port + "/api/v1/threads");
  assert.equal(response.status, 401);
  const live = connect(session.port, "127.0.0.1");
  await once(live, "connect");
  const closed = once(live, "close");
  session.close();
  await closed;
  status = 200;
  await assert.rejects(open());
});
test("managed restore applies only pinned values and detects actual changes", async () => {
  const { manage } = await import("./vm.mjs");
  const settings = {
    "1ma-bots": { chainLetters: 2, pauseRoutines: true },
    "1ma-auto-updates": { plugins: true },
    "provider-acp": {},
  };
  let version = null;
  const timezone = "America/New_York";
  const sdk = {
    plugins: {
      getSettings: ({ pluginId }) => ({ values: settings[pluginId] }),
      updateSettings: ({ pluginId, values }) => Object.assign(settings[pluginId], values),
      callRpc: ({ method, input }) => {
        if (method === "bots.v2.list") return { bots: version ? [{ id: "fixture" }] : [] };
        if (method === "bots.v2.exportPackage") return { id: "team-assistant", version, timezone };
        assert.equal(method, "bots.v2.importPackage");
        if (version) assert.deepEqual(input, { package: "team-assistant", timezone });
        version = assistantVersion;
        return { version, conflicts: [] };
      },
    },
  };
  const input = { op: "restore_settings", settings: { chainLetters: 4 }, template: "v1" };
  assert.deepEqual((await manage(input, sdk, [])).changed, [
    "1ma-auto-updates",
    "provider-acp",
    "1ma-bots",
    "template",
  ]);
  assert.equal(settings["1ma-bots"].pauseRoutines, true);
  const { forced } = await import("./operations.mjs");
  const template = (number) => forced({ ...input, template: "v" + number });
  const current = template(assistantVersion);
  assert.deepEqual(await manage(current, sdk, []), { changed: [] });
  for (let previous = 1; previous < assistantVersion; previous++) {
    version = previous;
    assert.deepEqual(await manage(template(previous), sdk, []), { changed: ["template"] });
    assert.deepEqual(await manage(current, sdk, []), { changed: [] });
  }
  for (const wrong of [0, assistantVersion + 1, "", "x"]) assert.throws(() => template(wrong));
  version = assistantVersion + 1;
  await assert.rejects(manage(current, sdk, []));
});
test("the assistant a company gets is the one in the open part", () => {
  const source = new URL("../../core/plugins/1ma-bots/src/packages.ts", import.meta.url);
  const [, version] = /id: "team-assistant",\s+version: (\d+),/u.exec(readFileSync(source, "utf8"));
  assert.equal(assistantVersion, Number(version));
});
test("connect imports the new company's time zone alongside the bundled template", async () => {
  const { manage } = await import("./vm.mjs");
  const file = join(tmpdir(), "connect.env");
  let installed;
  const sdk = {
    hosts: { list: () => [{ id: "host", status: "connected" }] },
    projects: {
      list: () => [{ id: "team", sources: [{ hostId: "host", path: "/var/lib/1ma/team" }] }],
    },
    plugins: {
      callRpc: ({ method, input }) => {
        if (method === "bots.v2.list") return { bots: installed ? [{ id: "fixture" }] : [] };
        if (method === "bots.v2.importPackage") {
          installed = input;
          return { version: assistantVersion, conflicts: [] };
        }
        if (method === "bots.v2.telegramPrepare") return { file, ticket: "fixture" };
        assert.equal(method, "bots.v2.telegramProvision");
        return { pairCode: "pair 123456" };
      },
    },
  };
  const timezone = "America/New_York";
  await manage(
    { op: "connect", phone: "+10000000000", timezone },
    sdk,
    [],
    "12345678:" + "a".repeat(32),
  );
  assert.equal(installed.package, "team-assistant");
  assert.equal(installed.timezone, timezone);
  assert.equal(installed.newChat.projectId, "team");
});
test("connect upgrades the previous company template before handing over the token", async () => {
  const { manage } = await import("./vm.mjs");
  const file = join(tmpdir(), "upgrade.env");
  const calls = [];
  const sdk = {
    plugins: {
      callRpc: ({ method, input }) => {
        calls.push(method);
        if (method === "bots.v2.list") return { bots: [{ id: "fixture" }] };
        if (method === "bots.v2.exportPackage")
          return { id: "team-assistant", version: assistantVersion - 1 };
        if (method === "bots.v2.importPackage") {
          assert.deepEqual(input, { package: "team-assistant" });
          return { botId: "fixture", version: assistantVersion, conflicts: [] };
        }
        if (method === "bots.v2.telegramPrepare") return { file, ticket: "fixture" };
        assert.equal(method, "bots.v2.telegramProvision");
        return { pairCode: "pair 123456" };
      },
    },
  };
  await manage({ op: "connect", phone: "+10000000000" }, sdk, [], "12345678:" + "a".repeat(32));
  assert.ok(calls.includes("bots.v2.importPackage"));
  assert.ok(calls.indexOf("bots.v2.importPackage") < calls.indexOf("bots.v2.telegramPrepare"));
});
test("phone handoff uses only the plugin's protected ticket and fresh form format", async () => {
  const { manage } = await import("./vm.mjs");
  const file = join(tmpdir(), "phone.env");
  const botId = "bot_1234567890abcdef";
  const ticket = "a".repeat(32);
  const sdk = {
    plugins: {
      callRpc({ method, input }) {
        if (method === "bots.v2.list") return { bots: [{ id: botId }] };
        if (method === "bots.v2.telegramPrepare") return { ticket, file };
        assert.equal(method, "bots.v2.telegramReenroll");
        assert.deepEqual(input, { botId, ticket });
        assert.equal(readFileSync(file, "utf8"), "TELEGRAM_OWNER_PHONE='+10000000000'\n");
        return { pairCode: "pair 123456" };
      },
    },
  };
  assert.deepEqual(await manage({ op: "change_responsible", phone: "+10000000000" }, sdk), {
    pairCode: "pair 123456",
  });
  assert.equal(existsSync(file), false);
});
for (const [name, owner, code, state, expected] of [
  ["is connected", { name: "Anna" }, false, "polling", { reachable: true, paused: false }],
  ["is connected and paused", { name: "Anna" }, false, "paused", { reachable: true, paused: true }],
  ["waits for its pairing", null, true, "polling", { reachable: true, paused: false }],
  ["has stopped", null, false, "error", { reachable: false, paused: false }],
  ["has stopped while paused", null, false, "paused", { reachable: false, paused: true }],
])
  test("the server says whom its bot answers and whether it can: the bot " + name, async () => {
    const { manage } = await import("./vm.mjs");
    const answers = {
      list: () => ({ bots: [{ id: "fixture" }] }),
      telegramOwner: () => owner,
      telegramCode: () => {
        if (!code) throw Error("No code");
        return { pairCode: "pair 123456" };
      },
      telegramHealth: () => [{ state }],
    };
    const sdk = {
      plugins: {
        callRpc: async ({ method }) => answers[method.replace("bots.v2.", "")](),
      },
    };
    assert.deepEqual(await manage({ op: "responsible" }, sdk), { owner, ...expected });
  });
test("access is closed on replacement and shutdown, and calls share one audit trail", async (t) => {
  let closed = 0;
  const { controller, create, request } = setup(t, () => ({ ok: true }));
  controller.access = async () => ({ port: 12345, expiresAt: 56789, close: () => closed++ });
  await create();
  await controller.request({ op: "list" });
  assert.equal((await request("access")).port, 12345);
  assert.equal((await request("access")).expiresAt, 56789);
  assert.equal(closed, 1);
  await request("delete");
  assert.equal(closed, 2);
  await request("restore");
  assert.deepEqual(
    controller.db
      .prepare("select op from audit order by rowid")
      .all()
      .map((row) => row.op),
    ["create", "list", "access", "access", "delete", "restore"],
  );
});
test("the provider bootstrap key is excluded from per-company forced commands", async () => {
  const fake = new FakeHosting();
  const key = config.key.replaceAll("A", "B");
  const hosting = new Hetzner({ ...config, operatorKey: () => key }, fake.call.bind(fake));
  const order = { ...desired, generation: "b".repeat(32) };
  await hosting.create(order, await hosting.prepare(order));
  const init = fake.calls.at(-1).body.user_data;
  assert.ok(init.includes('restrict,command="/opt/company/operator" ' + key));
  assert.ok(!init.includes(config.key));
});

test("a cut update still refuses changes after the lock is free", async (t) => {
  const { alone } = await import("./vm.mjs");
  const { receipt } = await import("./operations.mjs");
  const { mkdtempSync, rmSync } = await import("node:fs");
  const state = mkdtempSync(join(tmpdir(), "pending-"));
  t.after(() => rmSync(state, { recursive: true, force: true }));
  writeFileSync(join(state, "update.json"), "{}");
  for (const [op, id] of [["resume", 1], ["change_responsible", 2], ["restart"]])
    assert.deepEqual(receipt({ op }, await alone({ op }, id, { state })), { reason: "busy" });
});

test("backup, list and recovery keep only a fixed receipt or full IDs and times and exclude concurrent work", async (t) => {
  const id = "a".repeat(64),
    time = 1700000000;
  const { promise, resolve } = Promise.withResolvers();
  const { request, create, controller } = setup(t, (_, body) => {
    if (body.op === "backup_now") return promise;
    if (body.op === "snapshots")
      return { snapshots: [{ id, time, paths: ["SENTINEL"] }], secret: "SENTINEL" };
    if (body.op === "recover_data") return { ok: true, secret: "SENTINEL" };
    throw Error();
  });
  await create();
  const copy = request("backup_now");
  assert.equal((await request("recover_data")).reason, "busy");
  resolve({ ok: true, password: "SENTINEL" });
  assert.equal((await copy).ok, true);
  const list = await request("snapshots");
  assert.deepEqual(list.snapshots, [{ id, time }]);
  for (const snapshot of ["latest", id]) {
    const result = await request("recover_data", { snapshot });
    assert.equal(result.ok, true);
    assert.equal(controller.get(company).paused, true);
    assert.doesNotMatch(JSON.stringify([list, result, await copy]), /SENTINEL/);
  }
  assert.throws(() => operation({ company, op: "recover_data", snapshot: "../path" }));
  assert.throws(() => operation({ company, op: "snapshots", path: "other" }));
});

test("a failed data recovery projects a fixed outcome", async (t) => {
  const { request, create, controller } = setup(t, () => ({
    reason: "recovery_failed",
    error: "CREDENTIAL_SENTINEL",
  }));
  await create();
  assert.equal((await request("recover_data")).reason, "recovery_failed");
  assert.doesNotMatch(
    JSON.stringify(controller.db.prepare("select * from audit").all()),
    /SENTINEL/,
  );
});

async function fleetFixture(t) {
  const { create, controller } = setup(t, () => {
    throw Error();
  });
  controller.canary = "pilot";
  for (const id of ["amber", "pilot", "later", "paused"]) await create(id);
  controller.save({ ...controller.get("paused"), paused: true });
  controller.save({ ...controller.get("later"), state: "off" });
  controller.desired = { ...desired, release: "c".repeat(40), serviceDigest: "d".repeat(64) };
  return controller;
}

test("settling an older pilot never counts for the new rollout", async (t) => {
  const c = await fleetFixture(t);
  const calls = [];
  const counts = { busy: 2 };
  c.apply = async (_, target, op) => {
    calls.push([op, target.serviceDigest]);
    if (calls.length === 1) return { reason: "recovery_failed" };
    return op === "settle" ? { result: "updated" } : { reason: "turns_busy", counts };
  };
  const old = c.desired.serviceDigest;
  await c.request({ op: "update", company: "pilot" });
  const next = "e".repeat(64);
  c.desired.serviceDigest = next;
  const { results } = await c.request({ op: "rollout" });
  assert.deepEqual(results, [{ company: "pilot", result: "turns_busy", counts }]);
  assert.deepEqual(calls, [
    ["update", old],
    ["settle", old],
    ["update", next],
  ]);
  assert.equal(c.get("pilot").serviceDigest, old);
  assert.deepEqual((await c.request({ op: "status", company: "pilot" })).lastChange.counts, counts);
});

test("rollout starts with the configured canary and visits only active companies in series, preserving pause", async (t) => {
  const c = await fleetFixture(t);
  const calls = [];
  let active = 0,
    peak = 0;
  c.apply = async (order, target, op) => {
    peak = Math.max(peak, ++active);
    await new Promise((resolve) => setImmediate(resolve));
    active--;
    calls.push(order.company);
    assert.equal(op, "update");
    assert.equal(target.release, c.desired.release);
    return { result: "updated" };
  };
  const names = ["pilot", "amber", "paused"];
  assert.deepEqual(
    (await c.request({ op: "rollout" })).results,
    names.map((company) => ({ company, result: "updated" })),
  );
  assert.deepEqual(calls, names);
  assert.equal(peak, 1);
  assert.equal(c.get("paused").paused, true);
  assert.equal(c.get("pilot").previous.release, desired.release);
});

test("rollout skips companies already on the pinned build and stops at the first rejection", async (t) => {
  const c = await fleetFixture(t);
  c.save({ ...c.get("pilot"), ...c.desired });
  let closed = false;
  c.sessions.set(c.get("pilot").generation, {
    close() {
      closed = true;
    },
  });
  const calls = [];
  c.apply = async (order) => {
    calls.push(order.company);
    return { reason: "release_invalid" };
  };
  const answer = await c.request({ op: "rollout" });
  assert.deepEqual(answer.results, [
    { company: "pilot", result: "skipped" },
    { company: "amber", result: "release_invalid" },
  ]);
  assert.deepEqual(calls, ["amber"]);
  assert.equal(closed, false);
  assert.equal(c.get("amber").release, desired.release);
});

test("a missing or failed canary never updates another company", async (t) => {
  const c = await fleetFixture(t);
  const calls = [];
  c.apply = async (order) => {
    calls.push(order.company);
    return { reason: "update_failed" };
  };
  c.canary = "later";
  assert.equal((await c.request({ op: "rollout" })).reason, "canary_unavailable");
  c.canary = "pilot";
  assert.deepEqual((await c.request({ op: "rollout" })).results, [
    { company: "pilot", result: "update_failed" },
  ]);
  assert.deepEqual(calls, ["pilot"]);
});

test("rollback can only use the last successful update and returns the restored company paused", async (t) => {
  const c = await fleetFixture(t);
  for (const op of ["update", "rollback", "rollout"])
    for (const key of ["release", "url", "digest"])
      assert.throws(() =>
        operation({ op, ...(op === "rollout" ? {} : { company: "pilot" }), [key]: "x" }),
      );
  const owner = (op) => c.request({ company: "pilot", op });
  const gate = Promise.withResolvers();
  c.apply = async (_order, target, op) => {
    if (op === "update") return gate.promise;
    assert.equal(target.release, desired.release);
    return { result: "rolled_back" };
  };
  assert.equal((await owner("rollback")).reason, "no_previous");
  const updating = owner("update");
  assert.equal((await owner("rollback")).reason, "busy");
  gate.resolve({ result: "updated" });
  assert.equal((await updating).result, "updated");
  assert.equal((await owner("rollback")).result, "rolled_back");
  assert.equal(c.get("pilot").release, desired.release);
  assert.equal(c.get("pilot").paused, true);
  assert.equal((await owner("rollback")).reason, "no_previous");
});

test("startup prunes obsolete promotions but keeps configured, active, powered-off and rollback builds", async (t) => {
  const c = await fleetFixture(t);
  const { mkdirSync, chmodSync, mkdtempSync, readdirSync, rmSync } = await import("node:fs");
  const store = mkdtempSync(join(tmpdir(), "promoted-"));
  t.after(() => {
    for (const name of readdirSync(store)) chmodSync(join(store, name), 0o700);
    rmSync(store, { recursive: true, force: true });
  });
  for (const name of ["a", "b", "c", "d", "e", "f"]) {
    const release = name.repeat(40);
    const folder = join(store, release);
    mkdirSync(folder);
    writeFileSync(join(folder, "promotion.json"), JSON.stringify({ ...desired, release }));
    chmodSync(folder, 0o500);
  }
  c.save({
    ...c.get("later"),
    release: "a".repeat(40),
    previous: { ...desired, release: "d".repeat(40) },
  });
  c.save({ ...c.get("paused"), state: "deleted", release: "e".repeat(40) });
  const changing = { op: "update", target: { ...desired, release: "f".repeat(40) } };
  c.save({ ...c.get("pilot"), changing });
  mkdirSync(join(store, ".promote-staging"));
  c.pruneReleases(store);
  assert.deepEqual(readdirSync(store).sort(), [
    ".promote-staging",
    ...["a", "b", "c", "d", "f"].map((n) => n.repeat(40)),
  ]);
});

test("ai_key uses SSH stdin, only the pinned generation appears in argv", async (t) => {
  const { execute } = await import("./transport.mjs");
  const { forced } = await import("./operations.mjs");
  const { mkdtempSync } = await import("node:fs");
  const dir = mkdtempSync(join(tmpdir(), "ssh-"));
  const path = process.env.PATH;
  t.after(() => {
    process.env.PATH = path;
  });
  const generation = "a".repeat(32);
  const input = { op: "ai_key", key: "fixture-vendor-never-disclose" };
  assert.throws(() => forced({ ...input, company }));
  assert.throws(() => forced({ ...input, key: "bad\nheader" }));
  writeFileSync(
    join(dir, "ssh"),
    `#!/bin/sh
exec "${process.execPath}" -e 'console.log(JSON.stringify({args:process.argv.slice(1),body:JSON.parse(require("fs").readFileSync(0))}))' -- "$@"
`,
    { mode: 0o700 },
  );
  process.env.PATH = dir + ":" + path;
  const { args, body } = await execute(
    "identity",
    { ip: "127.0.0.1", generation, hostKey: config.key },
    forced(input),
  );
  assert.equal(args.at(-1), "operate-" + generation);
  assert.ok(!JSON.stringify(args).includes(input.key));
  assert.deepEqual(body, input);
});
for (const [status, reason] of [
  [204, undefined],
  [422, "key_refused"],
  [429, "limit_reached"],
  [500, "unavailable"],
  [0, "unavailable"],
])
  test(
    "ai_key projects the private socket result " + status + " and never records the credential",
    async (t) => {
      const { alone } = await import("./vm.mjs");
      const { mkdtempSync } = await import("node:fs");
      const state = mkdtempSync(join(tmpdir(), "admin-"));
      const path = join(state, "key.sock");
      const key = "fixture-vendor-never-disclose";
      const received = [];
      if (status) {
        const server = createServer(async (req, res) => {
          let body = "";
          for await (const part of req) body += part;
          received.push([req.url, req.method, JSON.parse(body)]);
          res.writeHead(status);
          res.end(key);
        });
        server.listen(path);
        await once(server, "listening");
        t.after(() => server.close());
      }
      const { request, controller, create } = setup(t, (_, { request, ...body }) =>
        alone(body, request, { state, gateway: path }),
      );
      await create();
      const result = await request("ai_key", { key });
      const saved = status === 204 ? [["/key", "POST", { key }]] : [];
      if (status) assert.deepEqual(received, [["/check", "POST", { key }], ...saved]);
      assert.equal(result.reason, reason);
      if (!reason) assert.equal(result.ok, true);
      for (const item of [
        result,
        controller.db.prepare("select * from audit").all(),
        controller.db.prepare("select * from orders").all(),
      ])
        assert.ok(!JSON.stringify(item).includes(key));
    },
  );

test("a link that was not sent reports VM units and port without links or credentials", async (t) => {
  const { linkFailure } = await import("./onboarding.mjs");
  const calls = [];
  const output = [];
  t.mock.method(console, "error", (...args) => output.push(args.join(" ")));
  const secret = "a".repeat(64);
  linkFailure("not_sent", (cmd, args) => {
    calls.push([cmd, ...args]);
    return {
      stdout:
        "unit failure\nhttps://fixture.example/join#" +
        secret +
        "\n" +
        secret +
        "\nfixture-vendor-never-disclose",
      stderr: "port failure",
    };
  });
  const units = ["1ma-web.service", "1ma-entry.service", "1ma-people.socket", "1ma-proxy.service"];
  assert.deepEqual(calls, [
    ["sudo", "systemctl", "status", "--no-pager", "--full", ...units],
    ["sudo", "journalctl", "--no-pager", "-n", "50", ...units.flatMap((unit) => ["-u", unit])],
    ["sudo", "ss", "-ltnp", "sport", "=", ":443"],
  ]);
  const log = output.join("\n");
  assert.match(log, /not_sent/u);
  assert.match(log, /unit failure/u);
  assert.match(log, /port failure/u);
  assert.doesNotMatch(log, /https|join|a{64}|fixture-vendor/u);
});
test("the search for links reads every place and ends as failed on a link or a missing place", async () => {
  const { spawnSync } = await import("node:child_process");
  const { mkdtempSync } = await import("node:fs");
  const dir = mkdtempSync(join(tmpdir(), "links-"));
  const file = (name, text) => (writeFileSync(join(dir, name), text), join(dir, name));
  const links = file("links", "a".repeat(64) + "\n" + "b".repeat(64) + "\n");
  const search = (...places) =>
    spawnSync("bash", ["cloud/provision/links-absent", links, ...places]).status;
  const clean = file("clean", "\0nothing\n" + "c".repeat(64));
  assert.equal(search(clean, file("empty", "")), 0);
  assert.equal(search(clean, file("table", "\0\x01" + "b".repeat(64) + "\0")), 1);
  assert.equal(search(join(dir, "missing"), clean), 1);
});

// What the bots' server says about who is enrolled, and the people helper's answers.
const owner = { user: 987654, name: " Anna ", language: "ru" };
const invite = "5e".repeat(32);
const refusal = (error) => () => ({ error });
for (const [name, enrolled, helper, reason] of [
  ["nobody is enrolled", null, undefined, "not_enrolled"],
  ["the person has no name", { ...owner, name: "  " }, undefined, "name_missing"],
  ["a copy or an update runs", owner, refusal("Updating, try again in a few minutes"), "busy"],
  ["the administrator is somebody else", owner, refusal("Another person"), "other_person"],
  ["there is no place", owner, refusal("Full"), "full"],
  ["the helper refuses", owner, refusal("Unavailable"), "not_sent"],
  [
    "the helper ends without an answer",
    owner,
    () => {
      throw Error(invite);
    },
    "not_sent",
  ],
])
  test("admin_link sends nothing and says so when " + name, async () => {
    const { adminLink } = await import("./vm.mjs");
    const { forced, receipt } = await import("./operations.mjs");
    const unexpected = () => assert.fail("asked");
    const answer = await adminLink(enrolled, helper ?? unexpected, "/nonexistent");
    assert.deepEqual(answer, { reason });
    assert.deepEqual(receipt(forced({ op: "admin_link" }), answer), { reason });
  });
for (const [status, answer] of [
  [204, { ok: true }],
  [409, { reason: "not_sent" }],
  [502, { reason: "unknown" }],
  [500, { reason: "unknown" }],
  ["cut", { reason: "unknown" }],
])
  test("admin_link gives the invite to the gateway alone, answer " + status, async (t) => {
    const { adminLink } = await import("./vm.mjs");
    const { mkdtempSync } = await import("node:fs");
    const path = join(mkdtempSync(join(tmpdir(), "admin-")), "admin.sock");
    const received = [];
    const server = createServer(async (req, res) => {
      let body = "";
      for await (const part of req) body += part;
      received.push([req.method, req.url, JSON.parse(body)]);
      if (status === "cut") return req.socket.destroy();
      res.writeHead(status);
      res.end(invite);
    });
    server.listen(path);
    await once(server, "listening");
    t.after(() => server.close());
    const asked = [];
    const helper = (line) => (asked.push(line), { slug: "person00", invite });
    const { request, controller, create } = setup(t, () => adminLink(owner, helper, path));
    await create();
    const order = controller.get(company);
    delete order.pairCode;
    controller.save(order);
    const { ok, reason } = await request("admin_link");
    assert.deepEqual({ ok, reason }, { ok: undefined, reason: undefined, ...answer });
    assert.deepEqual(asked, [{ verb: "admin", name: "Anna", user: 987654 }]);
    assert.deepEqual(received, [
      ["POST", "/invite", { user: 987654, language: "ru", slug: "person00", invite }],
    ]);
  });
test("the answer of admin_link has no other field, on the server and in the controller", async (t) => {
  const { forced, receipt } = await import("./operations.mjs");
  const answer = { ok: true, invite, slug: "person00", user: 987654, name: "Anna" };
  assert.deepEqual(receipt(forced({ op: "admin_link" }), answer), { ok: true });
  assert.throws(() => receipt(forced({ op: "admin_link" }), { reason: invite }));
  const { request, controller, create } = setup(t, () => answer);
  await create();
  const order = controller.get(company);
  delete order.pairCode;
  controller.save(order);
  const result = await request("admin_link");
  assert.equal(result.ok, true);
  const tables = ["audit", "orders", "alerts"].map((table) =>
    controller.db.prepare("select * from " + table).all(),
  );
  assert.doesNotMatch(JSON.stringify([result, tables]), /5e5e|person00|Anna|987654/);
});
test("each limit is above the sum of what runs inside it, and a slow answer is kept alive", async () => {
  const { parts } = await import("./vm.mjs");
  const { deadlines } = await import("./transport.mjs");
  const { slow } = await import("../controller/http.mjs");
  const plugin = readFileSync("plugins/1ma-cloud/server.ts", "utf8");
  const wait = (op) => Number(new RegExp(op + ": ([\\d_]+),").exec(plugin)[1].replaceAll("_", ""));
  const { service, helper, send, check, save } = parts;
  assert.ok(service + helper + send < deadlines.admin_link);
  assert.ok(service + helper + service < deadlines.change_responsible);
  assert.ok(check + save < 300);
  for (const [op, seconds] of Object.entries(deadlines).filter(([, s]) => s > 300)) {
    assert.ok(seconds * 1000 < wait(op), op);
    assert.ok(slow.includes(op), op);
  }
});
