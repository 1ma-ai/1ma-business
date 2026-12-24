import { test } from "node:test";
import assert from "node:assert/strict";
import { spawn, spawnSync } from "node:child_process";
import {
  closeSync,
  constants,
  existsSync,
  mkdtempSync,
  openSync,
  readFileSync,
  rmSync,
  writeFileSync,
} from "node:fs";
import { createServer } from "node:http";
import { once } from "node:events";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { setTimeout as sleep } from "node:timers/promises";
import { Controller } from "../controller/controller.mjs";
import { appoint } from "../people/people.mjs";
import { config, desired, FakeHosting, seed } from "./fake.mjs";
import { Hetzner } from "./hetzner.mjs";
import { forced, receipt } from "./operations.mjs";
import { alone } from "./vm.mjs";

const anna = { user: 101, name: "Anna", language: "ru" };
const boris = { user: 202, name: "Boris", language: "en" };
const phone = "+10000000000";
const host = "a".repeat(32) + ".setup.example";
const pairing = { pairCode: "pair 123456" };
const busy = { reason: "busy" };
const confirm = { reason: "confirm_responsible" };
const at = (slug) => "https://" + slug + "." + host;

// The people helper's own decisions about the administrator, on a registry of the test.
// It waits while the file "wait" is there, and says or does what the file "says" holds.
const helper = `
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { appoint, clear } from ${JSON.stringify(import.meta.resolve("../people/people.mjs"))};
const place = (name) => process.argv[1] + "/" + name;
const line = JSON.parse(readFileSync(0, "utf8"));
writeFileSync(place("asked"), "");
while (existsSync(place("wait"))) await new Promise((resolve) => setTimeout(resolve, 20));
const says = existsSync(place("says")) ? readFileSync(place("says"), "utf8") : "";
if (says === "nothing") process.exit(1);
const db = JSON.parse(readFileSync(place("registry"), "utf8"));
let reply = says ? { error: says } : {};
if (!says)
  try {
    if (line.clear) clear(db, { invites: {} }, line.slug);
    else reply = { slug: appoint(db, line.name, line.user), invite: "5e".repeat(32) };
    writeFileSync(place("registry"), JSON.stringify(db));
  } catch (error) {
    reply = { error: error.message };
  }
console.log(JSON.stringify(reply));
`;

// A company server with Anna as its administrator. Everything the commands touch is
// real but the bots' own server, the helper's work on people and the gateway.
async function server(t) {
  const state = mkdtempSync(join(tmpdir(), "server-"));
  const place = (name) => join(state, name);
  const write = (name, value) => writeFileSync(place(name), value);
  const registry = () => JSON.parse(readFileSync(place("registry"), "utf8"));
  const first = { people: {}, next: 1, admin: null };
  const slug = appoint(first, "Anna", anna.user);
  write("registry", JSON.stringify(first));
  write("profile", JSON.stringify({ host }));
  const bot = { owner: anna, waiting: false, paused: false };
  const calls = [];
  const sent = [];
  const gateway = createServer(async (req, res) => {
    let body = "";
    for await (const part of req) body += part;
    sent.push([req.url, JSON.parse(body)]);
    res.writeHead(204);
    res.end();
  });
  gateway.listen(place("gateway"));
  await once(gateway, "listening");
  t.after(() => gateway.close());
  const on = {
    state,
    registry: place("registry"),
    profile: place("profile"),
    gateway: place("gateway"),
    helper: [process.execPath, "--input-type=module", "-e", helper, state],
    service(input) {
      calls.push(input.op);
      if (bot.fails === input.op) throw Error();
      if (input.op === "responsible")
        return { owner: bot.owner, reachable: !!bot.owner || bot.waiting, paused: bot.paused };
      if (input.op === "resume") bot.paused = false;
      else Object.assign(bot, { owner: null, waiting: true });
      return input.op === "resume" ? { ok: true } : pairing;
    },
  };
  let number = 0;
  const run = async (op, extra = {}, request = ++number) => {
    const input = forced({ op, ...extra });
    return receipt(input, await alone(input, request, on));
  };
  return {
    on,
    bot,
    calls,
    sent,
    slug,
    write,
    registry,
    run,
    drop: (name) => rmSync(place(name)),
    has: (name) => existsSync(place(name)),
    doubted: () => existsSync(place("unproven")),
    links: () => sent.filter(([url]) => url === "/invite").map(([, { user }]) => user),
    change: (extra, request) => run("change_responsible", { phone, ...extra }, request),
    enroll: (owner) => Object.assign(bot, { owner, waiting: false }),
    hire(name, state = "active") {
      const db = registry();
      const added = appoint({ ...db, admin: null }, name, 1);
      db.people[added] = { n: db.next++, name, state, createdAt: 1 };
      write("registry", JSON.stringify(db));
      return added;
    },
  };
}
const until = async (ready) => {
  for (let n = 0; !ready(); n++) {
    assert.ok(n < 500);
    await sleep(20);
  }
};

