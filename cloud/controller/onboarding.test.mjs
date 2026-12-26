import { test } from "node:test";
import assert from "node:assert/strict";
import { join } from "node:path";
import { tmpdir } from "node:os";
import { randomUUID } from "node:crypto";
import { statSync } from "node:fs";
import { setImmediate } from "node:timers/promises";
import { Controller, operation } from "./controller.mjs";
import { Hetzner, PurchaseRefused } from "../provision/hetzner.mjs";
import { FakeHosting, config, desired, botToken, getMe } from "../provision/fake.mjs";

const phone = "+10000000000";
const company = "lipa";
function setup(t) {
  const fake = new FakeHosting();
  t.mock.method(globalThis, "fetch", (url, init) => fake.fetch(url, init));
  const hosting = new Hetzner(config);
  const calls = [],
    profiles = [];
  let now = 1000,
    enrolled = false;
  const file = join(tmpdir(), randomUUID());
  const options = {
    file,
    hosting,
    desired,
    now: () => now,
    telegramRequest: getMe,
    register: async () => config.key,
    install: async (_, profile) => profiles.push(profile),
    execute: async (_, body) => {
      calls.push(body);
      switch (body.op) {
        case "connect":
          assert.equal(body.phone, phone);
          return { pairCode: "pair 123456", username: "team_bot" };
        case "enrollment":
          return enrolled
            ? { enrolled: true, user: 42, name: "Anna", language: "ru" }
            : { enrolled: false, pairCode: "pair 222222" };
        case "admin_link":
          return enrolled ? { ok: true } : { reason: "not_enrolled" };
        case "status":
          return { release: desired.release };
        default:
          throw Error();
      }
    },
  };
  let controller = new Controller(options);
  t.after(() => controller.close());
  const request = (op, extra = {}) => controller.request({ company, op, ...extra });
  return {
    file,
    fake,
    hosting,
    calls,
    profiles,
    options,
    advance: (ms) => (now += ms),
    enroll: () => (enrolled = true),
    restart() {
      controller.close();
      controller = new Controller(options);
    },
    tick: () => controller.tick(),
    watch: () => controller.watch(),
    db: () => controller.db,
    order: () => controller.get(company),
    save: (fields) => controller.save({ ...controller.get(company), ...fields }),
    codes: () => controller.watcher.alerts(0).flatMap((a) => a.checks),
    add: (token = botToken()) => controller.request({ op: "add_token", token }),
    list: () => controller.request({ op: "list" }),
    promote: () => controller.request({ op: "promote", runId: "1" }),
    create: (id = company) =>
      request("create", { company: id, requestId: "request-" + id, phone, cents: 899 }),
    request,
  };
}
test("a missing token stops before any purchase or provider preparation", async (t) => {
  const s = setup(t);
  assert.equal((await s.create()).reason, "no_token");
  assert.equal(s.fake.calls.length, 0);
});
test("the original company time zone reaches connect after a retry and restart", async (t) => {
  const s = setup(t);
  await s.add();
  const timezone = "America/New_York";
  const order = { requestId: "request-lipa", cents: 899, phone };
  await s.request("create", { ...order, timezone });
  s.restart();
  await s.request("create", { ...order, timezone: "Asia/Tokyo" });
  await s.tick();
  assert.equal(s.fake.servers.length, 1);
  assert.deepEqual(
    s.calls.find((c) => c.op === "connect"),
    { op: "connect", phone, timezone },
  );
});
test("an invalid company time zone never reaches hosting or reserves a token", async (t) => {
  const s = setup(t);
  await s.add();
  for (const timezone of ["Europe/Unknown", "+02:00", "", null, ["UTC"]])
    await assert.rejects(
      s.request("create", { requestId: "request-lipa", cents: 899, phone, timezone }),
    );
  assert.equal(s.fake.calls.length, 0);
  assert.equal((await s.list()).freeTokens, 1);
});
test("getMe, unique bot identity, private storage and projected responses", async (t) => {
  const s = setup(t);
  await assert.rejects(s.add("bad"));
  await assert.rejects(s.add(botToken(99999)));
  const result = await s.add();
  await assert.rejects(s.add());
  await assert.rejects(s.add(botToken() + "B"));
  assert.equal((await s.list()).freeTokens, 1);
  assert.equal(statSync(s.file).mode & 0o777, 0o600);
  const created = await s.create();
  await s.tick();
  const [profile] = s.profiles;
  assert.ok(profile.bot === botToken());
  assert.match(profile.host, /^[a-f0-9]{32}\.setup\.example$/);
  assert.deepEqual(profile.policy, desired.policy);
  assert.ok(!JSON.stringify(profile).includes(phone));
  const visible = JSON.stringify([
    result,
    created,
    await s.list(),
    await s.request("status"),
    s.fake.calls,
    s.db().prepare("select * from audit").all(),
  ]);
  assert.ok(!visible.includes(botToken()) && !visible.includes(phone));
});
test("one token backs only one concurrent purchase and survives restart", async (t) => {
  const s = setup(t);
  await s.add();
  const results = await Promise.all([s.create(), s.create("other")]);
  assert.equal(results.filter((r) => r.reason === "no_token").length, 1);
  assert.equal(s.fake.servers.length, 1);
  s.restart();
  assert.equal((await s.list()).freeTokens, 0);
  assert.equal((await s.create("third")).reason, "no_token");
});
test("provider refusal releases the token atomically with the order", async (t) => {
  const s = setup(t);
  await s.add();
  t.mock.method(s.hosting, "create", async () => {
    throw new PurchaseRefused();
  });
  assert.equal((await s.create()).reason, "provider_refused");
  s.restart();
  assert.equal((await s.list()).freeTokens, 1);
  s.hosting.create.mock.restore();
  assert.equal((await s.create("other")).state, "installing");
});
test("both names and the token survive restore, final removal drops the names first and retires the bot", async (t) => {
  const s = setup(t);
  await s.add();
  await s.create();
  await s.tick();
  const host = s.profiles[0].host;
  const names = [
    [host, "127.0.0.1"],
    ["*." + host, "127.0.0.1"],
  ];
  assert.deepEqual([...s.fake.dns], names);
  await s.request("delete");
  await s.tick();
  await s.request("restore");
  await s.tick();
  assert.deepEqual([...s.fake.dns], names);
  assert.equal((await s.list()).freeTokens, 0);
  await s.request("delete");
  await s.tick();
  s.advance(7 * 86400000);
  await s.tick();
  assert.equal(s.fake.dns.size, 0);
  // Others may still keep the names, so the address is not given back yet.
  s.advance(59999);
  await s.tick();
  assert.equal(s.fake.servers.length, 1);
  s.advance(1);
  s.restart();
  await s.tick();
  assert.equal(s.fake.servers.length, 0);
  await s.tick();
  assert.equal((await s.list()).freeTokens, 0);
  await assert.rejects(s.add());
  assert.equal((await s.request("status")).state, "deleted");
});
test("pairing ends and one link is asked for after enrolment", async (t) => {
  const s = setup(t);
  await s.add();
  await s.create();
  await s.tick();
  assert.equal((await s.request("status")).pairCode, "pair 123456");
  assert.equal((await s.request("admin_link")).reason, "not_enrolled");
  const links = () => s.calls.filter((c) => c.op === "admin_link").length;
  assert.equal(links(), 1);
  s.advance(59999);
  await s.tick();
  assert.equal(s.calls.filter((c) => c.op === "enrollment").length, 0);
  s.advance(1);
  await s.tick();
  assert.equal((await s.request("status")).pairCode, "pair 222222");
  s.enroll();
  s.advance(60000);
  await s.tick();
  const result = await s.request("status");
  assert.equal(result.pairCode, undefined);
  assert.ok(!("user" in result || "language" in result));
  s.advance(3600000);
  s.restart();
  await s.tick();
  assert.equal(links(), 2);
  assert.equal((await s.request("admin_link")).ok, true);
});
for (const state of [
  "installing",
  "provisioning",
  "active",
  "failed",
  "stopping",
  "off",
  "restoring",
  "removing",
])
  test("a server that is gone in the state " + state + " leaves no name behind", async (t) => {
    const s = setup(t);
    await s.add();
    await s.create();
    await s.tick();
    assert.equal(s.fake.dns.size, 2);
    const past = 8 * 86400000;
    s.advance(past);
    s.save({ state, beforeStop: "active", removeAt: state === "off" ? 2 * past : past });
    s.options.execute = async () => {
      throw Error();
    };
    s.restart();
    const look = ["active", "failed"].includes(state) ? s.watch : s.tick;
    const asked = () => s.fake.calls.filter((c) => /^\/(zones|servers\/)/.test(c.path)).length;
    // Only the third time without an answer the server is looked for.
    if (state === "active") {
      const calls = s.fake.calls.length;
      await look();
      await look();
      assert.equal(s.fake.calls.length, calls);
    }
    // A label can be missing while the server is still there.
    const [server] = s.fake.servers;
    const { labels } = server;
    server.labels = {};
    await look();
    assert.equal(s.fake.dns.size, 2);
    assert.equal(s.order().state, state);
    server.labels = labels;
    s.fake.servers = [];
    // Cut off between the two names.
    const drop = s.fake.call.bind(s.fake);
    let cut = false;
    s.fake.call = async (path, body, method) => {
      if (method === "DELETE" && path.includes("*.") && !cut) {
        cut = true;
        throw Error();
      }
      return drop(path, body, method);
    };
    await look();
    assert.equal(s.fake.dns.size, 1);
    assert.equal(s.order().state, state);
    s.restart();
    await look();
    assert.equal(s.fake.dns.size, 0);
    const before = asked();
    s.restart();
    for (let n = 0; n < 10; n++) {
      await s.tick();
      await s.watch();
    }
    assert.equal(asked(), before);
    const last = { off: "off", removing: "deleted" }[state] ?? "gone";
    assert.equal(s.order().state, last);
    assert.equal((await s.request("status")).state, last);
    assert.equal(s.codes().filter((c) => c === "server.missing").length, last === "gone" ? 1 : 0);
  });
