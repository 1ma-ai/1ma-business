import { execFile, execFileSync, spawn, spawnSync } from "node:child_process";
import { randomBytes, randomInt, createHash, timingSafeEqual } from "node:crypto";
import { once } from "node:events";
import {
  chmodSync,
  chownSync,
  closeSync,
  existsSync,
  fsyncSync,
  lstatSync,
  mkdirSync,
  openSync,
  readdirSync,
  readFileSync,
  renameSync,
  rmSync,
  writeFileSync,
  fchownSync,
  fchmodSync,
  rmdirSync,
  statSync,
} from "node:fs";
import { request } from "node:http";
import { join } from "node:path";
import { setTimeout as sleep } from "node:timers/promises";
import { promisify } from "node:util";

const state = "/var/lib/1ma-people";
const backup = "/var/lib/1ma-backup";
const homes = "/var/lib/1ma-homes";
const registry = state + "/registry.json";
const links = state + "/links.json";
// Who is here, for the service of the company files. Remove also takes the lock beside it.
const names = "/var/lib/1ma-names";
const day = 86400000;
const updating = "Updating, try again in a few minutes";
// Seconds. The unit ends a helper after `unit`. So whatever an operation waits for
// once it has its turn ends within these, and it waits for its turn with the rest.
export const unit = 300;
export const margin = 10;
export const limits = {
  begin: 10, // the registry and the door; for a sign-in, all of it
  publish: 20, // the lock of the addresses, Caddy's check and its reload
  prepare: 30, // the account, the keys, the end of a renewed server and of its tokens
  start: 90, // until the server answers
  signIns: 30, // their end
  finish: 10, // the registry and the door
  invite: 5, // the registry
};
export const turn = Object.values(limits).reduce((rest, limit) => rest - limit, unit - margin);
// Each step that ends a person's access has its own limit, so that one that hangs
// leaves the others their time. Four of them start programs.
export const step = 15;
export const removal = 4 * step + limits.finish;
export const patience = removal + margin; // for a removal by another process
let deadline;
const left = () => deadline && Math.max(1, deadline - Date.now());
export async function within(limit, action) {
  deadline = Date.now() + limit * 1000;
  try {
    return await action();
  } finally {
    deadline = undefined;
  }
}
const token = () => randomBytes(32).toString("hex");
const hash = (value) => createHash("sha256").update(value).digest("hex");
const account = (slug) => "1ma-p-" + slug;
const home = (slug) => homes + "/" + slug;
const key = (slug) => "/run/1ma-keys/" + slug;
const payers = "/run/1ma-model-people";
const web = "/etc/1ma-web";
const gateway = "/run/1ma-proxy/admin.sock";
const uid = (person) => 20000 + person.n;
const server = (slug) => "1ma-person@" + slug + ".service";
const door = (slug) => "1ma-person-door@" + slug;
const model = (slug) => "1ma-person-model@" + slug;
const net = (slug) => "1ma-person-net@" + slug + ".service";
class Refused extends Error {}
class Held extends Refused {}
function requireThat(ok, message = "Denied") {
  if (!ok) throw new Refused(message);
}
function command(program, ...args) {
  return execFileSync(program, args, {
    stdio: ["ignore", "pipe", "pipe"],
    encoding: "utf8",
    timeout: left(),
    killSignal: "SIGKILL",
  }).trim();
}
const system = (...args) => command("systemctl", ...args);
// For a program whose exit status is its answer. One that ran into the limit gave none.
function status(program, ...args) {
  const result = spawnSync(program, args, { timeout: left(), killSignal: "SIGKILL" });
  if (result.error?.code === "ETIMEDOUT") throw result.error;
  return result.status;
}

