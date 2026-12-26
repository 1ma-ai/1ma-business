import { request } from "node:http";
import { execFileSync, spawnSync } from "node:child_process";
import {
  mkdirSync,
  rmSync,
  closeSync,
  constants,
  existsSync,
  fsyncSync,
  openSync,
  readSync,
  readFileSync,
  writeFileSync,
  writeSync,
} from "node:fs";
import { isDeepStrictEqual } from "node:util";
import { intake } from "../people/people.mjs";
import {
  assistantVersion,
  forced,
  numbered,
  priorities,
  projectHealth,
  receipt,
  units,
} from "./operations.mjs";

const root = "/opt/company/";
const url = "http://127.0.0.1:38886";
const home = "/var/lib/1ma";
const options = {
  encoding: "utf8",
  stdio: ["pipe", "pipe", "ignore"],
  maxBuffer: 65536,
  timeout: 10000,
  env: { PATH: "/usr/bin:/bin" },
};

export function readHealth(path) {
  try {
    const fd = openSync(path, constants.O_RDONLY | constants.O_NOFOLLOW | constants.O_NONBLOCK);
    try {
      const bytes = Buffer.alloc(8193);
      const size = readSync(fd, bytes);
      if (size === bytes.length) return "unknown";
      return projectHealth(JSON.parse(bytes.toString("utf8", 0, size)));
    } finally {
      closeSync(fd);
    }
  } catch {
    return "unknown";
  }
}

export function diagnostics(lines, run = execFileSync) {
  const states = units.map((unit) => {
    const text = run("systemctl", ["show", unit, "-p", "ActiveState", "-p", "NRestarts"], options);
    return {
      unit,
      state: /^ActiveState=(\w+)$/m.exec(text)?.[1] ?? "unknown",
      restarts: Number(/^NRestarts=(\d+)$/m.exec(text)?.[1] ?? 0),
    };
  });
  const journal = run(
    "journalctl",
    [
      "--no-pager",
      "-o",
      "json",
      "--output-fields=_SYSTEMD_UNIT,PRIORITY",
      "-p",
      "err",
      "-n",
      String(lines),
      ...units.flatMap((unit) => ["-u", unit]),
    ],
    options,
  );
  const errors = [];
  for (const line of journal.trim().split("\n")) {
    if (!line) continue;
    const { _SYSTEMD_UNIT: unit, PRIORITY: priority } = JSON.parse(line);
    if (units.includes(unit) && /^[0-3]$/.test(priority))
      errors.push({ unit, code: priorities[Number(priority)] });
  }
  return receipt({ op: "diagnostics", lines }, { units: states, errors });
}

async function project(sdk) {
  const path = home + "/team";
  const hosts = (await sdk.hosts.list()).filter((h) => h.status === "connected");
  if (hosts.length !== 1) throw Error();
  const hostId = hosts[0].id;
  const found = (await sdk.projects.list()).find((p) =>
    p.sources.some((s) => s.hostId === hostId && s.path === path),
  );
  if (found) return found.id;
  mkdirSync(path, { recursive: true, mode: 0o700 });
  const result = await sdk.projects.create({
    name: "Team",
    source: { type: "local_path", path, hostId },
  });
  return result.id;
}
function connectorCli(args) {
  return JSON.parse(
    execFileSync(
      process.execPath,
      [root + "service/node_modules/bb-app/dist/bb.js", "bot", "connector", ...args],
      { ...options, env: process.env, cwd: home },
    ),
  );
}