test("a restore that is asked for while the names go is kept, the next look finds no server", async (t) => {
  const s = setup(t);
  await s.add();
  await s.create();
  await s.tick();
  await s.request("delete");
  await s.tick();
  assert.equal(s.order().state, "off");
  s.fake.servers = [];
  const call = s.fake.call.bind(s.fake);
  s.fake.call = async (path, body, method) => {
    if (method === "DELETE" && path.includes("*.")) await s.request("restore");
    return call(path, body, method);
  };
  await s.tick();
  assert.equal(s.fake.dns.size, 0);
  assert.equal(s.order().state, "restoring");
  await s.tick();
  assert.equal(s.order().state, "gone");
  assert.deepEqual(s.codes(), ["server.deleting", "server.missing"]);
});
test("a deletion that is asked for while the names go is kept", async (t) => {
  const s = setup(t);
  await s.add();
  await s.create();
  await s.tick();
  s.save({ state: "failed" });
  s.fake.servers = [];
  const call = s.fake.call.bind(s.fake);
  s.fake.call = async (path, body, method) => {
    if (method === "DELETE" && path.includes("*.")) await s.request("delete");
    return call(path, body, method);
  };
  await s.watch();
  assert.equal(s.fake.dns.size, 0);
  assert.equal(s.order().state, "stopping");
  assert.deepEqual(s.codes(), ["server.deleting"]);
});
test("a server that is gone can be deleted, restore changes nothing before", async (t) => {
  const s = setup(t);
  await s.add();
  await s.create();
  await s.tick();
  s.save({ state: "failed" });
  s.fake.servers = [];
  await s.watch();
  assert.equal((await s.request("restore")).state, "gone");
  assert.equal((await s.create()).state, "gone");
  const { state, removeAt } = await s.request("delete");
  assert.deepEqual([state, removeAt], ["off", 1000 + 7 * 86400000]);
  s.advance(7 * 86400000 - 1);
  await s.tick();
  assert.equal((await s.request("status")).state, "off");
  s.advance(1);
  await s.tick();
  assert.equal((await s.request("status")).state, "deleted");
  assert.deepEqual(s.codes(), ["server.missing", "server.deleting", "server.removing"]);
});
for (const elsewhere of ["", "*."])
  test(`a name that points elsewhere stays, the other goes (${elsewhere || "own"})`, async (t) => {
    const s = setup(t);
    await s.add();
    await s.create();
    await s.tick();
    const { host } = s.profiles[0];
    const kept = elsewhere + host;
    const lost = (elsewhere ? "" : "*.") + host;
    s.fake.dns.set(kept, "127.0.0.2");
    s.save({ state: "failed" });
    s.fake.servers = [];
    // An error of the provider at either name leaves the order as it is.
    const call = s.fake.call.bind(s.fake);
    for (const name of [kept, lost]) {
      s.fake.call = async (path, ...rest) => {
        if (path.endsWith("/" + name.split(".setup")[0] + "/A")) throw Error();
        return call(path, ...rest);
      };
      await s.watch();
      assert.equal(s.order().state, "failed");
      assert.deepEqual(s.codes(), []);
    }
    s.fake.call = call;
    await s.watch();
    assert.deepEqual([...s.fake.dns], [[kept, "127.0.0.2"]]);
    assert.equal(s.order().state, "gone");
  });