function save(path, data, group) {
  const fd = openSync(path + ".tmp", "w", 0o600);
  try {
    writeFileSync(fd, data);
    if (group !== undefined) {
      fchownSync(fd, 0, group);
      fchmodSync(fd, 0o440);
    }
    fsyncSync(fd);
  } finally {
    closeSync(fd);
  }
  renameSync(path + ".tmp", path);
  const dir = openSync(path.slice(0, path.lastIndexOf("/")), "r");
  try {
    fsyncSync(dir);
  } finally {
    closeSync(dir);
  }
}
function read(file) {
  return JSON.parse(readFileSync(file, "utf8"));
}
async function locked(path, options, action, sender) {
  const fd = openSync(path, "r");
  try {
    // flock on a duplicate of this descriptor lives until our close.
    const flock = spawn("flock", [...options, "3"], {
      stdio: ["ignore", "ignore", "ignore", fd],
      timeout: left(),
      killSignal: "SIGKILL",
      signal: sender,
    });
    const [status] = await once(flock, "close");
    sender?.throwIfAborted();
    if (status === 1) throw new Held(updating);
    requireThat(status === 0, updating);
    return await action();
  } finally {
    closeSync(fd);
  }
}
// `since` is another one each time a person becomes active.
export function named(people, before) {
  const entries = everybody(people)
    .filter(([, { name }]) => name)
    .map(([, { n, name, state }]) => {
      const known = before[n]?.state === "active" ? before[n].since : token();
      return [n, { name, state, since: state === "active" ? known : undefined }];
    });
  return JSON.stringify(Object.fromEntries(entries));
}
const publicly = (file, data) => save(join(names, file), data, statSync(names).gid);
function change(action) {
  return locked(state, [], () => {
    const db = read(registry);
    const auth = read(links);
    const before = JSON.stringify(db);
    const old = JSON.stringify(auth);
    const others = unused(db.people);
    const result = action(db, auth);
    // The helper never saves an entry that it would not act on afterwards.
    requireThat(unused(db.people) <= others);
    // Invalidation goes first. A crash between renames can lose a credential,
    // never bring one back. New credentials are issued only after activation.
    // The names say what the registry will: the next change repairs them after a crash.
    const known = readFileSync(names + "/names.json", "utf8");
    const now = named(db.people, JSON.parse(known));
    if (now !== known) publicly("names.json", now);
    if (JSON.stringify(auth) !== old) save(links, JSON.stringify(auth));
    if (JSON.stringify(db) !== before) save(registry, JSON.stringify(db));
    return result;
  });
}
// An identifier becomes a unit, a path, an account and an address, and a number
// becomes a uid. So the helper acts only on an entry of exactly the form it writes
// in that state. Anything else stays in the file, unused.
export function sound(slug, person) {
  const { n, name, state, createdAt, signedInAt, removedAt, eraseAt, stopped } = person ?? {};
  const named = typeof name === "string" && name && name === name.trim() && name.length <= 100;
  const dated = Number.isFinite(removedAt) && Number.isFinite(eraseAt);
  const undated = removedAt === undefined && eraseAt === undefined;
  const signedIn = signedInAt === undefined || Number.isFinite(signedInAt);
  const running = stopped === undefined;
  const forms = {
    adding: named && undated && running && signedInAt === undefined,
    active: named && undated && running,
    // Who comes back keeps the dates of the removal until their 1ma runs.
    resetting: named && (undated || dated) && running,
    removed: named && dated && (running || stopped === true),
    erasing: name === undefined && dated && (running || stopped === true),
  };
  forms.erased = forms.erasing;
  return Boolean(
    /^[a-z][a-z0-9]{7}$/.test(slug) &&
    Number.isSafeInteger(n) &&
    n > 0 &&
    n < 16384 &&
    Number.isFinite(createdAt) &&
    signedIn &&
    typeof state === "string" &&
    Object.hasOwn(forms, state) &&
    forms[state],
  );
}
// Every entry of that form whose number no other entry holds.
export function everybody(people) {
  const held = new Map();
  for (const person of Object.values(people)) held.set(person?.n, held.has(person?.n));
  return Object.entries(people).filter(
    ([slug, person]) => sound(slug, person) && !held.get(person.n),
  );
}
const unused = (people) => Object.keys(people).length - everybody(people).length;
function lookup(db, slug, message) {
  const found = everybody(db.people).find(([known]) => known === slug);
  requireThat(found, message);
  return found[1];
}
export function allowed(person, gate) {
  return (
    person.state === "active" || (gate === "run" && ["adding", "resetting"].includes(person.state))
  );
}
// A person can come back and be removed again while an earlier removal still runs.
export function completes(removal, person) {
  return person.state === "removed" && person.removedAt === removal.removedAt;
}
export function valid(record, value, now = Date.now()) {
  return Boolean(
    record &&
    typeof value === "string" &&
    record.until > now &&
    timingSafeEqual(Buffer.from(record.hash, "hex"), Buffer.from(hash(value), "hex")),
  );
}
function team(db, auth, value) {
  requireThat(
    db.admin &&
      auth.team?.slug === db.admin &&
      allowed(lookup(db, db.admin), "door") &&
      valid(auth.team, value),
  );
}
function invited(db, auth, value) {
  const slug = Object.keys(auth.invites).find((s) => valid(auth.invites[s], value));
  requireThat(slug && allowed(lookup(db, slug), "door"));
  return slug;
}
function revoke(auth, slug) {
  delete auth.invites[slug];
  if (auth.team?.slug === slug) delete auth.team;
}
const room = (db) => everybody(db.people).filter(([, p]) => allowed(p, "run")).length < 15;
const place = (db) => requireThat(room(db) && db.next < 16384, "Full");
export function allocate(db, name) {
  requireThat(typeof name === "string" && name.trim() && name.length <= 100);
  place(db);
  let slug;
  do {
    slug = Array.from(
      { length: 8 },
      (_, i) => "abcdefghijklmnopqrstuvwxyz0123456789"[randomInt(i ? 36 : 26)],
    ).join("");
  } while (Object.hasOwn(db.people, slug));
  db.people[slug] = { n: db.next++, name: name.trim(), state: "adding", createdAt: Date.now() };
  return slug;
}