export async function manage(input, sdk, agents, token, connector = connectorCli) {
  const rpc = (method, args) =>
    sdk.plugins.callRpc({
      pluginId: "1ma-bots",
      method: "bots.v2." + method,
      input: args,
      outputSchema: { parse: (value) => value },
    });
  if (input.op === "connector_add") {
    const { bots } = await rpc("list", {});
    if (bots.length !== 1 || !/^bot_[0-9a-f]{16}$/.test(bots[0].id)) throw Error();
    const botId = bots[0].id;
    const { ticket, file } = connector(["prepare", botId]);
    if (!/^[a-f0-9]{32}$/.test(ticket) || !file.endsWith("/" + botId + "." + ticket + ".env"))
      throw Error();
    writeFileSync(file, input.content, { flag: "wx", mode: 0o600 });
    try {
      if (connector(["provision", botId, input.kind, ticket]).ok !== true) throw Error();
      return { ok: true };
    } finally {
      rmSync(file, { force: true });
    }
  }
  if (input.op === "pause" || input.op === "resume") {
    const paused = input.op === "pause";
    const result = await rpc("setIntake", { paused });
    if (result.paused !== paused) throw Error();
    return { ok: true };
  }
  if (["enrollment", "responsible"].includes(input.op)) {
    const { bots } = await rpc("list", {});
    if (bots.length !== 1) throw Error();
    const target = { botId: bots[0].id };
    const owner = await rpc("telegramOwner", target);
    const code = () => rpc("telegramCode", target);
    if (input.op === "enrollment")
      return owner ? { enrolled: true } : { enrolled: false, ...(await code()) };
    // A bot that waits for its pairing has a code. One that has stopped has neither.
    const reachable =
      !!owner ||
      (await code().then(
        () => true,
        () => false,
      ));
    const [{ state }] = await rpc("telegramHealth", {});
    return { owner, reachable, paused: state === "paused" };
  }
  const installAssistant = async (connect) => {
    let timezone = input.timezone;
    const { bots } = await rpc("list", {});
    if (bots.length > 1) throw Error();
    if (bots.length) {
      const current = await rpc("exportPackage", { botId: bots[0].id });
      if (current.id !== "team-assistant") throw Error();
      if (current.version === assistantVersion) return false;
      if (current.version > assistantVersion) throw Error();
      timezone = current.timezone;
    }
    const result = await rpc("importPackage", {
      package: "team-assistant",
      ...(timezone !== undefined && { timezone }),
      ...(connect &&
        !bots.length && {
          newChat: {
            projectId: await project(sdk),
            execution: {
              providerId: "acp-opencode",
              model: "acp-default",
              reasoningLevel: "medium",
            },
            permissionMode: "accept-edits",
            workplace: "folder",
          },
        }),
    });
    if (result.version !== assistantVersion || result.conflicts.length) throw Error();
    return true;
  };
  if (input.op === "connect") {
    await installAssistant(true);
    if (typeof token !== "string" || !/^\d{5,15}:[A-Za-z0-9_-]{30,64}$/.test(token)) throw Error();
  }
  if (input.op === "change_responsible" || input.op === "connect") {
    const { bots } = await rpc("list", {});
    if (bots.length !== 1) throw Error();
    const botId = bots[0].id;
    const { file, ticket } = await rpc("telegramPrepare", { botId });
    const line = input.op === "connect" ? "TELEGRAM_BOT_TOKEN='" + token + "'\n" : "";
    writeFileSync(file, line + "TELEGRAM_OWNER_PHONE='" + input.phone + "'\n", {
      flag: "wx",
      mode: 0o600,
    });
    try {
      return await rpc(input.op === "connect" ? "telegramProvision" : "telegramReenroll", {
        botId,
        ticket,
      });
    } finally {
      rmSync(file, { force: true });
    }
  }
  if (input.op !== "restore_settings") throw Error();
  const changed = [];
  for (const [pluginId, values] of Object.entries({
    "1ma-auto-updates": { providers: false, plugins: false, otherPlugins: false },
    "provider-acp": { customAgents: JSON.stringify(agents) },
    "1ma-bots": input.settings,
  })) {
    const matches = async () => {
      const saved = await sdk.plugins.getSettings({ pluginId });
      return Object.entries(values).every(([key, v]) => isDeepStrictEqual(saved.values[key], v));
    };
    if (!(await matches())) {
      await sdk.plugins.updateSettings({ pluginId, values });
      if (!(await matches())) throw Error();
      changed.push(pluginId);
    }
  }
  if (await installAssistant(false)) changed.push("template");
  return { changed };
}

function restoreUnits() {
  // More than the 90 seconds that one unit may take to stop or start.
  const each = { ...options, timeout: 120000 };
  const make = (verb) =>
    execFileSync(root + "service/cloud/provision/units", [verb], each)
      .split("\n")
      .filter(Boolean);
  const linked = make("link");
  // A unit that the release no longer has is named too, and is gone by now.
  for (const unit of linked)
    if (unit.endsWith(".timer") && existsSync("/etc/systemd/system/" + unit))
      execFileSync("systemctl", ["try-restart", unit], each);
  const changed = [...linked, ...make("start")];
  return [...new Set(changed.map((unit) => (units.includes(unit) ? unit : "people-units")))];
}

function post(socketPath, path, body, seconds) {
  return new Promise((resolve, reject) => {
    const signal = AbortSignal.timeout(seconds * 1000);
    const req = request({ socketPath, path, method: "POST", agent: false, signal }, (res) => {
      res.resume();
      resolve(res.statusCode);
    });
    req.on("error", reject);
    req.end(JSON.stringify(body));
  });
}
export async function saveAiKey(key, socketPath) {
  const status = await post(socketPath, "/check", { key }, parts.check);
  if (status === 422) return { reason: "key_refused" };
  if (status === 429) return { reason: "limit_reached" };
  if (status !== 204 || (await post(socketPath, "/key", { key }, parts.save)) !== 204)
    throw Error();
  return { ok: true };
}