for (const [made, state] of [
  [1, "installing"],
  [2, "active"],
])
  test(`names that were made again go with the server that has them (${made} of 2)`, async (t) => {
    const s = setup(t);
    await s.add();
    await s.create();
    const { servers } = s.fake;
    s.fake.servers = [];
    // Cut off between the names and the new state.
    s.db().exec("CREATE TRIGGER cut BEFORE INSERT ON alerts BEGIN SELECT RAISE(ABORT,'cut'); END");
    await s.tick();
    assert.equal(s.order().state, "installing");
    s.db().exec("DROP TRIGGER cut");
    s.options.execute = unanswered(s, "status");
    s.restart();
    s.fake.servers = servers;
    const call = s.fake.call.bind(s.fake);
    s.fake.call = async (path, body, method) => {
      if (body && s.fake.dns.size === made) throw Error();
      return call(path, body, method);
    };
    await s.tick();
    assert.equal(s.order().state, state);
    assert.equal(s.fake.dns.size, made);
    s.fake.servers = [];
    for (let n = 0; n < 3; n++) await s.watch();
    await s.tick();
    assert.equal(s.order().state, "gone");
    assert.equal(s.fake.dns.size, 0);
  });
for (const state of [
  "provisioning",
  "active",
  "failed",
  "stopping",
  "off",
  "restoring",
  "removing",
])
  test("the names are looked at whatever an older record says in the state " + state, async (t) => {
    const s = setup(t);
    await s.add();
    await s.create();
    await s.tick();
    s.options.execute = unanswered(s, "status");
    s.restart();
    s.save({ state, beforeStop: "active", removeAt: 8 * 86400000, namesUntil: 1000 });
    s.fake.servers = [];
    await s.tick();
    for (let n = 0; n < 3; n++) await s.watch();
    assert.equal(s.fake.dns.size, 0);
  });