// One block for each person: Caddy gets a certificate for exactly these names. A
// wildcard would need one that only a DNS challenge gives. What a request brings
// besides the sign-in cookie is no credential for bb: see the table in README.md.
export function caddyfile(host, people) {
  const addresses = everybody(people)
    .filter(([, person]) => allowed(person, "run") || person.state === "removed")
    .map(([slug, person]) =>
      person.state === "removed"
        ? `https://${slug}.${host} {
 @page not path /_pages/*
 rewrite @page /ended
 reverse_proxy unix//run/1ma-entry.sock
}
`
        : `https://${slug}.${host} {
 @private path /internal* /install.sh
 respond @private 404
 uri query -token
 uri query -wsTicket
 reverse_proxy unix//run/1ma-door/${slug}.sock {
  header_up -Authorization
  header_up -X-Bb-*
 }
}
`,
    );
  return `{
 admin unix//run/1ma-web/admin.sock
 persist_config off
 auto_https disable_redirects
 cert_issuer acme {
  disable_http_challenge
 }
 servers {
  protocols h1 h2
  timeouts {
   read_header 5s
  }
  keepalive_count 3
  max_header_size 16KB
 }
 log default {
  output discard
 }
}
https://${host} {
 @other not path /join /team /_pages/*
 respond @other 404
 reverse_proxy unix//run/1ma-entry.sock
}
${addresses.join("")}`;
}
// Caddy keeps its old configuration when it refuses or misses a reload, so this
// always reloads: the file may be newer than what Caddy runs.
async function publish() {
  if (!existsSync(web)) return; // The company server installs the entrance later.
  const write = () => {
    const host = readFileSync("/etc/1ma-people/host", "utf8").trim();
    const next = web + "/next";
    save(next, caddyfile(host, read(registry).people), Number(command("id", "-g", "1ma-web")));
    command(
      "env",
      "HOME=/var/lib/1ma-web",
      "setpriv",
      "--no-new-privs",
      "--clear-groups",
      "--reuid",
      "1ma-web",
      "--regid",
      "1ma-web",
      join(import.meta.dirname, "../web/caddy"),
      "validate",
      "--config",
      next,
      "--adapter",
      "caddyfile",
    );
    renameSync(next, web + "/Caddyfile");
    system("reload-or-restart", "1ma-web.service");
  };
  await within(limits.publish, () => locked(web, [], write));
}

export function ensureAccount(slug, person) {
  const user = account(slug);
  const id = String(uid(person));
  if (status("getent", "group", user) !== 0) command("groupadd", "-g", id, user);
  requireThat(command("getent", "group", user).split(":")[2] === id);
  if (status("id", user) !== 0)
    command(
      "useradd",
      "-M",
      "-N",
      "-l",
      "-u",
      id,
      "-g",
      id,
      "-d",
      home(slug),
      "-s",
      "/usr/sbin/nologin",
      user,
    );
  requireThat(command("id", "-u", user) === id && command("id", "-g", user) === id);
  command("mountpoint", "-q", homes);
  const [limit, inodes] = readFileSync(state + "/quota", "utf8")
    .trim()
    .split(" ");
  command("setquota", "-u", id, limit, limit, inodes, inodes, homes);
  command("install", "-d", "-m", "700", "-o", id, "-g", id, home(slug));
}
function asPerson(slug) {
  return [
    "env",
    "-i",
    "PATH=/usr/bin:/bin",
    "HOME=" + home(slug),
    "setpriv",
    "--no-new-privs",
    "--clear-groups",
    "--reuid",
    account(slug),
    "--regid",
    account(slug),
  ];
}
const unitState = (slug) =>
  Object.fromEntries(
    system("show", "-p", "ActiveState", "-p", "NRestarts", "-p", "MainPID", server(slug))
      .split("\n")
      .map((line) => line.split("=")),
  );
