import { exerciseBackup } from "./backup-smoke.mjs";
import { exerciseUpdates } from "./update-smoke.mjs";
import { execFileSync, spawn, spawnSync } from "node:child_process";
import { once } from "node:events";
import {
  copyFileSync,
  mkdirSync,
  readFileSync,
  readlinkSync,
  symlinkSync,
  writeFileSync,
} from "node:fs";
import { join } from "node:path";
import { setTimeout as sleep } from "node:timers/promises";
import { createHash } from "node:crypto";
import { gzipSync } from "node:zlib";
import assert from "node:assert/strict";
import { fixtures, telegramRequest, clean } from "./onboarding.mjs";
import { exerciseWatch } from "./watch-smoke.mjs";
import { StorageBox } from "../controller/storage.mjs";
import { Controller } from "../controller/controller.mjs";
import { FakeHosting } from "./fake.mjs";
import { Hetzner } from "./hetzner.mjs";
import { access, execute } from "./transport.mjs";
import { install, register } from "./install.mjs";

assert.equal(process.env.GITHUB_ACTIONS, "true");
const { TMPDIR: dir, RUNNER_TEMP, GITHUB_SHA: release, GITHUB_REF: ref } = process.env;
const artifact = join(RUNNER_TEMP, "company");
const ssh = join(dir, "operator");
const gh = execFileSync("which", ["gh"], { encoding: "utf8" }).trim();
const hash = (file) => createHash("sha256").update(readFileSync(file)).digest("hex");
symlinkSync(artifact, join(dir, release));
const next = join(RUNNER_TEMP, "next");
copyFileSync(join(artifact, "opencode"), join(next, "opencode"));
const promote = (folder) => {
  const pins = {
    release,
    serviceDigest: hash(join(folder, "company.tgz")),
    workerDigest: hash(join(folder, "opencode")),
  };
  writeFileSync(join(folder, "promotion.json"), JSON.stringify(pins));
  return pins;
};
const first = promote(artifact),
  second = promote(next);
const other = join(dir, "next");
mkdirSync(other);
symlinkSync(next, join(other, release));
const store = (pins) => (pins.serviceDigest === first.serviceDigest ? dir : other);
execFileSync("ssh-keygen", ["-q", "-t", "ed25519", "-f", ssh, "-N", ""]);
const key = readFileSync(ssh + ".pub", "utf8")
  .split(" ")
  .slice(0, 2)
  .join(" ");
const ip = "127.0.0.1";
const fake = new FakeHosting();
const command = (args, input) =>
  execFileSync("sudo", ["bash", "cloud/provision/storage-fixture", ...args], {
    input,
    stdio: ["pipe", "ignore", "ignore"],
  });
const keyFile = join(dir, "storage-key");
execFileSync("ssh-keygen", ["-q", "-t", "ed25519", "-f", keyFile, "-N", ""]);
execFileSync("ssh-keygen", ["-q", "-t", "ed25519", "-f", join(dir, "storage-host"), "-N", ""]);
fake.addAccount = (body) =>
  command(
    ["create", body.home_directory, keyFile + ".pub", join(dir, "storage-host")],
    body.password + "\n",
  );