const more = { meta: { pagination: { next_page: 2 } } };
const sets = [
  null,
  {},
  { rrset: null },
  { rrset: {} },
  { rrset: { records: [] } },
  { rrset: { records: [{}] } },
];
for (const [what, at, ...answers] of [
  [
    "the number",
    /^\/servers\/\d+$/,
    null,
    {},
    { server: null },
    { server: {} },
    { server: { id: 1 } },
  ],
  ["the label", /^\/servers\?label/, {}, { servers: [], ...more }],
  ["the zone", /\/actions\?/, {}, { actions: [], ...more }, { actions: [{ id: 17 }] }],
  ["the own name", /\/rrsets\/\w/, ...sets],
  ["the other name", /\/rrsets\/\*/, ...sets],
])
  for (const [state, last] of [
    ["failed", "gone"],
    ["removing", "deleted"],
  ])
    test(`an incomplete answer about ${what} changes nothing in the state ${state}`, async (t) => {
      const s = setup(t);
      await s.add();
      await s.create();
      await s.tick();
      let backups = 1;
      s.options.storage = { remove: async () => backups-- };
      s.restart();
      s.save({ state, removeAt: 1000, backup: {} });
      s.fake.servers = [];
      const look = state === "failed" ? s.watch : s.tick;
      const before = s.order();
      const call = s.fake.call.bind(s.fake);
      for (const answer of answers) {
        s.fake.call = async (path, ...rest) => (at.test(path) ? answer : call(path, ...rest));
        await look();
        assert.deepEqual(s.order(), before);
        assert.deepEqual(s.codes(), []);
        assert.ok(s.fake.dns.has("*." + s.profiles[0].host));
        assert.equal(backups, 1);
      }
      s.fake.call = call;
      await look();
      assert.equal(s.order().state, last);
      assert.equal(s.fake.dns.size, 0);
      assert.equal(backups, state === "failed" ? 1 : 0);
    });
for (const shared of ["", "*."])
  test(`a name that has another address besides stays whole (${shared || "own"})`, async (t) => {
    const s = setup(t);
    await s.add();
    await s.create();
    await s.tick();
    const name = shared + s.profiles[0].host;
    const both = ["127.0.0.1", "127.0.0.2"];
    s.fake.dns.set(name, both);
    const { servers } = s.fake;
    servers[0].status = "off";
    s.save({ state: "removing", removeAt: 1000 });
    await s.tick();
    s.advance(60000);
    await s.tick();
    assert.equal(s.fake.servers.length, 1);
    s.save({ state: "failed" });
    s.fake.servers = [];
    await s.watch();
    assert.equal(s.order().state, "failed");
    assert.deepEqual(s.codes(), []);
    assert.equal(s.fake.dns.get(name), both);
    s.fake.dns.set(name, "127.0.0.1");
    await s.watch();
    assert.equal(s.order().state, "gone");
    assert.equal(s.fake.dns.size, 0);
  });