test("a new responsible person gets the place, the one before stays an employee", async (t) => {
  const s = await server(t);
  assert.deepEqual(await s.change(), pairing);
  assert.equal(s.registry().admin, null);
  assert.equal(s.doubted(), false);
  assert.deepEqual(await s.run("admin_link"), { reason: "not_enrolled" });
  s.enroll(boris);
  assert.deepEqual(await s.run("admin_link"), { ok: true });
  const { admin, people } = s.registry();
  assert.equal(people[admin].name, "Boris");
  assert.equal(people[s.slug].name, "Anna");
  assert.deepEqual(s.links(), [boris.user]);
});
test("the address of a colleague decides whose own 1ma it is", async (t) => {
  const s = await server(t);
  const slug = s.hire("Boris");
  const address = at(slug) + "/";
  for (const other of [at("nobody00"), "https://" + slug + "." + "b".repeat(32) + ".setup.example"])
    assert.deepEqual(await s.change({ address: other }), { reason: "unknown_person" });
  assert.equal(s.registry().admin, s.slug);
  assert.equal(s.doubted(), false);
  assert.deepEqual(await s.change({ address }), pairing);
  s.enroll(boris);
  assert.deepEqual(await s.run("admin_link"), { ok: true });
  assert.equal(s.registry().admin, slug);
  for (const bad of [at("UPPER000"), address + "team", "http://" + slug + "." + host, slug, null])
    assert.throws(() => forced({ op: "change_responsible", phone, address: bad }));
});

test("a handover that is cut at any step is finished by the same command", async (t) => {
  const s = await server(t);
  // Before the place is taken away nothing has changed, and the accounts still agree.
  s.write("says", "nothing");
  await assert.rejects(s.change());
  assert.equal(s.doubted(), true);
  assert.equal(s.registry().admin, s.slug);
  s.drop("says");
  assert.deepEqual(await s.run("resume"), { ok: true });
  assert.equal(s.doubted(), false);
  // After it nobody has the place until the command has run to its end.
  s.bot.fails = "change_responsible";
  for (let n = 0; n < 2; n++) {
    await assert.rejects(s.change());
    assert.equal(s.registry().admin, null);
    assert.equal(s.registry().handover.from.slug, s.slug);
    assert.deepEqual(await s.run("resume"), confirm);
    assert.deepEqual(await s.run("admin_link"), confirm);
  }
  delete s.bot.fails;
  // The answer can be lost: a repeat gives a code again. So it does before the
  // enrolment, after it, and after the link.
  assert.deepEqual(await s.change(), pairing);
  assert.deepEqual(await s.change(), pairing);
  s.enroll(boris);
  assert.deepEqual(await s.change(), pairing);
  s.enroll(boris);
  assert.deepEqual(await s.run("admin_link"), { ok: true });
  assert.deepEqual(await s.change(), pairing);
  assert.deepEqual(await s.run("admin_link"), { reason: "not_enrolled" });
  assert.deepEqual(s.links(), [boris.user]);
});