// The person's agent has the same uid as this process: it can stop it and see
// the server the way it does through /proc. So the process gets no more than the
// unit's own view of the server, and five seconds.
function personal(slug) {
  const unit = unitState(slug);
  // While it is activating, the main process may not be in its sandbox yet.
  requireThat(unit.ActiveState !== "activating");
  return [
    "nsenter",
    "-t",
    unit.MainPID,
    "-m",
    "-n",
    ...asPerson(slug),
    "/opt/1ma/bin/node",
    "/opt/1ma/cloud/people/access.mjs",
  ];
}
function api(slug, action) {
  const [program, ...args] = personal(slug);
  return execFileSync(program, [...args, action], {
    stdio: ["ignore", "pipe", "ignore"],
    encoding: "utf8",
    timeout: Math.min(5000, left() ?? 5000),
    killSignal: "SIGKILL",
  });
}
async function answers(slug, action) {
  for (; left() > 1; await sleep(250)) {
    try {
      return api(slug, action);
    } catch {
      /* starting, or more to revoke than fits in one call */
    }
  }
  throw new Refused("Try again in a minute");
}
// Whatever lets someone in without being on bb's list of sign-ins: unused codes
// live in the server's memory, its local token and one token per plugin in files.
function renewAccess(slug) {
  system("stop", server(slug));
  dropTokens(home(slug) + "/data", asPerson(slug));
}
// Only the person's own process looks into their home.
export function dropTokens(data, as) {
  const [program, ...args] = [
    ...as,
    process.execPath,
    join(import.meta.dirname, "tokens.mjs"),
    data,
  ];
  execFileSync(program, args, {
    cwd: "/",
    stdio: "ignore",
    timeout: left(),
    killSignal: "SIGKILL",
  });
}
function closeDoor(slug) {
  system("stop", door(slug) + ".socket", door(slug) + ".service");
}
async function shut(slug, person) {
  const id = String(uid(person));
  const failures = [];
  for (const action of [
    () => closeDoor(slug),
    () => forgetKeys(slug),
    () => rmSync(key(slug), { force: true }),
    () =>
      system("stop", server(slug), model(slug) + ".socket", model(slug) + ".service", net(slug)),
    async () => {
      // A killed process stays listed until the kernel has taken it apart.
      for (const end = Date.now() + 10000; ; await sleep(100)) {
        status("pkill", "-KILL", "-u", id);
        if (status("pgrep", "-u", id) === 1) return;
        requireThat(Date.now() < end);
      }
    },
  ]) {
    try {
      await within(step, action);
    } catch (error) {
      failures.push(error);
    }
  }
  if (failures.length) throw failures[0];
}
function present(action) {
  try {
    return action();
  } catch (error) {
    if (error.code !== "ENOENT") throw error;
  }
}
// Looks for the person and not for their key: after an interruption the mapping
// can be all that is left.
function forgetKeys(slug, except) {
  for (const name of present(() => readdirSync(payers)) ?? []) {
    const file = join(payers, name);
    if (name !== except && present(() => readFileSync(file, "utf8")) === slug)
      rmSync(file, { force: true });
  }
}
// The gateway takes a key when a file named after its hash says whose it is.
function issueKey(slug, person) {
  const gateway = Number(command("id", "-g", "1ma-proxy"));
  mkdirSync("/run/1ma-keys", { recursive: true, mode: 0o700 });
  mkdirSync(payers, { recursive: true });
  chownSync(payers, 0, gateway);
  chmodSync(payers, 0o750);
  const value = present(() => readFileSync(key(slug), "utf8")) ?? token();
  const name = hash(value);
  forgetKeys(slug, name);
  if (!existsSync(key(slug))) save(key(slug), value, uid(person));
  if (!existsSync(join(payers, name))) save(join(payers, name), slug, gateway);
}
const held = backup + "/held.json";
const undecided = () => existsSync(backup + "/update.json");
const originals = () => (existsSync(held) ? read(held) : {});
function remember(slug, entry) {
  const all = originals();
  if (entry) all[slug] = entry;
  else delete all[slug];
  save(held, JSON.stringify(all));
  if (!Object.keys(all).length) rmSync(held);
}
const company = [
  "setpriv",
  "--reuid=cloud-service",
  "--regid=cloud-service",
  "--clear-groups",
  "env",
  "-i",
  "PATH=/usr/bin:/bin",
  "HOME=/var/lib/1ma",
  "BB_DATA_DIR=/var/lib/1ma/data",
  "/opt/company/service/bin/node",
  "/opt/company/release-check.mjs",
];
async function switches(slug, action, entry = {}) {
  const [program, ...args] = slug === "company" ? company : personal(slug);
  const { stdout } = await promisify(execFile)(
    program,
    [...args, "switches", action, JSON.stringify(entry)],
    { timeout: Math.min(5000, left() ?? 5000), killSignal: "SIGKILL" },
  );
  return JSON.parse(stdout);
}
async function original(slug) {
  const saved = originals()[slug];
  if (saved) return saved;
  const { bots, paused, jobs, enabled } = await switches(slug, "original");
  requireThat([bots, paused, jobs, enabled].every((v) => typeof v === "boolean"));
  const entry = { bots, paused, jobs, enabled };
  remember(slug, entry);
  return entry;
}
async function restore(slug) {
  const entry = originals()[slug];
  if (!entry) return;
  if (slug === "company" && ["unproven", "rebuilt"].some((f) => existsSync(backup + "/" + f)))
    entry.paused = true;
  requireThat((await switches(slug, "putback", entry)) === true);
  remember(slug);
}
export async function intake(paused, action) {
  if (!originals().company) return action();
  return locked(links + ".lock", ["-w", String(turn)], async () => {
    const answer = await action();
    const entry = originals().company;
    if (answer.ok && entry) {
      remember("company", { ...entry, paused });
      await restore("company");
    }
    return answer;
  });
}
const live = () => everybody(read(registry).people).filter(([, p]) => allowed(p, "run"));
async function putback(restart = []) {
  const failed = [];
  for (const [slug, person] of [["company"], ...live()]) {
    try {
      if (restart.includes(slug)) await start(slug, person);
      else {
        await restore(slug);
        if (person?.state === "active") system("start", door(slug) + ".socket");
      }
    } catch {
      failed.push(slug);
    }
  }
  return failed;
}
async function pause() {
  const all = read(registry).people;
  requireThat(!unused(all));
  await original("company");
  const starts = new Map();
  for (const [slug] of live()) {
    closeDoor(slug);
    starts.set(slug, Number(unitState(slug).NRestarts));
  }
  const waiting = new Set(["company", ...starts.keys()]);
  const draining = new Set();
  async function ask(slug) {
    try {
      if (!draining.has(slug)) {
        const entry = await original(slug);
        const limit = await switches(slug, "limit", entry);
        requireThat(limit === null || (Number.isInteger(limit) && limit >= 0 && limit <= 10000));
        if (!("limit" in entry)) remember(slug, { ...entry, limit });
        const idle = await switches(slug, "hold", originals()[slug]);
        draining.add(slug);
        return idle === true;
      }
      return (await switches(slug, "drain")) === true;
    } catch {
      return false;
    }
  }
  for (const seconds of [limits.start, 120]) {
    const end = Date.now() + seconds * 1000;
    while (waiting.size && Date.now() < end) {
      await Promise.all(
        [...waiting].map(async (slug) => {
          if (await ask(slug)) waiting.delete(slug);
        }),
      );
      if (seconds === limits.start && [...waiting].every((slug) => draining.has(slug))) break;
      if (waiting.size) await sleep(1000);
    }
    for (const slug of waiting) if (!draining.has(slug)) waiting.delete(slug);
  }
  const busy = [],
    skipped = [];
  await Promise.all(
    ["company", ...live().map(([slug]) => slug)].map(async (slug) => {
      if (await ask(slug)) return;
      if (slug !== "company" && !originals()[slug]) {
        const { ActiveState, NRestarts } = unitState(slug);
        if (["inactive", "failed"].includes(ActiveState) || NRestarts - starts.get(slug) >= 2) {
          skipped.push(slug);
          return;
        }
        console.error("No answer from " + slug);
      }
      busy.push(slug);
    }),
  );
  if (!busy.length) return { skipped };
  await putback();
  const count = busy.filter((slug) => slug !== "company").length;
  return { result: "turns_busy", busy: count || undefined };
}