test("a name is made only where there is none, and kept only with one address", async () => {
  const ip = "127.0.0.1";
  const order = { generation: "a".repeat(32), zone: desired.zone, ip };
  const records = (...values) => ({ rrset: { records: values.map((value) => ({ value })) } });
  const made = [];
  let answer;
  const h = new Hetzner(config, async (path, body) => {
    if (body) made.push(body.name);
    return body ? { action: { status: "success" } } : answer;
  });
  for (answer of [
    null,
    {},
    { rrset: null },
    { rrset: {} },
    records(),
    records(ip, ip),
    records("127.0.0.2"),
  ])
    await assert.rejects(h.dns(order, true));
  answer = records(ip);
  await h.dns(order, true);
  assert.deepEqual(made, []);
  answer = undefined;
  await h.dns(order, true);
  assert.equal(made.length, 2);
});
test("a name that is still being made is waited for", async (t) => {
  const s = setup(t);
  await s.add();
  await s.create();
  const call = s.fake.call.bind(s.fake);
  let finish;
  s.fake.call = async (path, body, method) => {
    if (!path.endsWith("/rrsets")) return call(path, body, method);
    s.fake.running = [{ id: 17, status: "running" }];
    finish = () => call(path, body, method);
    throw Error();
  };
  await s.tick();
  s.fake.servers = [];
  await s.tick();
  assert.equal(s.order().state, "installing");
  assert.deepEqual(s.codes(), []);
  await finish();
  s.fake.running = [];
  assert.equal(s.fake.dns.size, 1);
  await s.tick();
  assert.equal(s.order().state, "gone");
  assert.equal(s.fake.dns.size, 0);
});
// The server stops answering one operation.
function unanswered({ options: { execute } }, op) {
  return async (order, body) => {
    if (body.op === op) throw Error();
    return execute(order, body);
  };
}
test("an enrolment that is under way each minute does not hide that the server is gone", async (t) => {
  const s = setup(t);
  await s.add();
  await s.create();
  await s.tick();
  s.options.execute = unanswered(s, "status");
  s.restart();
  s.fake.servers = [];
  const call = s.fake.call.bind(s.fake);
  for (let n = 0; n < 4; n++) {
    s.advance(60000);
    const gate = Promise.withResolvers();
    let held = false;
    s.fake.call = async (path, ...rest) => {
      if (path.startsWith("/servers?") && !held) {
        held = true;
        await gate.promise;
      }
      return call(path, ...rest);
    };
    // Both timers fire at once. The enrolment is still looking when the reading has failed.
    const watch = s.watch();
    const tick = s.tick();
    await watch;
    gate.resolve();
    await tick;
    assert.equal(s.order().state, n < 2 ? "active" : "gone");
  }
  assert.equal(s.fake.dns.size, 0);
  assert.deepEqual(s.codes(), ["health.unavailable", "server.missing"]);
});
for (const at of ["find", "enrollment", "admin_link"])
  test("an enrolment that ends later leaves the server gone: " + at, async (t) => {
    const s = setup(t);
    await s.add();
    await s.create();
    await s.tick();
    s.enroll();
    const gate = Promise.withResolvers();
    const execute = unanswered(s, "status");
    s.options.execute = async (order, body) => {
      const answer = await execute(order, body);
      if (body.op !== at) return answer;
      await gate.promise;
      if (at === "admin_link") throw Error();
      return answer;
    };
    s.restart();
    for (let n = 0; n < 2; n++) await s.watch();
    const call = s.fake.call.bind(s.fake);
    let held = at !== "find";
    s.fake.call = async (path, ...rest) => {
      const answer = await call(path, ...rest);
      if (!held) {
        held = true;
        await gate.promise;
      }
      return answer;
    };
    s.advance(60000);
    const tick = s.tick();
    await setImmediate();
    s.fake.servers = [];
    await s.watch();
    assert.equal(s.order().state, "gone");
    const before = s.order();
    gate.resolve();
    await tick;
    s.restart();
    assert.deepEqual(s.order(), before);
    assert.deepEqual(s.codes(), ["health.unavailable", "server.missing"]);
  });