test("nothing else begins while a handover runs, also when its connection is gone", async (t) => {
  const s = await server(t);
  s.write("wait", "");
  const { service: _, ...on } = s.on;
  const command = spawn(
    process.execPath,
    [
      "--input-type=module",
      "-e",
      `import { alone } from ${JSON.stringify(import.meta.resolve("./vm.mjs"))};
const on = { ...JSON.parse(process.argv[1]), service: () => ({ reachable: true }) };
await alone({ op: "change_responsible", phone: "+10000000000" }, 1, on);`,
      JSON.stringify(on),
    ],
    { stdio: "ignore" },
  );
  t.after(() => command.kill("SIGKILL"));
  await until(() => s.has("asked"));
  const refused = async () => {
    for (const [op, extra] of [
      ["resume"],
      ["admin_link"],
      ["ai_key", { key: "fixture-vendor-key" }],
      ["change_responsible", { phone }],
    ])
      assert.deepEqual(await s.run(op, extra, 1000), busy);
    assert.equal(s.doubted(), true);
    assert.deepEqual([s.calls, s.sent], [[], []]);
    const copy = spawnSync("flock", ["-n", s.on.state, "true"]);
    assert.equal(copy.status, 1);
  };
  await refused();
  command.kill("SIGKILL");
  await once(command, "exit");
  await refused();
  s.drop("wait");
  await until(() => s.registry().admin === null);
  await until(() => spawnSync("flock", ["-n", s.on.state, "true"]).status === 0);
  assert.deepEqual(await s.run("resume", {}, 1001), confirm);
});

test("a command that comes late does nothing after a newer one", async (t) => {
  const s = await server(t);
  const [bob, clara] = [s.hire("Boris"), s.hire("Clara")];
  assert.deepEqual(await s.change({ address: at(clara) }, 1002), pairing);
  for (const request of [1001, 1002])
    assert.deepEqual(await s.change({ address: at(bob) }, request), busy);
  assert.equal(s.registry().handover.to, clara);
  assert.deepEqual(await s.run("resume", {}, 1001), busy);
  assert.deepEqual(await s.run("ai_key", { key: "fixture-vendor-key" }, 1001), busy);
  assert.deepEqual(await s.change({ address: at(bob) }, 1003), pairing);
  assert.equal(s.registry().handover.to, bob);
});
test("a command that a copy or an update holds up is not run later either", async (t) => {
  const s = await server(t);
  const before = JSON.stringify(s.registry());
  const fd = openSync(s.on.state, constants.O_DIRECTORY);
  const lock = spawnSync("flock", ["-n", "3"], { stdio: ["ignore", "ignore", "ignore", fd] });
  assert.equal(lock.status, 0);
  for (const op of ["resume", "admin_link"]) assert.deepEqual(await s.run(op), busy);
  assert.deepEqual(await s.change({}, 10), busy);
  assert.equal(s.doubted(), false);
  assert.deepEqual(await s.run("ai_key", { key: "fixture-vendor-key" }, 11), { ok: true });
  closeSync(fd);
  assert.deepEqual(await s.change({}, 10), busy);
  assert.deepEqual(s.calls, []);
  assert.equal(JSON.stringify(s.registry()), before);
});

for (const paused of [false, true])
  test("a stopped bot is refused before anything changes, intake paused: " + paused, async (t) => {
    const s = await server(t);
    const before = JSON.stringify(s.registry());
    Object.assign(s.bot, { owner: null, waiting: false, paused });
    assert.deepEqual(await s.change(), { reason: "bot_stopped" });
    assert.equal(JSON.stringify(s.registry()), before);
    assert.equal(s.doubted(), false);
    assert.equal(s.has("asked"), false);
  });
test("a refused handover leaves no doubt behind, and takes none away", async (t) => {
  const s = await server(t);
  for (const [says, reason] of [
    ["Full", "full"],
    ["Unknown person", "unknown_person"],
    ["Updating, try again in a few minutes", "busy"],
  ]) {
    s.write("says", says);
    assert.deepEqual(await s.change(), { reason });
    assert.equal(s.doubted(), false);
    s.write("unproven", "");
    assert.deepEqual(await s.change(), { reason });
    assert.equal(s.doubted(), true);
    s.drop("unproven");
  }
  // Other words do not tell how far the helper came.
  s.write("says", "Unavailable");
  await assert.rejects(s.change());
  assert.equal(s.doubted(), true);
  assert.deepEqual(
    s.calls.filter((op) => op !== "responsible"),
    [],
  );
});