async function start(slug, person, trial = false) {
  requireThat(allowed(person, "run"));
  // The root-owned sign-in lock holds from the first second, so an active
  // person's door does not wait for the server, and neither do the locks.
  const closed = person.state !== "active";
  const renewed = person.state === "resetting";
  await within(limits.prepare, async () => {
    if (closed) {
      closeDoor(slug);
      ensureAccount(slug, person);
    }
    await change((db, auth) => {
      requireThat(allowed(lookup(db, slug), "run"));
      if (renewed) revoke(auth, slug);
      issueKey(slug, person);
    });
    // An interrupted private restart can exhaust the crash restart budget.
    if (renewed) {
      system("reset-failed", "1ma-person*@" + slug + ".*");
      renewAccess(slug);
    }
  });
  await within(limits.start, async () => {
    system("start", server(slug));
    if (closed || trial || originals()[slug]) await answers(slug, "health");
  });
  if (trial) {
    const file = "/proc/" + unitState(slug).MainPID + "/root/tmp/1ma-delivered";
    for (let n = 0; n < 240 && !lstatSync(file, { throwIfNoEntry: false }); n++) await sleep(250);
    return;
  }
  if (renewed) await within(limits.signIns, () => answers(slug, "revoke"));
  await within(limits.finish, async () => {
    if (closed) {
      api(slug, "empty");
      await change((db) => {
        const current = lookup(db, slug);
        requireThat(current.state === person.state);
        current.state = "active";
        delete current.removedAt;
        delete current.eraseAt;
      });
    }
    await restore(slug);
    system("start", door(slug) + ".socket");
  });
}
// What the list says of a person, and what a new link acts on. Who is invited has
// not been let in since their last link was made.
// Until the access of a removed person has ended, they are what they were.
export function standing(auth, slug, person) {
  if (person.stopped) return "removed";
  const joined =
    ["active", "removed"].includes(person.state) && person.signedInAt && !(slug in auth.invites);
  return joined ? "joined" : "invited";
}
// Ends the administrator's place, and settles in the same change whose it can become:
// `to`, or a new person. Who had it stays an ordinary employee.
export function clear(db, auth, to) {
  if (to === undefined) place(db);
  else requireThat(allowed(lookup(db, to, "Unknown person"), "run"), "Unknown person");
  // A handover that is repeated half-way keeps the one who had the place at first.
  const from = db.admin ? { slug: db.admin, account: db.account } : db.handover?.from;
  if (db.admin) revoke(auth, db.admin);
  db.admin = null;
  delete db.account;
  db.handover = { from, to };
}
// The 1ma of whoever had the place goes with their own account and with no other.
function heir({ from, to } = {}, user) {
  const same = from?.account === user;
  requireThat(!from || !to || same === (to === from.slug), "Another person");
  return same ? from.slug : to;
}
// The place belongs to a Telegram account. Nobody but root is told which one.
export function appoint(db, name, user) {
  requireThat(Number.isSafeInteger(user));
  requireThat(!db.admin || db.account === user, "Another person");
  const slug = db.admin ?? heir(db.handover, user) ?? allocate(db, name);
  requireThat(allowed(lookup(db, slug, "Unknown person"), "run"), "Unknown person");
  Object.assign(db, { admin: slug, account: user });
  delete db.handover;
  return slug;
}
function choose(db, auth, req) {
  if (req.verb === "admin") return appoint(db, req.name, req.user);
  team(db, auth, req.session);
  if (req.verb === "add") return allocate(db, req.name);
  requireThat(typeof req.slug === "string");
  const person = lookup(db, req.slug);
  requireThat(req.standing === standing(auth, req.slug, person), "Changed");
  requireThat(
    allowed(person, "run") ||
      (person.state === "removed" && Date.now() < person.eraseAt && person.stopped),
  );
  if (person.state === "removed") requireThat(room(db), "Full");
  return req.slug;
}
function begin(req) {
  return change((db, auth) => {
    if (req.verb === "admin" && req.clear === true) return void clear(db, auth, req.slug);
    const slug = choose(db, auth, req);
    const person = lookup(db, slug);
    // Nobody has been in a 1ma that is still being added: its start is repeated.
    if (person.state !== "adding") person.state = "resetting";
    delete person.stopped;
    return slug;
  });
}
async function link(req) {
  // The old access ends before anything that can wait or fail. Then the address,
  // because its certificate takes seconds. If that fails, the person's 1ma still
  // starts, but nobody gets a link that leads nowhere.
  const slug = await within(limits.begin, async () => {
    const target = await begin(req);
    if (target) closeDoor(target);
    return target;
  });
  if (!slug) return {};
  const [address] = await Promise.allSettled([publish()]);
  await start(slug, lookup(read(registry), slug));
  if (address.status === "rejected") throw address.reason;
  const invited = (db, auth) => {
    requireThat(allowed(lookup(db, slug), "door"));
    const invite = token();
    auth.invites[slug] = { hash: hash(invite), until: Date.now() + 7 * day };
    return { slug, invite };
  };
  return within(limits.invite, () => change(invited));
}
function mint(slug) {
  try {
    return api(slug, "mint");
  } catch {
    throw new Refused("Try again in a minute");
  }
}
async function redeem(req) {
  const slug = await change((db, auth) => invited(db, auth, req.invite));
  const code = mint(slug);
  return change((db, auth) => {
    const person = lookup(db, slug);
    requireThat(allowed(person, "door") && valid(auth.invites[slug], req.invite));
    delete auth.invites[slug];
    person.signedInAt = Date.now();
    const reply = { slug, code };
    if (db.admin === slug) {
      reply.session = token();
      auth.team = { slug, hash: hash(reply.session), until: Date.now() + 30 * day };
    }
    return reply;
  });
}
// The administrator's own 1ma and no other.
async function open(req) {
  const slug = await change((db, auth) => {
    team(db, auth, req.session);
    return db.admin;
  });
  return { slug, code: mint(slug) };
}
function ask(method, path, body, limit) {
  return new Promise((resolve, reject) => {
    const req = request(
      { socketPath: gateway, method, path, agent: false, signal: AbortSignal.timeout(limit) },
      async (res) => {
        try {
          let text = "";
          for await (const chunk of res.setEncoding("utf8")) text += chunk;
          resolve({ status: res.statusCode, text });
        } catch (error) {
          reject(error);
        }
      },
    );
    req.on("error", reject);
    req.end(body);
  });
}
// The vendor may take minutes to check a key, so nothing is locked meanwhile. The
// gateway saves it afterwards, under the lock, if the session is still good then.
async function setKey(req) {
  const body = JSON.stringify({ key: req.key });
  const { status } = await ask("POST", "/check", body, 280000);
  requireThat(status !== 422, "Key refused");
  requireThat(status !== 429, "Limit reached");
  requireThat(status === 204, "Unavailable");
  await locked(state, [], async () => {
    team(read(registry), read(links), req.session);
    requireThat((await ask("POST", "/key", body, 5000)).status === 204, "Unavailable");
  });
  return {};
}
async function list(req) {
  const reply = await change((db, auth) => {
    team(db, auth, req.session);
    const people = everybody(db.people).map(([slug, p]) => ({
      slug,
      ...p,
      standing: standing(auth, slug, p),
    }));
    return { admin: db.admin, people };
  });
  // Without the gateway the administrator can still remove somebody.
  const state = await ask("GET", "/state", undefined, 5000).catch(() => {});
  return { ...reply, key: state?.status === 200 ? JSON.parse(state.text) : null };
}
async function remove(req) {
  const slug = req.slug;
  const person = await change((db, auth) => {
    team(db, auth, req.session);
    const p = lookup(db, slug);
    requireThat(db.admin !== slug && !["erasing", "erased"].includes(p.state));
    if (p.state !== "removed") {
      p.state = "removed";
      p.removedAt = Date.now();
      p.eraseAt = p.removedAt + 30 * day;
    }
    return p;
  });
  if (!person.stopped) await finishRemoval(slug);
  // Behind the address nothing answers any more. The sweep repeats a failure.
  await publish().catch(() => {});
  return {};
}
// One process at a time ends a person's access. Only it writes `stopped`, as its last
// act, and nobody comes back without that. So who was removed is looked up under the
// lock, and nothing is left to stop them once they are back.
async function finishRemoval(slug, wait = ["-w", String(patience)]) {
  const lock = "/run/1ma-removals/" + slug;
  mkdirSync(lock, { recursive: true, mode: 0o700 });
  await locked(lock, wait, async () => {
    const person = lookup(read(registry), slug);
    if (person.state !== "removed" || person.stopped) return;
    await shut(slug, person);
    // What the service of the company files had begun for them is done.
    await within(step, () => locked(names + "/lock", [], () => {}));
    const finish = (db, auth) => {
      const p = lookup(db, slug);
      if (completes(person, p)) {
        revoke(auth, slug);
        p.stopped = true;
      }
    };
    await within(limits.finish, () => change(finish));
  });
}
// Runs every minute, so it touches nobody else, and waits neither for the turn nor
// for a removal that another process is completing.
async function removals() {
  let failed = false;
  for (const [slug, person] of everybody(read(registry).people)) {
    if (person.state !== "removed" || person.stopped) continue;
    try {
      await finishRemoval(slug, ["-n"]);
    } catch (error) {
      failed ||= !(error instanceof Held);
    }
  }
  requireThat(!failed);
}
function empty(slug) {
  const path = home(slug);
  command(...asPerson(slug), "find", path, "-type", "d", "-exec", "chmod", "700", "{}", ";");
  command(...asPerson(slug), "find", path, "-mindepth", "1", "-delete");
}
async function erase(slug, person) {
  if (person.state !== "erasing")
    await change((db) => {
      const p = lookup(db, slug);
      p.state = "erasing";
      delete p.name;
    });
  await shut(slug, person);
  command("mountpoint", "-q", homes);
  const path = home(slug);
  if (existsSync(path)) {
    empty(slug);
    rmdirSync(path);
  }
  if (originals()[slug]) remember(slug);
  const user = account(slug);
  if (status("id", user) === 0) command("userdel", user);
  if (status("getent", "group", user) === 0) command("groupdel", user);
}
async function sweep() {
  const all = read(registry).people;
  const people = everybody(all);
  let failed = unused(all) > 0;
  try {
    await restore("company");
  } catch {
    failed = true;
  }
  // Nobody waits for a person whose private start is slow.
  people.sort(([, a], [, b]) => (b.state === "active") - (a.state === "active"));
  for (const [slug, person] of people) {
    try {
      if (allowed(person, "run")) await start(slug, person);
      else {
        // Nobody is erased, and so leaves the list, before their access has ended.
        if (person.state === "removed" && !person.stopped) await finishRemoval(slug);
        if (
          person.state === "erasing" ||
          (person.state === "removed" && Date.now() >= person.eraseAt)
        )
          await erase(slug, person);
      }
    } catch {
      failed = true;
    }
  }
  await publish();
  requireThat(!failed);
}
async function dispatch(req, root, sender) {
  // Anybody can send a link or a session through the entrance. One that is no
  // good ends here, before a lock that somebody else's request needs.
  if (!root || !["admin", "sweep"].includes(req.verb)) {
    const check = req.verb === "redeem" ? invited : team;
    check(read(registry), read(links), req.verb === "redeem" ? req.invite : req.session);
  }
  if (req.verb === "remove") return remove(req);
  if (req.verb === "key") return setKey(req);
  const operate = () =>
    locked(backup, ["-s", "-n"], () => {
      requireThat(!undecided(), updating);
      const recover = root && req.verb === "sweep" && originals().company;
      if (recover && !existsSync(backup + "/previous") && !existsSync(backup + "/rebuilt"))
        rmSync(backup + "/blocked", { force: true });
      requireThat(!existsSync(backup + "/blocked"), updating);
      if (recover) command("/opt/company/service/cloud/provision/units", "start");
      if (req.verb === "list") return list(req);
      if (req.verb === "redeem") return within(limits.begin, () => redeem(req));
      if (req.verb === "open") return within(limits.begin, () => open(req));
      if (root && req.verb === "sweep") return sweep();
      requireThat(["add", "link"].includes(req.verb) || (root && req.verb === "admin"));
      return link(req);
    });
  if (req.verb === "list") return operate();
  // One operation at a time. Who waits for a turn holds nothing that an update needs,
  // and stops waiting when the sender has gone. What has begun is finished.
  return locked(links + ".lock", ["-w", String(turn)], operate, sender);
}
async function main(mode, ...slugs) {
  requireThat(process.getuid() === 0);
  process.umask(0o077);
  if (mode === "init") {
    for (const [path, data] of [
      [registry, { next: 1, people: {}, admin: null }],
      [links, { invites: {} }],
    ])
      writeFileSync(path, JSON.stringify(data), { flag: "wx" });
    writeFileSync(links + ".lock", "", { flag: "wx" });
    publicly("names.json", "{}");
    publicly("lock", "");
  } else if (mode === "backup") {
    const bytes = readFileSync(registry);
    requireThat(unused(JSON.parse(bytes).people) === 0);
    process.stdout.write(bytes);
  } else if (mode === "erased") {
    const complete = await change((db) => {
      command("mountpoint", "-q", homes);
      let done = true;
      for (const slug of slugs) {
        const person = lookup(db, slug);
        if (
          person.state === "erasing" &&
          !lstatSync(home(slug), { throwIfNoEntry: false }) &&
          status("getent", "passwd", account(slug)) === 2 &&
          status("getent", "group", account(slug)) === 2
        )
          person.state = "erased";
        else done = false;
      }
      return done;
    });
    requireThat(complete);
  } else if (mode === "pause") console.log(JSON.stringify(await pause()));
  else if (mode === "putback") console.log(JSON.stringify(await putback(slugs)));
  else if (mode === "start" || mode === "health" || mode === "restore") {
    for (const slug of slugs) {
      const current = () => lookup(read(registry), slug);
      const person = current();
      if (mode === "restore") {
        command("mountpoint", "-q", homes);
        empty(slug);
      } else if (person.state === "active") {
        try {
          if (mode === "start") await start(slug, person, true);
          else api(slug, "health");
        } catch (error) {
          if (current().state === "active") throw error;
        }
      }
    }
  } else if (mode === "sweep") await dispatch({ verb: "sweep" }, true);
  else if (mode === "removals") await removals();
  else if (mode === "web") await publish();
  else if (["number", "run", "door"].includes(mode)) {
    const [slug] = slugs;
    const person = lookup(read(registry), slug);
    if (mode !== "number") requireThat(allowed(person, mode === "door" ? "door" : "run"));
    if (mode === "door") requireThat(!undecided() && !originals()[slug]);
    if (mode === "run" && undecided())
      await locked(backup, ["-s", "-n"], () => requireThat(!undecided())).catch((error) => {
        if (!(error instanceof Held)) throw error;
      });
    if (mode === "number") console.log(person.n);
  } else {
    // On the socket the end of the input means that the sender has gone. On a pipe
    // it follows every request.
    const sender = new AbortController();
    if (mode) for (const end of ["end", "error"]) process.stdin.on(end, () => sender.abort());
    try {
      const req = await line(process.stdin);
      process.stdin.resume();
      requireThat(req.verb !== "sweep");
      console.log(JSON.stringify(await dispatch(req, !mode, sender.signal)));
    } catch (error) {
      console.log(
        JSON.stringify({ error: error instanceof Refused ? error.message : "Unavailable" }),
      );
    } finally {
      process.stdin.destroy();
    }
  }
}
async function line(input) {
  let data = "";
  for await (const chunk of input.setEncoding("utf8").iterator({ destroyOnReturn: false })) {
    data += chunk;
    requireThat(data.length <= 4096);
    if (data.includes("\n")) return JSON.parse(data);
  }
  throw new Refused("Denied");
}
if (import.meta.main)
  await main(...process.argv.slice(2)).catch(() => {
    process.exitCode = 1;
  });