test("an owner command that is still running keeps the order as it is", async (t) => {
  const s = setup(t);
  await s.add();
  await s.create();
  await s.tick();
  s.options.execute = unanswered(s, "status");
  s.restart();
  for (let n = 0; n < 2; n++) await s.watch();
  s.fake.servers = [];
  const call = s.fake.call.bind(s.fake);
  const gate = Promise.withResolvers();
  let held = false;
  let answer;
  s.fake.call = async (path, ...rest) => {
    if (path.startsWith("/servers?") && held) await gate.promise;
    if (path.startsWith("/zones/") && !held) {
      held = true;
      answer = s.request("restart");
    }
    return call(path, ...rest);
  };
  await s.watch();
  assert.equal(s.order().state, "active");
  gate.resolve();
  assert.equal((await answer).reason, "unavailable");
  await s.watch();
  assert.equal(s.order().state, "gone");
});
test("a company that has left active and failed alone asks the provider for nothing", async (t) => {
  const s = setup(t);
  await s.add();
  await s.create();
  await s.tick();
  s.fake.servers = [];
  const before = s.fake.calls.length;
  await s.tick();
  assert.equal(s.fake.calls.length, before);
  assert.equal(s.fake.dns.size, 2);
});
test("only a release with the controller's own first boot is ordered", async (t) => {
  const s = setup(t);
  await s.add();
  for (const digest of [undefined, "f".repeat(64)]) {
    s.options.desired = { ...desired, firstBoot: digest };
    s.restart();
    assert.equal((await s.create()).reason, "no_release");
  }
  assert.equal(s.fake.calls.length, 0);
  s.options.promote = async () => ({ ...desired, release: "c".repeat(40) });
  s.restart();
  assert.deepEqual(await s.promote(), { release: "c".repeat(40) });
  assert.equal((await s.create()).state, "installing");
});
test("the public operation rejects private VM operations, malformed phones and credentials", () => {
  for (const args of [
    { op: "connect", phone },
    { op: "enrollment" },
    { op: "create", requestId: "request-lipa", cents: 899, phone: "10000000000" },
    { op: "admin_link", user: 123 },
  ])
    assert.throws(() => operation({ company, ...args }));
});
test("a promoted release requires a proper proxy policy and DNS zone", (t) => {
  const { options } = setup(t);
  for (const override of [
    { zone: "bad/name" },
    { zone: "-bad.example" },
    { policy: { ...desired.policy, limit: 0 } },
    { policy: { ...desired.policy, endpoint: "http://vendor.example/v1/chat/completions" } },
    { policy: { ...desired.policy, input: Number.MAX_SAFE_INTEGER } },
    { policy: { ...desired.policy, key: "forbidden" } },
  ])
    assert.throws(
      () => new Controller({ ...options, file: ":memory:", desired: { ...desired, ...override } }),
    );
});
test("the VM consumes the protected form locally and enrollment never returns the owner's identity", async () => {
  const { manage } = await import("../provision/vm.mjs");
  const { assistantVersion, forced, receipt } = await import("../provision/operations.mjs");
  const { existsSync, readFileSync } = await import("node:fs");
  const file = join(tmpdir(), randomUUID());
  const botId = "bot_1234567890abcdef";
  const ticket = "a".repeat(32);
  const sdk = {
    plugins: {
      callRpc: ({ method, input }) => {
        switch (method) {
          case "bots.v2.list":
            return { bots: [{ id: botId }] };
          case "bots.v2.exportPackage":
            return { id: "team-assistant", version: assistantVersion };
          case "bots.v2.telegramPrepare":
            return { file, ticket };
          case "bots.v2.telegramProvision":
            assert.deepEqual(input, { botId, ticket });
            assert.ok(
              readFileSync(file, "utf8") ===
                "TELEGRAM_BOT_TOKEN='" + botToken() + "'\nTELEGRAM_OWNER_PHONE='" + phone + "'\n",
            );
            return { pairCode: "pair 123456", username: "team_bot" };
          case "bots.v2.telegramOwner":
            return { user: 42, name: "Anna", language: "ru" };
          default:
            throw Error();
        }
      },
    },
  };
  const input = forced({ op: "connect", phone });
  assert.equal((await manage(input, sdk, [], botToken())).pairCode, "pair 123456");
  assert.equal(existsSync(file), false);
  const check = forced({ op: "enrollment" });
  assert.deepEqual(await manage(check, sdk), { enrolled: true });
  assert.deepEqual(receipt(check, { enrolled: true, user: 42, name: "Anna", language: "ru" }), {
    enrolled: true,
  });
  assert.throws(() => forced({ ...input, token: botToken() }));
  assert.throws(() => forced({ op: "admin_link", user: 42 }));
  assert.throws(() => receipt(input, { pairCode: "pair 123456", username: "bad/value" }));
});