test("after data came back the enrolment has to be the administrator's", async (t) => {
  for (const owner of [boris, { ...boris, name: "Anna" }, null]) {
    const s = await server(t);
    s.write("unproven", "");
    Object.assign(s.bot, { owner, waiting: !owner, paused: true });
    for (const op of ["resume", "admin_link"]) assert.deepEqual(await s.run(op), confirm);
    assert.equal(s.bot.paused, true);
    assert.equal(s.doubted(), true);
    assert.deepEqual(await s.change(), pairing);
    assert.deepEqual(await s.run("resume"), { ok: true });
    s.enroll(anna);
    assert.deepEqual(await s.run("admin_link"), { ok: true });
    assert.equal(s.registry().admin, s.slug);
    assert.deepEqual(s.links(), [anna.user]);
  }
});
test("after data came back the same administrator goes on with resume alone", async (t) => {
  const s = await server(t);
  s.write("unproven", "");
  s.bot.paused = true;
  s.bot.fails = "resume";
  await assert.rejects(s.run("resume"));
  assert.equal(s.doubted(), true);
  delete s.bot.fails;
  assert.deepEqual(await s.run("resume"), { ok: true });
  assert.equal(s.doubted(), false);
  assert.equal(s.bot.paused, false);
});
test("no link is sent while messages are paused", async (t) => {
  const s = await server(t);
  s.bot.paused = true;
  assert.deepEqual(await s.run("admin_link"), { reason: "paused" });
  assert.deepEqual(s.sent, []);
  await s.run("resume");
  assert.deepEqual(await s.run("admin_link"), { ok: true });
});

// The controller in front of that server.
async function company(t) {
  const s = await server(t);
  const file = join(s.on.state, "controller");
  const hosting = new FakeHosting();
  let now = 1000;
  const lines = [];
  const options = {
    file,
    desired,
    hosting: new Hetzner(config, hosting.call.bind(hosting)),
    register: async () => config.key,
    install: async () => {},
    now: () => now,
    apply: async () => s.rollback ?? { result: "rolled_back" },
    async execute(_order, line) {
      lines.push(line);
      const { request, ...body } = line;
      if (body.op === "connect") return { ...pairing, username: "team_bot" };
      if (body.op === "recover_data") {
        if (!s.recovery) throw Error();
        return s.recovery;
      }
      if (body.op === "enrollment")
        return s.bot.owner ? { enrolled: true } : { enrolled: false, ...pairing };
      const input = forced(body);
      const answer = receipt(input, await alone(input, request, s.on));
      if (s.lost) throw Error();
      return answer;
    },
  };
  let controller = new Controller(options);
  t.after(() => controller.close());
  seed(controller, 1);
  const request = (op, extra = {}) => controller.request({ company: "lipa", op, ...extra });
  await request("create", { requestId: "order-lipa", cents: 899, phone });
  await controller.tick();
  const save = (fields) => controller.save({ ...controller.get("lipa"), ...fields });
  save({ pairCode: undefined, pollAt: undefined });
  return Object.assign(s, {
    lines,
    request,
    save,
    order: () => controller.get("lipa"),
    set: (time) => (now = time),
    restart() {
      controller.close();
      controller = new Controller(options);
    },
    async minute() {
      now += 60000;
      await controller.tick();
    },
  });
}
const reason = async (answer) => (await answer).reason;