// The seconds of each part: a question to the bot's own server, the people helper with
// its wait for a turn, the names and the message, the vendor's look at a key, its save.
export const parts = { service: 45, helper: 300, send: 45, check: 280, save: 5 };
function service(input, token) {
  return JSON.parse(
    execFileSync(
      "setpriv",
      [
        // It ends with this process, which holds the locks that it works under, and does
        // nothing if this process has ended before.
        "--pdeathsig=KILL",
        "--reuid=cloud-service",
        "--regid=cloud-service",
        "--clear-groups",
        process.execPath,
        import.meta.filename,
        "service",
      ],
      {
        ...options,
        env: { ...options.env, HOME: home, BB_SERVER_URL: url, BB_DATA_DIR: home + "/data" },
        timeout: parts.service * 1000,
        input: JSON.stringify({ input, token, parent: process.pid }),
      },
    ),
  );
}
// This server's own places. A test has others.
const here = {
  state: "/var/lib/1ma-backup",
  registry: "/var/lib/1ma-people/registry.json",
  profile: "/etc/1ma-proxy.json",
  gateway: "/run/1ma-proxy/admin.sock",
  helper: [root + "service/bin/node", root + "service/cloud/people/people.mjs"],
  service,
};
const json = (path) => JSON.parse(readFileSync(path, "utf8"));
// What the people helper says when it refuses. It has changed nothing then.
const refusals = {
  "Updating, try again in a few minutes": "busy",
  "Another person": "other_person",
  "Unknown person": "unknown_person",
  Full: "full",
};

// These commands run one at a time, and never one that is older than the last: its
// answer was lost, and something else has been asked for since. The people helper has
// the same files open, so they stay locked until it has ended too.
export async function alone(input, request, on = here) {
  const files = [];
  const lock = (path, flags, ...how) => {
    const fd = openSync(path, flags | constants.O_NOFOLLOW, 0o600);
    files.push(fd);
    const stdio = ["ignore", "ignore", "ignore", fd];
    const { status } = spawnSync("flock", [...how, "-n", "3"], { ...options, stdio });
    if (![0, 1].includes(status)) throw Error();
    return status === 0;
  };
  try {
    const pending = () => existsSync(on.state + "/update.json");
    if (request === undefined) {
      if (!lock(on.state, constants.O_DIRECTORY, "-s") || pending()) return { reason: "busy" };
      if (input.op === "recover_data") closeSync(files.pop());
      if (input.op === "pause") return await intake(true, () => operate(input));
      return await operate(input);
    }
    if (!lock(on.state + "/request", constants.O_RDWR | constants.O_CREAT))
      return { reason: "busy" };
    const [turn] = files;
    if (!(request > Number(readFileSync(turn, "utf8")))) return { reason: "busy" };
    writeSync(turn, String(request).padStart(16, "0"), 0);
    fsyncSync(turn);
    if (input.op === "ai_key") return await saveAiKey(input.key, on.gateway);
    // No copy, restore or update begins before the end.
    if (!lock(on.state, constants.O_DIRECTORY, "-s") || pending()) return { reason: "busy" };
    const [node, ...args] = on.helper;
    const people = (line) =>
      JSON.parse(
        execFileSync(node, args, {
          ...options,
          stdio: [...options.stdio, ...files],
          env: { PATH: "/usr/sbin:/usr/bin:/sbin:/bin" },
          timeout: parts.helper * 1000,
          input: JSON.stringify(line) + "\n",
        }),
      );
    if (input.op === "resume") return await intake(false, () => proceed(input, people, on));
    return await (input.op === "change_responsible" ? handOver : proceed)(input, people, on);
  } finally {
    for (const fd of files) closeSync(fd);
  }
}