test("the first DNS and firewall action must finish before the VM uses the route", async () => {
  const calls = [];
  const h = new Hetzner(config, async (path, body) => {
    calls.push(path);
    if (path.includes("/actions/17")) return { action: { status: "success" } };
    if (path.includes("/rrsets"))
      return body ? { action: { status: "running", id: 17 } } : undefined;
    if (path.startsWith("/firewalls?")) return { firewalls: [] };
    if (path === "/firewalls")
      return {
        firewall: { ...body, id: 9, applied_to: [] },
        actions: [{ status: "running", id: 17 }],
      };
    if (path.startsWith("/ssh_keys")) return body ? { ssh_key: { id: 1 } } : { ssh_keys: [] };
    throw Error(path);
  });
  await h.dns({ generation: "a".repeat(32), zone: desired.zone, ip: "127.0.0.1" }, true);
  assert.deepEqual(calls.slice(-3), [
    "/zones/setup.example/rrsets/*." + "a".repeat(32) + "/A",
    "/zones/setup.example/rrsets",
    "/zones/actions/17",
  ]);
  const { firewalls } = await h.prepare({ ...desired, generation: "a".repeat(32) });
  assert.deepEqual(firewalls, [{ firewall: 9 }]);
  assert.ok(calls.includes("/zones/actions/17"));
  assert.equal(calls.at(-1), "/firewalls/actions/17");
});

test("failed installation alerts once across restarts", async (t) => {
  const s = setup(t);
  s.options.install = async () => {
    throw Error("SENTINEL");
  };
  s.restart();
  await s.add();
  await s.create();
  await s.tick();
  s.restart();
  await s.tick();
  assert.equal((await s.request("status")).state, "failed");
  assert.deepEqual(s.codes(), ["provision.failed"]);
});

test("unconfirmed purchases alert once at fifteen minutes without releasing the reservation", async (t) => {
  const s = setup(t);
  s.fake.loseResponse = true;
  await s.add();
  await s.create();
  s.fake.visible = false;
  s.advance(899999);
  await s.tick();
  assert.deepEqual(s.codes(), []);
  s.restart();
  s.advance(1);
  await s.tick();
  await s.tick();
  assert.deepEqual(s.codes(), ["provision.unconfirmed"]);
  assert.equal((await s.list()).freeTokens, 0);
  s.fake.visible = true;
  await s.tick();
  assert.equal((await s.request("status")).state, "installing");
});

// The server's answers to the tries of the administrator link, one after the other.
async function enrolled(t, ...answers) {
  const s = setup(t);
  const execute = s.options.execute;
  s.options.execute = async (order, input) => {
    if (input.op !== "admin_link") return execute(order, input);
    s.calls.push(input);
    const answer = answers.shift() ?? { ok: true };
    if (answer === "lost") throw Error();
    return answer;
  };
  s.restart();
  await s.add();
  await s.create();
  await s.tick();
  s.enroll();
  const minutes = async (count) => {
    for (let n = 0; n < count; n++) {
      s.advance(60000);
      await s.tick();
      await s.tick();
      s.restart();
    }
  };
  return Object.assign(s, {
    answers,
    minutes,
    tries: () => s.calls.filter((c) => c.op === "admin_link").length,
  });
}
const [busy, paused, notSent, unknown] = ["busy", "paused", "not_sent", "unknown"].map(
  (reason) => ({ reason }),
);
test("a link that was not sent is tried three times a minute apart, then an alert asks for a person", async (t) => {
  const s = await enrolled(t, notSent, busy, paused, busy, notSent, notSent);
  await s.minutes(5);
  assert.deepEqual([s.tries(), s.codes()], [5, []]);
  await s.minutes(5);
  assert.deepEqual([s.tries(), s.codes()], [6, ["admin-link.unsent"]]);
  assert.equal((await s.request("admin_link")).ok, true);
  assert.equal(s.tries(), 7);
});
for (const reason of [
  "name_missing",
  "other_person",
  "unknown_person",
  "full",
  "confirm_responsible",
])
  test("a try that waiting cannot help is not repeated: " + reason, async (t) => {
    const s = await enrolled(t, notSent, { reason });
    await s.minutes(5);
    assert.deepEqual([s.tries(), s.codes()], [2, ["admin-link.unsent"]]);
  });