fake.removeAccount = () => command(["delete"]);
const test = await fixtures();
const controller = new Controller({
  file: join(dir, "company.db"),
  canary: "lipa",
  apply: async (order, target, op) =>
    (await import("./install.mjs")).apply(
      { ssh, releases: store(target), current: store(order) },
      order,
      target,
      op,
    ),

  telegramRequest,
  storage: new StorageBox(
    {
      id: 42,
      keyFile,
      hostKey: readFileSync(join(dir, "storage-host.pub"), "utf8").split(" ").slice(0, 2).join(" "),
      hosting: "fixture",
    },
    fake.storage.bind(fake),
  ),
  desired: {
    zone: "setup.example",
    policy: {
      provider: "Example",
      endpoint: "https://127.0.0.1:18444/v1/chat/completions",
      model: "fixture",
      // OpenCode counts the system prompt and tool schemas before the first turn.
      context: 32768,
      input: 100,
      output: 300,
      limit: 100000000,
    },
    ...first,
    firstBoot: JSON.parse(readFileSync(join(artifact, "manifest.json"))).firstBoot,
    template: "v1",
    settings: { chainLetters: 17 },
  },
  hosting: new Hetzner({ address: ip, key, ghDigest: hash(gh) }, fake.call.bind(fake)),
  execute: (order, body) => execute(ssh, order, body),
  access: (order) => access(ssh, order),
  register: (order) => register(ssh, order),
  install: (order, profile) => install({ ssh, gh, releases: dir }, order, profile),
});
try {
  const start = await test.create(controller);
  let script = fake.calls.find((c) => c.body?.user_data).body.user_data;
  // As in WP1's smoke, test the attestation on the current PR ref only on the runner.
  assert.match(ref, /^refs\/[a-zA-Z0-9_./-]+$/);
  const installer = readFileSync("cloud/bundle/install.sh", "utf8");
  const encode = (text) => gzipSync(text).toString("base64");
  script = script.replace(encode(installer), encode(installer.replace("refs/heads/main", ref)));
  writeFileSync(join(dir, "init"), script);
  const init = spawn("sudo", ["bash", join(dir, "init")], {
    stdio: "inherit",
  });
  assert.equal((await once(init, "close"))[0], 0);
  await controller.tick();
  // The first boot has put the release's own installer in the place of that copy.
  execFileSync("sudo", ["rm", "/opt/company/install.sh"]);
  execFileSync("sudo", ["tee", "/opt/company/install.sh"], {
    input: installer.replace("refs/heads/main", ref),
    stdio: ["pipe", "ignore", "inherit"],
  });
  assert.ok(controller.get("lipa").hostKey);
  assert.equal(controller.get("lipa").state, "active");
  assert.equal(
    execFileSync("systemctl", ["is-enabled", "1ma-backup.timer"], { encoding: "utf8" }).trim(),
    "enabled",
  );
  await test.onboard(controller, fake, start);
  const request = async (op) => clean(await controller.request({ company: "lipa", op }));
  const order = controller.get("lipa");
  await assert.rejects(execute(ssh, order, { op: "restart", unit: "ssh" }));
  await assert.rejects(execute(ssh, { ...order, generation: "0".repeat(32) }, { op: "status" }));
  await assert.rejects(execute(ssh, { ...order, hostKey: key }, { op: "status" }));
  const other = ssh + "-other";
  execFileSync("ssh-keygen", ["-q", "-t", "ed25519", "-f", other, "-N", ""]);
  await assert.rejects(execute(other, order, { op: "status" }));
  assert.equal((await request("status")).release, release);
  assert.equal((await request("diagnostics")).units[0].state, "active");
  const session = await request("access");
  assert.ok(session.port);
  assert.equal((await fetch("http://127.0.0.1:" + session.port + "/api/v1/threads")).status, 401);
  await exerciseWatch(controller, fake, request);
  // A file in the place of the link: the repair puts the link back and leaves the release alone.
  const drifted = { "company.service": "provision", "1ma-people-sweep.timer": "people" };
  const installed = (unit) => "/etc/systemd/system/" + unit;
  for (const unit of Object.keys(drifted))
    execFileSync("sudo", ["sed", "-i", "$a # drift", installed(unit)]);
  execFileSync("sudo", ["systemctl", "stop", "1ma-backup.timer"]);
  const repair = await request("restore_settings");
  assert.deepEqual(repair.changed?.sort(), ["1ma-backup.timer", "company.service", "people-units"]);
  assert.deepEqual((await request("restore_settings")).changed, []);
  for (const [unit, folder] of Object.entries(drifted)) {
    assert.match(readlinkSync(installed(unit)), /^\/opt\/company\//);
    assert.equal(
      readFileSync(installed(unit), "utf8"),
      readFileSync("cloud/" + folder + "/" + unit, "utf8"),
    );
  }
  execFileSync("systemctl", ["is-active", "--quiet", "1ma-backup.timer"]);
  const pid = () =>
    execFileSync("systemctl", ["show", "-p", "MainPID", "--value", "company"], {
      encoding: "utf8",
    }).trim();
  assert.equal((await request("pause")).ok, true);
  // The question to the bot's own server does nothing unless its command is there.
  const service = (args, input) =>
    spawnSync(
      "sudo",
      [
        ..."setpriv --reuid=cloud-service --regid=cloud-service --clear-groups".split(" "),
        ..."env -i -C /var/lib/1ma PATH=/usr/bin:/bin HOME=/var/lib/1ma".split(" "),
        ..."BB_SERVER_URL=http://127.0.0.1:38886 BB_DATA_DIR=/var/lib/1ma/data".split(" "),
        "/opt/company/service/bin/node",
        ...args,
      ],
      { encoding: "utf8", input },
    );
  const code = service(
    ["/opt/company/vm.mjs", "service"],
    JSON.stringify({ input: { op: "resume" }, parent: 1 }),
  ).status;
  const intake = service(["/opt/company/release-check.mjs", "state"]).stdout.trim();
  assert.deepEqual([code, intake], [64, "paused"]);
  // A command that is killed while the bot's server is slow leaves nobody behind who
  // could still change the bot.
  const waiting = () =>
    spawnSync("pgrep", ["-u", "cloud-service", "-f", "vm.mjs service"]).status === 0;
  execFileSync("sudo", ["systemctl", "kill", "--signal=SIGSTOP", "company"]);
  try {
    const lost = request("resume");
    for (let n = 0; n < 100 && !waiting(); n++) await sleep(100);
    assert.ok(waiting());
    execFileSync("sudo", ["pkill", "-KILL", "-u", "root", "-f", "^/opt/company/.*/vm.mjs$"]);
    await sleep(1000);
    assert.equal(waiting(), false);
    assert.equal((await lost).reason, "unavailable");
  } finally {
    execFileSync("sudo", ["systemctl", "kill", "--signal=SIGCONT", "company"]);
  }
  const before = pid();
  assert.equal((await request("restart")).ok, true);
  assert.notEqual(before, pid());
  assert.equal((await request("resume")).ok, true);
  assert.equal((await request("diagnostics")).units[0].state, "active");
  await exerciseUpdates(controller, request, test.telegram, artifact, next, second);
  await exerciseBackup(controller, fake, request, test);
} finally {
  controller.close();
  await test.stop();
}
