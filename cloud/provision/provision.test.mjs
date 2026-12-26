import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import {
  appendFileSync,
  cpSync,
  mkdirSync,
  mkdtempSync,
  readFileSync,
  readdirSync,
  rmSync,
  writeFileSync,
} from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { pathToFileURL } from "node:url";
import { Hetzner, PurchaseRefused } from "./hetzner.mjs";
import { cloudInit, firstBoot } from "./init.mjs";
import { FakeHosting, config, desired } from "./fake.mjs";
const order = { ...desired, generation: "a".repeat(32), company: "lipa" };
test("Hetzner includes IPv4 and attaches the management firewall, SSH key and generation at creation", async () => {
  const fake = new FakeHosting();
  const { calls } = fake;
  const h = new Hetzner(config, fake.call.bind(fake));
  assert.equal(await h.price(), 899);
  await h.create(order, await h.prepare(order));
  const body = calls.at(-1).body;
  assert.deepEqual(body.ssh_keys, [1]);
  assert.deepEqual(body.firewalls, [{ firewall: 2 }]);
  assert.equal(body.labels.generation, order.generation);
  assert.deepEqual(calls.find((c) => c.path === "/firewalls" && c.body).body.rules, [
    { direction: "in", protocol: "tcp", port: "22", source_ips: ["127.0.0.1/32"] },
    { direction: "in", protocol: "tcp", port: "443", source_ips: ["0.0.0.0/0"] },
  ]);
  assert.equal(body.user_data, cloudInit(config, order));
  assert.doesNotMatch(body.user_data, /SENTINEL/);
  assert(Buffer.byteLength(body.user_data) < 32768);
  assert.match(body.user_data, /policy drop/);
  assert.match(body.user_data, /^ {2}tcp dport 443 accept$/m);
  assert.match(body.user_data, /AllowUsers cloud-operator/);
});
test("reconciliation refuses duplicate generation labels and unexpected firewall access", async () => {
  const fake = new FakeHosting();
  const h = new Hetzner(config, fake.call.bind(fake));
  assert.equal(await h.find(order), null);
  const request = await h.prepare(order);
  const vm = await h.create(order, request);
  assert.deepEqual(await h.find(order), vm);
  fake.servers.push({ ...fake.servers[0], id: 99 });
  await assert.rejects(h.find(order));
  const [ssh, https] = fake.calls.find((c) => c.body?.rules).body.rules;
  const existing = (...rules) =>
    new Hetzner(config, (path, ...args) =>
      path.startsWith("/firewalls") ? { firewalls: [{ id: 2, rules }] } : fake.call(path, ...args),
    ).prepare(order);
  for (const rules of [
    [ssh],
    [https],
    [https, https],
    [ssh, https, { ...https, port: "80" }],
    [{ ...ssh, source_ips: ["0.0.0.0/0"] }, https],
  ])
    await assert.rejects(existing(...rules));
  // The provider may list them in another order and with more fields.
  assert.deepEqual((await existing({ ...https, description: null }, ssh)).firewalls, [
    { firewall: 2 },
  ]);
});

function purchase(t, ...responses) {
  const fake = new FakeHosting();
  const attempts = [];
  t.mock.method(globalThis, "fetch", async (url, { method, body }) => {
    const path = url.slice("https://api.hetzner.cloud/v1".length);
    const data = body && JSON.parse(body);
    if (path === "/servers" && method === "POST") {
      attempts.push(data);
      const status = responses.shift();
      if (status) return new Response(null, { status });
    }
    return Response.json(await fake.call(path, data, method));
  });
  const hosting = new Hetzner(config);
  return { attempts, buy: async () => hosting.create(order, await hosting.prepare(order)) };
}

test("a definite refusal tries the same order once in Falkenstein", async (t) => {
  const { attempts, buy } = purchase(t, 412);
  await buy();
  assert.equal(attempts[0].location, "nbg1");
  assert.deepEqual(attempts, [attempts[0], { ...attempts[0], location: "fsn1" }]);
});