test("each command has a higher number than the last, also after the clock went back", async (t) => {
  const s = await company(t);
  const numbers = () => s.lines.filter((line) => line.request).map((line) => line.request);
  assert.equal((await s.request("resume")).ok, true);
  assert.equal((await s.request("resume")).ok, true);
  s.set(5000);
  assert.equal((await s.request("admin_link")).ok, true);
  s.set(400);
  s.restart();
  assert.equal((await s.request("ai_key", { key: "fixture-vendor-key" })).ok, true);
  assert.equal((await s.request("change_responsible", { phone })).pairCode, pairing.pairCode);
  assert.deepEqual(numbers(), [1000, 1001, 5000, 5001, 5002]);
  // An older copy of the controller's own data: its clock is ahead of the last number.
  s.set(9000);
  s.save({ request: 1000 });
  assert.equal((await s.request("resume")).ok, true);
  for (const line of s.lines.filter(({ op }) => ["enrollment", "connect"].includes(op)))
    assert.equal(line.request, undefined);
});
test("only a command that went through changes the order", async (t) => {
  const s = await company(t);
  s.write("unproven", "");
  Object.assign(s.bot, { owner: null, waiting: true });
  s.save({ paused: true, pairCode: "pair 000000", pollAt: 777, linkFailures: 1 });
  const fields = ({ paused, pairCode, pollAt, linkFailures }) => ({
    paused,
    pairCode,
    pollAt,
    linkFailures,
  });
  const before = fields(s.order());
  assert.equal(await reason(s.request("resume")), "confirm_responsible");
  s.write("says", "Full");
  assert.equal(await reason(s.request("change_responsible", { phone })), "full");
  assert.deepEqual(fields(s.order()), before);
  s.drop("says");
  assert.equal((await s.request("change_responsible", { phone })).ok, undefined);
  assert.equal(s.order().pairCode, pairing.pairCode);
  assert.equal(s.order().linkFailures, undefined);
});
test("a pending link waits for the operator's resume and is then sent once", async (t) => {
  const s = await company(t);
  s.bot.paused = true;
  s.save({ paused: true, pollAt: 0 });
  for (let n = 0; n < 5; n++) await s.minute();
  assert.deepEqual(s.links(), []);
  assert.equal((await s.request("resume")).ok, true);
  for (let n = 0; n < 3; n++) await s.minute();
  assert.deepEqual(s.links(), [anna.user]);
});
test("a refused handover sends no link to the administrator who is there", async (t) => {
  const s = await company(t);
  s.write("says", "Full");
  assert.equal(await reason(s.request("change_responsible", { phone })), "full");
  s.drop("says");
  for (let n = 0; n < 2; n++) await s.minute();
  assert.deepEqual(s.links(), []);
});
test("a link that the operator asks for right after the pairing ends the code", async (t) => {
  const s = await company(t);
  s.save({ pairCode: "pair 000000", pollAt: 61000 });
  assert.equal((await s.request("admin_link")).ok, true);
  assert.equal(s.order().pairCode, undefined);
  for (let n = 0; n < 2; n++) await s.minute();
  assert.deepEqual(s.links(), [anna.user]);
});
const waiting = { owner: null, waiting: true };
for (const [name, bring, enrolment] of [
  ["a recovery", async (s) => ((s.recovery = { ok: true }), s.request("recover_data"))],
  ["a rollback", async (s) => (s.save({ previous: { ...desired } }), s.request("rollback"))],
  [
    "a recovery with an unclear end",
    async (s) => ((s.recovery = { reason: "recovery_failed" }), s.request("recover_data")),
  ],
  ["a recovery without an answer", async (s) => s.request("recover_data")],
  [
    "a rollback with an unclear end",
    async (s) => {
      s.rollback = { reason: "release_invalid" };
      s.save({ previous: { ...desired } });
      await s.request("rollback");
    },
  ],
  ["a recovery that the controller does not know of", async () => {}],
].flatMap(([name, bring]) => [
  [name, bring, { owner: boris }],
  [name + ", in a copy that waits for a pairing", bring, waiting],
]))
  test("the server itself asks who is responsible after " + name, async (t) => {
    const s = await company(t);
    s.save({ pairCode: "pair 000000", pollAt: 0 });
    s.write("unproven", "");
    Object.assign(s.bot, enrolment);
    await bring(s);
    for (let n = 0; n < 5; n++) await s.minute();
    assert.equal(await reason(s.request("resume")), "confirm_responsible");
    assert.equal(await reason(s.request("admin_link")), "confirm_responsible");
    assert.deepEqual(s.links(), []);
    s.lost = true;
    assert.equal(await reason(s.request("change_responsible", { phone })), "unavailable");
    s.lost = false;
    assert.equal((await s.request("change_responsible", { phone })).pairCode, pairing.pairCode);
    assert.equal((await s.request("resume")).ok, true);
    s.enroll(anna);
    for (let n = 0; n < 5; n++) await s.minute();
    assert.deepEqual(s.links(), [anna.user]);
    assert.equal(s.registry().admin, s.slug);
  });
for (const op of ["recover_data", "rollback"])
  test("a code from before is not shown after " + op, async (t) => {
    const s = await company(t);
    s.recovery = { ok: true };
    s.save({ pairCode: "pair 000000", pollAt: 0, previous: { ...desired } });
    await s.request(op);
    const { paused, pairCode, pollAt } = s.order();
    assert.deepEqual([paused, pairCode, pollAt], [true, undefined, undefined]);
  });