for (const answer of [unknown, "lost"])
  test("a try with an unknown end is never repeated: " + (answer.reason ?? answer), async (t) => {
    const s = await enrolled(t, notSent, answer);
    await s.minutes(5);
    assert.deepEqual([s.tries(), s.codes()], [2, ["admin-link.unknown"]]);
  });
test("a try that a restart of the controller cut off counts as unknown", async (t) => {
  const s = await enrolled(t);
  const answered = Promise.withResolvers();
  const left = Promise.withResolvers();
  const execute = s.options.execute;
  s.options.execute = async (order, input) => {
    if (input.op !== "admin_link") return execute(order, input);
    left.resolve();
    await answered.promise;
    throw Error();
  };
  s.restart();
  s.advance(60000);
  const cut = s.tick();
  await left.promise;
  s.options.execute = execute;
  s.restart();
  await s.minutes(3);
  assert.deepEqual([s.tries(), s.codes()], [0, ["admin-link.unknown"]]);
  answered.resolve();
  await cut.catch(() => {});
  assert.deepEqual(s.codes(), ["admin-link.unknown"]);
});
test("a link sent by hand takes the place of a pending try, a refused one does not", async (t) => {
  for (const [answer, tries] of [
    [{ ok: true }, 2],
    [unknown, 2],
    [notSent, 3],
    [busy, 3],
  ]) {
    const s = await enrolled(t, busy, answer);
    await s.minutes(1);
    const { ok, reason } = await s.request("admin_link");
    assert.deepEqual({ ok, reason }, { ok: undefined, reason: undefined, ...answer });
    await s.minutes(3);
    assert.deepEqual([s.tries(), s.codes()], [tries, []]);
  }
});

test("deletion alerts before power-off and exactly once on final removal", async (t) => {
  const s = setup(t);
  await s.add();
  await s.create();
  await s.tick();
  await s.request("delete");
  assert.deepEqual(s.codes(), ["server.deleting"]);
  await s.tick();
  s.advance(7 * 86400000);
  await s.tick();
  s.restart();
  await s.tick();
  assert.deepEqual(s.codes(), ["server.deleting", "server.removing"]);
});

test("the generation-bound connector operation hands a protected form to the bot CLI", async (t) => {
  const { manage } = await import("../provision/vm.mjs");
  const { forced } = await import("../provision/operations.mjs");
  const { existsSync, readFileSync } = await import("node:fs");
  const s = setup(t);
  const botId = "bot_1234567890abcdef",
    ticket = "a".repeat(32);
  const file = join(tmpdir(), botId + "." + ticket + ".env");
  const sdk = { plugins: { callRpc: () => ({ bots: [{ id: botId }] }) } };
  const content = "WEBHOOK_URL='https://sink.example/'\nWEBHOOK_TOKEN='FORM_SENTINEL'\n";
  const input = { op: "connector_add", kind: "webhook", content };
  const commands = [];
  const cli = (args) => {
    commands.push(args);
    if (args[0] === "prepare") return { ticket, file };
    assert.equal(statSync(file).mode & 0o777, 0o600);
    assert.equal(readFileSync(file, "utf8"), content);
    return { ok: true, other: content };
  };
  const execute = s.options.execute;
  s.options.execute = (order, body) =>
    body.op === "connector_add"
      ? manage(forced(body), sdk, [], undefined, cli)
      : execute(order, body);
  s.restart();
  await s.add();
  await s.create();
  await s.tick();
  const answer = await s.request("connector_add", { kind: input.kind, content });
  assert.equal(answer.ok, true);
  assert.equal(existsSync(file), false);
  assert.deepEqual(commands, [
    ["prepare", botId],
    ["provision", botId, "webhook", ticket],
  ]);
  assert.doesNotMatch(
    JSON.stringify([
      answer,
      await s.request("status"),
      s.db().prepare("select * from audit").all(),
      s.db().prepare("select * from orders").all(),
    ]),
    /FORM_SENTINEL/,
  );
  for (const bad of [
    { kind: "exec" },
    { command: "other" },
    { content: "x".repeat(4097) },
    { content: content + "OTHER='bad'\n" },
  ]) {
    assert.throws(() => operation({ company, ...input, ...bad }));
    assert.throws(() => forced({ ...input, ...bad }));
  }
});