for (const [responses, locations, refused] of [
  [[422, 412], ["nbg1", "fsn1"], true],
  [[408], ["nbg1"], false],
  [[503], ["nbg1"], false],
  [[412, 503], ["nbg1", "fsn1"], false],
]) {
  test("purchase stops after " + responses.join(" then "), async (t) => {
    const { attempts, buy } = purchase(t, ...responses);
    await assert.rejects(buy(), (error) => error instanceof PurchaseRefused === refused);
    assert.deepEqual(
      attempts.map((r) => r.location),
      locations,
    );
  });
}

test("the approved German price must cover both the server and IPv4 in both locations", async () => {
  for (const component of ["server_types", "primary_ips"]) {
    const result = await new FakeHosting().call("/pricing");
    result.pricing[component][0].prices = [
      result.pricing[component][0].prices[0],
      { location: "fsn1", price_monthly: { net: "12.00" } },
    ];
    await assert.rejects(new Hetzner(config, () => result).price());
  }
});

test("cloud-init waits for dpkg and supplies pdftotext before the worker installer", () => {
  const commands = cloudInit(config, order)
    .split("\n")
    .filter((line) => line.startsWith("apt-get "));
  for (const name of ["poppler-utils", "python3-docx", "python3-openpyxl"])
    assert.ok(commands.some((line) => line.includes("install") && line.split(" ").includes(name)));
  for (const line of commands) assert.match(line, /DPkg::Lock::Timeout=[1-9]\d*/);
});

test("the digest of the first boot covers every file that the script carries, and its own source", async (t) => {
  const from = new URL("..", import.meta.url).pathname;
  const script = cloudInit(config, order);
  const sources = readdirSync(join(from, "provision"), { withFileTypes: true })
    .filter((entry) => entry.isFile())
    .map((entry) => "provision/" + entry.name);
  const carried = [];
  for (const file of [...sources, "bundle/install.sh"]) {
    const dir = mkdtempSync(join(tmpdir(), "first-boot-"));
    t.after(() => rmSync(dir, { recursive: true, force: true }));
    cpSync(join(from, "provision"), join(dir, "provision"), { recursive: true });
    mkdirSync(join(dir, "bundle"));
    cpSync(join(from, "bundle/install.sh"), join(dir, "bundle/install.sh"));
    appendFileSync(join(dir, file), "\n");
    const changed = await import(pathToFileURL(join(dir, "provision/init.mjs")));
    const differs = changed.firstBoot !== firstBoot;
    if (changed.cloudInit(config, order) !== script) carried.push(file);
    assert.equal(differs, carried.includes(file) || file === "provision/init.mjs", file);
  }
  assert.ok(carried.includes("bundle/install.sh") && carried.includes("provision/bootstrap"));
});
test("a server gets the files that the digest was made of, also when they change later", async (t) => {
  const from = new URL("..", import.meta.url).pathname;
  const dir = mkdtempSync(join(tmpdir(), "first-boot-"));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  cpSync(join(from, "provision"), join(dir, "provision"), { recursive: true });
  mkdirSync(join(dir, "bundle"));
  cpSync(join(from, "bundle/install.sh"), join(dir, "bundle/install.sh"));
  const loaded = await import(pathToFileURL(join(dir, "provision/init.mjs")));
  assert.equal(loaded.firstBoot, firstBoot);
  appendFileSync(join(dir, "provision/bootstrap"), "\n");
  assert.equal(loaded.cloudInit(config, order), cloudInit(config, order));
});
test("a server is ready when the page is there, and by no other answer", (t) => {
  const source = readFileSync(new URL("bootstrap", import.meta.url), "utf8");
  const [ready] = /^ready\(\) \{[^]*?^\}/mu.exec(source);
  const dir = mkdtempSync(join(tmpdir(), "ready-"));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  for (const [name, text] of [
    ["systemctl", "true"],
    ["curl", "printf $CODE; exit $EXIT"],
  ])
    writeFileSync(join(dir, name), "#!/bin/bash\n" + text + "\n", { mode: 0o700 });
  for (const [CODE, EXIT, ok] of [
    ["200", "0", true],
    ["200", "18", false],
    ["200", "28", false],
    ["204", "0", false],
    ["302", "0", false],
    ["500", "0", false],
  ]) {
    const env = { CODE, EXIT, PATH: dir + ":/usr/bin:/bin" };
    const { status } = spawnSync("bash", ["-euo", "pipefail", "-c", ready + "\nready"], { env });
    assert.equal(status === 0, ok, CODE + " and exit " + EXIT);
  }
});