// While this file is there, nobody has proved that the bot's enrolment and the
// administrator belong together: data came back from a copy, or a handover is half done.
const doubt = (on) => on.state + "/unproven";
async function proceed(input, people, on) {
  const { owner, paused } = on.service({ op: "responsible" });
  if (existsSync(doubt(on))) {
    const { admin, account } = json(on.registry);
    if (!admin || !owner || owner.user !== account) return { reason: "confirm_responsible" };
  }
  const answer =
    input.op === "resume"
      ? on.service(input)
      : paused
        ? { reason: "paused" }
        : await adminLink(owner, people, on.gateway);
  rmSync(doubt(on), { force: true });
  return answer;
}
function handOver({ op, phone, address }, people, on) {
  const [slug, ...host] = address ? new URL(address).hostname.split(".") : [];
  if (slug && host.join(".") !== json(on.profile).host) return { reason: "unknown_person" };
  if (!on.service({ op: "responsible" }).reachable) return { reason: "bot_stopped" };
  const begun = existsSync(doubt(on));
  if (!begun) {
    writeFileSync(doubt(on), "", { flag: "wx", mode: 0o600 });
    const folder = openSync(on.state, constants.O_DIRECTORY);
    fsyncSync(folder);
    closeSync(folder);
  }
  // The old administrator's place, session and links end before anybody new can enrol.
  const { error } = people({ verb: "admin", clear: true, slug });
  if (error) {
    const reason = refusals[error];
    if (!reason) throw Error();
    if (!begun) rmSync(doubt(on));
    return { reason };
  }
  const pairing = on.service({ op, phone });
  rmSync(doubt(on));
  return pairing;
}
export async function adminLink(owner, helper, socketPath) {
  if (!owner) return { reason: "not_enrolled" };
  const { user, language } = owner;
  const name = owner.name.trim().slice(0, 100);
  if (!name) return { reason: "name_missing" };
  let reply;
  try {
    reply = helper({ verb: "admin", name, user });
  } catch {
    return { reason: "not_sent" };
  }
  const { slug, invite, error } = reply;
  if (!invite) return { reason: refusals[error] ?? "not_sent" };
  const status = await post(
    socketPath,
    "/invite",
    { user, language, slug, invite },
    parts.send,
  ).catch(() => {});
  if (status === 204) return { ok: true };
  return { reason: status === 409 ? "not_sent" : "unknown" };
}

async function operate(input) {
  switch (input.op) {
    case "status":
      return {
        release: JSON.parse(readFileSync(root + "service/manifest.json", "utf8")).source,
        health: readHealth("/var/lib/1ma-health/status.json"),
      };
    case "diagnostics":
      return diagnostics(input.lines);
    case "backup_now":
      execFileSync("systemctl", ["start", "1ma-backup.service"], { ...options, timeout: 11000000 });
      return { ok: true };
    case "snapshots":
      return {
        snapshots: JSON.parse(
          execFileSync("/opt/1ma-backup/backup", ["snapshots"], { ...options, timeout: 240000 }),
        ),
      };
    case "recover_data":
      try {
        execFileSync(
          "systemd-run",
          [
            "--wait",
            "--quiet",
            "--collect",
            "--unit=1ma-recover",
            "/opt/1ma-backup/backup",
            "recover",
            input.snapshot,
          ],
          { ...options, timeout: 11900000 },
        );
        return { ok: true };
      } catch (error) {
        return { reason: error.status === 42 ? "newer_copy" : "recovery_failed" };
      }
    case "restart":
      execFileSync("systemctl", ["restart", "company.service"], { ...options, timeout: 270000 });
      return { ok: true };
    case "access":
      execFileSync("systemctl", ["is-active", "--quiet", "company.service"], options);
      return { ok: true };
    default: {
      const changed = input.op === "restore_settings" ? restoreUnits() : [];
      const token = input.op === "connect" ? json(here.profile).bot : undefined;
      const result = service(input, token);
      if (changed.length) result.changed.push(...changed);
      return result;
    }
  }
}

if (import.meta.main) {
  try {
    const chunks = [];
    let size = 0;
    for await (const part of process.stdin) {
      size += part.length;
      if (size > 10240) throw Error();
      chunks.push(part);
    }
    const data = JSON.parse(Buffer.concat(chunks).toString());
    let answer;
    if (process.argv[2] === "service" && process.getuid() !== 0) {
      if (data.parent !== process.ppid) throw Error();
      const { BBSdk } = await import("bb-app");
      const agents = json(root + "service/cloud/worker/provider.json");
      // Root reads this answer. Only root's own one leaves the server.
      answer = await manage(data.input, new BBSdk({ baseUrl: url }), agents, data.token);
    } else if (process.getuid() === 0) {
      const { request, ...rest } = data;
      const input = forced(rest);
      if (numbered.includes(input.op) !== Number.isSafeInteger(request)) throw Error();
      if (size > 1024 && !["connector_add", "ai_key"].includes(input.op)) throw Error();
      const read = ["status", "diagnostics", "snapshots"].includes(input.op);
      answer = receipt(input, read ? await operate(input) : await alone(input, request));
    } else throw Error();
    process.stdout.write(JSON.stringify(answer));
  } catch {
    process.exitCode = 64;
  }
}
