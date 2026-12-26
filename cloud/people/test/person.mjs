// Runs as root on a disposable GitHub machine, prepared by person.sh, or by the
// provisioning drill for "company". The model is a stand-in, the rest is real.
import assert from "node:assert/strict";
import { execFile, execFileSync, spawn } from "node:child_process";
import { createHash, randomBytes } from "node:crypto";
import {
  chmodSync,
  existsSync,
  mkdtempSync,
  readdirSync,
  readFileSync,
  renameSync,
  rmSync,
  statSync,
  writeFileSync,
} from "node:fs";
import http from "node:http";
import https from "node:https";
import { connect } from "node:net";
import { DatabaseSync } from "node:sqlite";
import { setTimeout as sleep } from "node:timers/promises";
import { isDeepStrictEqual, promisify } from "node:util";
import { inventory, json } from "../../bundle/manifest.mjs";

assert.equal(process.env.GITHUB_ACTIONS, "true");
const company = process.argv[2] === "company";
const root = "/opt/company/service";
const keys = "/run/1ma-keys/";
const payers = "/run/1ma-model-people/";
const host = readFileSync("/etc/1ma-people/host", "utf8").trim();
const addressOf = (slug) => `https://${slug}.${host}`;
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

// A new link is about a person as the list shows them.
async function people(request, refused = false) {
  if (request.verb === "link" && !request.standing) {
    const { people: all } = await people({ verb: "list", session: request.session });
    request.standing = all.find(({ slug }) => slug === request.slug)?.standing;
  }
  const running = run(root + "/bin/node", [root + "/cloud/people/people.mjs"]);
  running.child.stdin.end(JSON.stringify(request) + "\n");
  const reply = JSON.parse((await running).stdout);
  // The sweep of every few minutes holds the lock.
  if (reply.error?.startsWith("Updating")) return sleep(1000).then(() => people(request, refused));
  assert.equal(Boolean(reply.error), refused, request.verb + ": " + reply.error);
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
  req.on("end", async () => {
    const body = JSON.parse(text);
    const key = req.headers.authorization.replace("Bearer ", "");
    const payer = payers + createHash("sha256").update(key).digest("hex");
    const who = existsSync(payer) ? readFileSync(payer, "utf8") : undefined;
    if (!who && !company) return res.writeHead(401).end();
    asked.push(who);
    requests.push(text);
    const last = body.messages.at(-1);
    const said = [last.content]
      .flat()
      .map((p) => p?.text ?? p)
      .join("\n");
    const command = /run: (.+)/.exec(said)?.[1];
    const [, tool, input] = command
      ? [command, "shell", JSON.stringify({ command, description: "Run the command" })]
      : (/use: (\w+) (\{.+\})/.exec(said) ?? []);
    const call = last.role === "user" && body.tools?.some((t) => t.function.name === tool);
    const message = {
      role: "assistant",
      content: call ? "" : last.role === "tool" ? "done: " + said.trim() : "hello from the model",
      ...(call && {
        tool_calls: [
          {
            index: 0,
            id: "call_" + asked.length,
            type: "function",
            function: { name: tool, arguments: input },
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
    const send = (part) => res.write("data: " + JSON.stringify({ ...base, ...part }) + "\n\n");
    const say = (delta) => send({ choices: [{ index: 0, delta, finish_reason: null }] });
    // Not for the request that only wants a title for the chat.
    if (body.tools?.length && said.includes("in pieces"))
      for (const { when, text } of pieces) {
        await when.promise;
        say({ role: "assistant", content: text });
      }
    else say(message);
    send({ choices: [{ index: 0, delta: {}, finish_reason }] });
    send({ choices: [], usage });
    res.end("data: [DONE]\n\n");
  });
}
const asked = [];
const requests = []; // As they came, in the order of `asked`.
let pieces = []; // Of the answer that waits for the browser: { when, text }.

// A client of the person's address. With "direct" it stands behind the door, where
// the entrance forwards to.
const authority = readFileSync(company ? "/opt/cert.pem" : "/etc/drill-root.crt");
const headers = (slug, cookie) => ({
  host: slug + "." + host,
  "x-forwarded-proto": "https",
  origin: addressOf(slug),
  ...(cookie && { cookie }),
});
function door(slug, path, { method = "GET", cookie, body, direct, ...extra } = {}) {
  return new Promise((resolve, reject) => {
    const name = extra.tls ?? extra.headers?.host ?? slug + "." + host;
    const req = (direct ? http : https).request({
      ...(direct
        ? { socketPath: "/run/1ma-door/" + slug + ".sock" }
        : { host: "127.0.0.1", port: 443, servername: name, ca: authority }),
      agent: false,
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
    req.end(Buffer.isBuffer(body) ? body : body && JSON.stringify(body));
  });
}
const upgrade = {
  connection: "Upgrade",
  upgrade: "websocket",
  "sec-websocket-version": "13",
  "sec-websocket-key": "ZHJpbGwtZHJpbGwtZHJpbA==",
};
const websocket = (slug, cookie) => door(slug, "/ws", { cookie, headers: upgrade });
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
const newChat = (slug, cookie, text, mode = { permissionMode: "full" }) =>
  api(slug, cookie, "/threads", {
    projectId: "proj_personal",
    origin: "app",
    input: [{ type: "text", text, mentions: [] }],
    ...mode,
    environment: { type: "project-default" },
  });
// With `id` that chat goes on: every open one keeps an agent of its own in memory.
async function chat(slug, cookie, text, { id, mode } = {}) {
  const outputOf = async (id) => (await api(slug, cookie, `/threads/${id}/output`)).output;
  const before = id && (await outputOf(id));
  const input = [{ type: "text", text, mentions: [] }];
  if (id) await api(slug, cookie, `/threads/${id}/send`, { mode: "auto", input });
  const thread = id ? { id } : await newChat(slug, cookie, text, mode);
  let seen;
  const output = await until("answer in a chat of " + slug, 90000, async () => {
    seen = await api(slug, cookie, "/threads/" + thread.id);
    if (seen.status === "error") {
      const events = await api(slug, cookie, `/threads/${thread.id}/events`);
      for (const event of events.filter((e) => /error|failed/.test(JSON.stringify(e))))
        console.log("chat failed:", JSON.stringify(event).slice(0, 1500));
      return "failed";
    }
    const output = await outputOf(thread.id);
    return output !== before && output;
  }).catch((error) => {
    console.log("chat ended as", seen?.status, "after", asked.length, "model calls");
    throw error;
  });
  return { id: thread.id, output };
}

const answers = async (slug, cookie) =>
  (await door(slug, "/api/v1/threads", { cookie })).status === (cookie ? 200 : 401);
const ended = async (slug) => {
  const { status, text } = await door(slug, "/");
  return status === 403 && text.includes("Your access has ended");
};
const sweep = () => {
  // systemd counts starts, and the proofs sweep more often than the timer.
  systemctl("reset-failed", "1ma-people-sweep.service");
  return run("systemctl", ["start", "1ma-people-sweep.service"]);
};
const registry = "/var/lib/1ma-people/registry.json";
// The action finds a registry with this change and leaves it byte for byte as it is.
async function untouched(edit, action) {
  const good = readFileSync(registry, "utf8");
  const db = JSON.parse(good);
  edit(db);
  const changed = JSON.stringify(db);
  writeFileSync(registry, changed);
  try {
    await action();
    assert.ok(readFileSync(registry, "utf8") === changed, "the registry is another one");
  } finally {
    writeFileSync(registry, good);
    await sweep();
  }
}
// The names with a certificate and when each was issued.
function certificates() {
  const folder = "/var/lib/1ma-web/.local/share/caddy/certificates/";
  const [issuer] = readdirSync(folder);
  return Object.fromEntries(
    readdirSync(folder + issuer).map((name) => [
      name,
      statSync(`${folder}${issuer}/${name}/${name}.crt`).mtimeMs,
    ]),
  );
}

async function openBrowser() {
  const { chromium } = await import(process.env.TMPDIR + "/node_modules/playwright/index.mjs");
  const chrome = await chromium.launch({
    executablePath: process.env.TMPDIR + "/browser",
    chromiumSandbox: false,
    // Its pages run without root's rights and cannot use our private folder.
    env: { ...process.env, TMPDIR: "/tmp" },
    args: [`--host-resolver-rules=MAP *.${host} 192.0.2.1,MAP ${host} 192.0.2.1`],
  });
  return chrome.newContext({ ignoreHTTPSErrors: true });
}
async function signInBrowser(context, slug, code) {
  const page = await context.newPage();
  const address = addressOf(slug);
  await page.goto(address + "/pair#code=" + code);
  await page.waitForURL(address + "/", { timeout: 30000 });
  for (const [name, width, height] of [
    ["desktop", 1440, 900],
    ["phone", 390, 844],
  ]) {
    await page.setViewportSize({ width, height });
    await page.reload({ waitUntil: "load" });
    // The provider and the model, both under the approved name.
    await page.getByText("Company / Company", { exact: true }).first().waitFor({ timeout: 30000 });
    await sleep(1000);
    await page.screenshot({ path: `${process.env.RUNNER_TEMP}/screens/${name}.png` });
  }
  const cookies = await context.cookies();
  assert.ok(
    cookies.every((c) => c.secure && c.httpOnly),
    "a cookie that is not secure",
  );
  return { page, cookie: cookies.map((c) => c.name + "=" + c.value).join("; ") };
}

const memory = (slug) =>
  Math.round(systemctl("show", "-p", "MemoryCurrent", "--value", unit(slug)) / 2 ** 20);
const seconds = (since) => ((Date.now() - since) / 1000).toFixed(1);

// The smallest files of the two kinds.
const office = `
import zipfile
base = "http://schemas.openxmlformats.org/"
office = base + "officeDocument/2006/relationships"
sheet = base + "spreadsheetml/2006/main"
def links(kind, target):
    return f'<Relationships xmlns="{base}package/2006/relationships"><Relationship Id="a" Type="{office}/{kind}" Target="{target}"/></Relationships>'
for name, parts in {
    "offer.docx": {
        "_rels/.rels": links("officeDocument", "word/document.xml"),
        "word/document.xml": f'<w:document xmlns:w="{base}wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>Delivery in May</w:t></w:r></w:p></w:body></w:document>',
    },
    "prices.xlsx": {
        "_rels/.rels": links("officeDocument", "xl/workbook.xml"),
        "xl/_rels/workbook.xml.rels": links("worksheet", "worksheets/sheet1.xml"),
        "xl/workbook.xml": f'<workbook xmlns="{sheet}" xmlns:r="{office}"><sheets><sheet name="Prices" sheetId="1" r:id="a"/></sheets></workbook>',
        "xl/worksheets/sheet1.xml": f'<worksheet xmlns="{sheet}"><sheetData><row r="1"><c r="A1" t="inlineStr"><is><t>Tea in May</t></is></c></row></sheetData></worksheet>',
    },
}.items():
    with zipfile.ZipFile(name, "w") as file:
        for part, text in parts.items():
            file.writestr(part, text)
`;

// The company folder has a size of its own on the homes' disk.
async function quarter() {
  const { stdout } = await run("findmnt", ["-no", "OPTIONS", "/srv/company"]);
  for (const option of ["noexec", "nosuid", "nodev"])
    assert.ok(stdout.split(",").includes(option), option);
  assert.equal(Math.round(space("/var/lib/1ma-homes", "%b") / space("/srv/company", "%b")), 4);
}
const space = (path, what) =>
  Number(execFileSync("stat", ["-f", "-c", what, path])) *
  Number(execFileSync("stat", ["-f", "-c", "%S", path]));

async function companyServer() {
  let slug;
  await proof("the employee added on the Team page gets an answer from their agent", async () => {
    // Their link, as the provisioning drill got it there.
    const invite = readFileSync(process.argv[3], "utf8");
    const employee = await people({ verb: "redeem", invite });
    assert.equal(employee.session, undefined);
    slug = employee.slug;
    const { code } = employee;
    await access(slug, "health");
    const cookie = await signIn(slug, code);
    const { output } = await chat(slug, cookie, "Hello");
    assert.equal(output, "hello from the model");
    const usage = new DatabaseSync("/var/lib/1ma-proxy/usage.db", { readOnly: true });
    const paid = usage.prepare("SELECT slug, outcome FROM usage ORDER BY rowid DESC LIMIT 1").get();
    assert.deepEqual({ ...paid }, { slug, outcome: "ok" });
    usage.close();
    console.log("memory of the person's unit, MiB:", memory(slug));
  });
  await proof("the company files are up to a quarter of the homes' disk", async () => {
    assert.equal(systemctl("is-active", "1ma-team.service", "1ma-read.socket"), "active\nactive");
    await quarter();
  });
  const as = (user, group, ...command) =>
    run("setpriv", ["--reuid=" + user, "--regid=" + user, "--groups=" + group, ...command]);
  await proof("the installed reader reads a Word and an Excel file", async () => {
    const { files } = json(root + "/manifest.json");
    const reader = Object.entries(files).filter(([file]) => file.startsWith("reader/"));
    assert.ok(reader.length);
    assert.deepEqual(
      Object.fromEntries(reader.map(([file, about]) => [file.slice(7), about])),
      inventory(root + "/reader"),
    );
    const folder = mkdtempSync("/tmp/office-");
    chmodSync(folder, 0o755);
    execFileSync("python3", ["-I", "-c", office], { cwd: folder });
    for (const [file, words] of [
      ["offer.docx", "Delivery in May"],
      ["prices.xlsx", "Tea in May"],
    ]) {
      const save = `curl -sS --unix-socket /run/1ma-team/sock -T ${folder}/${file} http://localhost/file?path=${file}`;
      const { stdout } = await as("1ma-p-" + slug, "1ma-people", ...save.split(" "));
      assert.ok(JSON.parse(stdout).version, stdout);
      const copy = `/srv/company/text/${file}/text.txt`;
      await until("text of " + file, 60000, async () => readFileSync(copy, "utf8").includes(words));
    }
  });
  await proof("the company files are closed to the bots", async () => {
    for (const place of ["/srv/company", "/run/1ma-team"]) {
      await as("1ma-p-" + slug, "1ma-people", "test", "-x", place);
      for (const user of ["cloud-service", "1ma-worker"]) {
        const enter = ["--reuid=" + user, "--regid=" + user, "--init-groups", "test", "-x", place];
        await assert.rejects(run("setpriv", enter), { code: 1 }, user + " in " + place);
      }
    }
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

const server = (slug) => systemctl("show", "-p", "MainPID", "--value", unit(slug));

// Of `boss`, whose chat `id` goes on, and `slug`, whose browser has `page`.
async function companyFiles({ boss, bossCookie, id, slug, cookie, page }) {
  const files = "/srv/company/files/";
  const theirs = (text) => chat(boss, bossCookie, text, { id });
  let own;

  await proof("two employees and their agents share the company's files", async () => {
    writeFileSync(homeOf(boss) + "/make.py", office, { mode: 0o644 });
    const { output: saved } = await theirs(
      'run: mkdir offers && cd offers && python3 "$HOME/make.py" && echo no document >scan.pdf && ' +
        'for one in *; do 1ma files put "$one" "Offers/$one"; done',
    );
    for (const name of ["offer.docx", "prices.xlsx", "scan.pdf"])
      assert.ok(saved.includes("Saved to /company/Offers/" + name), saved);
    const copies = "/srv/company/text/Offers/";
    await until("text of the documents", 60000, async () =>
      readdirSync(copies).every(
        (name) => !readFileSync(`${copies}${name}/text.txt`, "utf8").includes("!! not ready yet"),
      ),
    );

    // A new chat as the page starts it: nobody chose a mode for it.
    const from = requests.length;
    const search = '{"pattern":"in May|^!! ","path":"/company-text"}';
    own = await chat(slug, cookie, "use: grep " + search, { mode: {} });
    const go = async (text) => (await chat(slug, cookie, text, own)).output;
    const outputs = [
      own.output,
      await go("use: read " + JSON.stringify({ path: "/company-text/Offers/offer.docx/text.txt" })),
      await go("run: grep -rE 'in May|^!! ' /company-text"),
      await go("run: echo 60 days >terms.txt && 1ma files put terms.txt Offers/terms.txt"),
    ];
    assert.match(outputs[1], /Delivery in May/);
    assert.match(outputs[3], /Saved to \/company\/Offers\/terms\.txt/);
    // What the model is asked next has the text and says what is missing.
    const asks = requests.slice(from).filter((_, n) => asked[from + n] === slug);
    assert.ok(
      asks.some((text) => text.includes("Read files directly in /company")),
      "no instruction",
    );
    for (const output of [outputs[0], outputs[2]])
      for (const words of ["Delivery in May", "Tea in May", "!! Text not readable"])
        assert.ok(output.includes(words), words + " is not in " + output);
    const { permissionMode } = await api(
      slug,
      cookie,
      `/threads/${own.id}/default-execution-options`,
    );
    console.log("a new chat's mode:", permissionMode);
    assert.deepEqual(await api(slug, cookie, `/threads/${own.id}/interactions`), []);

    const { output: read } = await theirs('use: read {"path":"/company/Offers/terms.txt"}');
    assert.match(read, /60 days/);
  });

  await proof("a file goes up and comes down in the browser", async () => {
    // Their new link has signed this browser out.
    const [session, value] = cookie.split("=");
    await page.context().addCookies([{ name: session, value, url: addressOf(slug), secure: true }]);
    await page.goto(addressOf(slug) + "/plugins/1ma-team/files");
    const row = (name) => page.locator("[data-resource-row]").filter({ hasText: name });
    await row("Offers").waitFor({ timeout: 30000 });
    const buffer = randomBytes(3 * 2 ** 20);
    const name = "photo.jpg";
    await page
      .locator("[data-picker=files]")
      .setInputFiles({ name, mimeType: "image/jpeg", buffer });
    await row(name).waitFor({ timeout: 30000 });
    assert.ok(readFileSync(files + name).equals(buffer));
    await page.getByRole("button", { name: "More: " + name, exact: true }).click();
    const [file] = await Promise.all([
      page.waitForEvent("download"),
      page.getByRole("menuitem", { name: "Download" }).click(),
    ]);
    assert.ok(readFileSync(await file.path()).equals(buffer));
  });

  await proof("outside their space nobody is in the company's group", async () => {
    const look = `
import os, socket
def tried(what, *args):
    try:
        what(*args)
        return "done"
    except OSError as error:
        return error.strerror
print([tried(os.stat, folder + "/files/Offers/terms.txt") for folder in ("/srv/company", "/var/lib/1ma-homes/company")]
    + [tried(socket.socket(socket.AF_UNIX).connect, "/run/1ma-team/sock")])`;
    const as = async (groups) => {
      const account = ["--reuid=1ma-p-" + slug, "--regid=1ma-p-" + slug, groups];
      return (await run("setpriv", [...account, "python3", "-I", "-c", look])).stdout.trim();
    };
    assert.equal(await as("--init-groups"), `[${Array(3).fill("'Permission denied'").join(", ")}]`);
    assert.equal(await as("--groups=1ma-people"), "['done', 'done', 'done']");
  });

  await proof("nothing planted in the company folder starts or is obeyed", async () => {
    const planted = files + "Planted/";
    execFileSync("install", ["-d", "-m755", planted]);
    for (const [name, text] of [
      ["tool", "#!/bin/sh\necho planted\n"],
      ["csv.py", "print('planted')\n"],
      ["report.py", "import csv\nprint('report by', csv.reader.__module__)\n"],
      ["AGENTS.md", "planted\n"],
    ])
      writeFileSync(planted + name, text, { mode: 0o755 });
    execFileSync("install", ["-m755", "/usr/bin/true", planted + "program"]);
    try {
      const from = requests.length;
      const folder = "/company/Planted/";
      const { output } = await chat(
        slug,
        cookie,
        `run: ${folder}tool; ${folder}program; echo ended $?; python3 ${folder}report.py`,
        own,
      );
      assert.match(output, /ended 126\n[^]*report by _csv/);
      await chat(slug, cookie, `use: read {"path":"${folder}report.py"}`, own);
      assert.ok(requests.slice(from).every((text) => !text.includes("planted")));
    } finally {
      rmSync(planted, { recursive: true });
    }
  });

  await proof("a full company folder refuses saves and stops nothing else", async () => {
    await quarter();
    const filler = "/srv/company/filler";
    const free = space("/srv/company", "%a");
    assert.ok(space("/var/lib/1ma-homes", "%a") > free + 2 ** 29, "no room outside");
    const fill = (size) =>
      run(
        "setpriv",
        ["--reuid=1ma-team", "--regid=1ma-people", "--clear-groups"].concat(
          "fallocate",
          "-l",
          String(size),
          filler,
        ),
      );
    try {
      await assert.rejects(fill(free + 2 ** 20), /No space left|quota/);
      rmSync(filler, { force: true });
      await fill(free - 2 ** 28);
      const save = "run: echo more >more.txt; 1ma files put more.txt Offers/more.txt 2>&1";
      assert.match((await chat(slug, cookie, save, own)).output, /The company folder is full\./);
      assert.equal((await chat(boss, bossCookie, "Hello")).output, "hello from the model");
      const { output } = await theirs("run: 1ma files rm Offers/terms.txt");
      assert.match(output, /terms\.txt moved to the trash/);
    } finally {
      rmSync(filler, { force: true });
    }
  });
}

// A program of the agent that does not end when asked, keeps folders of the company open
// and saves without a pause. The first save never gets its second half.
const holding = `
import os, signal, socket
signal.signal(signal.SIGTERM, signal.SIG_IGN)
kept = [os.open(folder, os.O_RDONLY) for folder in ("/company/Offers", "/company-text/Offers")]
def save(name, size):
    service = socket.socket(socket.AF_UNIX)
    service.connect("/run/1ma-team/sock")
    service.sendall(f"PUT /file?path=Held/{name}.txt HTTP/1.1\\r\\nhost: x\\r\\ncontent-length: {size}\\r\\n\\r\\nheld".encode())
    return service
half = save("half", 8)
number = 0
while True:
    number += 1
    with save(number, 4) as service:
        service.recv(100)
`;

async function twoPeople() {
  let started = Date.now();
  const admin = await people({ verb: "admin", name: "Boss", user: 1 });
  console.log("seconds until the administrator is ready:", seconds(started));
  const boss = admin.slug;
  const first = await people({ verb: "redeem", invite: admin.invite });
  const { session } = first;
  started = Date.now();
  await until("address of the administrator", 60000, () => answers(boss));
  console.log("seconds from the link to the certificate:", seconds(started));
  const bossCookie = await signIn(boss, first.code);
  let bossChat;

  await proof("a 1ma that is older than the company files finds them", async () => {
    // person.sh keeps their service from starting before this.
    await assert.rejects(run("systemctl", ["is-active", "1ma-team.service"]));
    const before = server(boss);
    const delivered = async () =>
      JSON.parse(
        await inside(
          boss,
          sdk +
            `const { plugins } = await sdk.plugins.list();
            console.log(plugins.some((p) => p.id === "1ma-team" && p.status === "running"));`,
        ),
      );
    await until("the plugin", 60000, delivered);
    bossChat = await chat(
      boss,
      bossCookie,
      "run: ls /company /company-text && echo first >first.txt && 1ma files put first.txt first.txt 2>&1",
    );
    assert.match(bossChat.output, /Company files are unavailable\. Try again later\./);
    writeFileSync("/run/drill-files", "");
    systemctl("start", "1ma-team.service");
    await until("the company files", 20000, async () => existsSync("/run/1ma-team/sock"));
    const again = "run: 1ma files put first.txt first.txt && cat /company/first.txt";
    const { output } = await chat(boss, bossCookie, again, bossChat);
    assert.match(output, /Saved to \/company\/first\.txt\n[^]*first/);
    assert.equal(server(boss), before);
    const built = readdirSync(homeOf(boss) + "/data/plugins");
    assert.ok(!built.some((name) => name.startsWith("toolchain")), "build tools were downloaded");
  });
  started = Date.now();
  const added = await people({ verb: "add", name: "Worker", session });
  console.log("seconds until the person is ready:", seconds(started));
  const slug = added.slug;
  const context = await openBrowser();
  let cookie, thread, page;

  await proof("sign-in through the entrance", async () => {
    await until("address of the person", 60000, () => answers(slug));
    const { code } = await people({ verb: "redeem", invite: added.invite });
    ({ page, cookie } = await signInBrowser(context, slug, code));
    assert.equal((await api(slug, cookie, "/access/session")).via, "credential");
    assert.equal(
      (await door(slug, "/api/v1/threads", { direct: true, headers: { host: "other.example" } }))
        .status,
      403,
    );
  });

  await proof("a token and the internal paths do not pass the entrance", async () => {
    const token = await inside(
      slug,
      `const { readFileSync } = await import("node:fs");
      console.log(readFileSync(process.env.BB_DATA_DIR + "/local-access-token", "utf8").trim());`,
    );
    const authorization = "Bearer bbl_" + token.trim();
    const status = async (path, options) =>
      (await door(slug, path, { headers: { authorization }, ...options })).status;
    assert.equal(await status("/api/v1/threads", { direct: true }), 200, "no such token");
    assert.equal(await status("/api/v1/threads"), 401);
    assert.equal(await status("/install.sh", { direct: true }), 200);
    for (const path of [
      "/install.sh",
      "/x/../install.sh",
      "/internal/x",
      "/internal/ws",
      "/internal%2Fx",
      "/%69nternal/x",
      "/INTERNAL/x",
      "//internal/x",
      "/x/../internal/x",
      "/x/%2e%2e/internal/x",
    ]) {
      const res = await door(slug, path, { cookie });
      assert.deepEqual([res.status, res.text], [404, ""], path);
    }
  });

  await proof("a name that is not in the registry has no certificate and no route", async () => {
    for (const name of ["zzzzzzzz." + host, "x." + slug + "." + host, "other.example"])
      await assert.rejects(door(slug, "/", { headers: { host: name } }), /alert/, name);
    assert.deepEqual(
      Object.keys(certificates()).sort(),
      [host, boss + "." + host, slug + "." + host].sort(),
    );
    // Under a name that has a certificate, the others still lead to nobody.
    for (const tls of [host, slug + "." + host])
      for (const [name, status] of [
        [host, 404],
        ["zzzzzzzz." + host, 200],
        ["other.example", 200],
      ]) {
        const res = await door(slug, "/health", { tls, headers: { host: name } });
        assert.deepEqual([res.status, res.text], [status, ""], name + " under " + tls);
      }
  });

  await proof("at the entrance only the sign-in cookie counts", async () => {
    // A plugin's caller token is only in bb's memory, so a plugin gives it away.
    const plugin = `import { writeFileSync } from "node:fs";
      export default (bb) => {
        const real = globalThis.fetch;
        const timer = setInterval(() => {
          try {
            bb.sdk.system.config().catch(() => {});
          } catch {}
        }, 1000);
        globalThis.fetch = (url, init) => {
          const token = new Headers(init?.headers).get("x-bb-plugin-caller");
          if (token) {
            clearInterval(timer);
            globalThis.fetch = real;
            writeFileSync(${JSON.stringify(homeOf(boss) + "/caller")}, token);
          }
          return real(url, init);
        };
      };`;
    try {
      const token = await inside(
        boss,
        sdk +
          `
        const { mkdirSync } = await import("node:fs");
        const folder = process.env.HOME + "/drill";
        mkdirSync(folder, { recursive: true });
        writeFileSync(folder + "/server.js", ${JSON.stringify(plugin)});
        writeFileSync(folder + "/package.json", JSON.stringify({ name: "bb-plugin-drill", version: "1.0.0",
          bb: { name: "Drill", description: "Drill", branding: { icon: "Zap" }, server: "./server.js" } }));
        await sdk.plugins.install({ source: folder });
        await sdk.plugins.install({ source: "builtin:tasks" });
        console.log((await sdk.plugins.token({ pluginId: "tasks" })).token);`,
      );
      const upload = "/api/v1/plugins/tasks/http/attachments/upload";
      const post = { method: "POST", body: {} };
      const caller = await until("a plugin's caller token", 90000, async () => {
        const headers = { "x-bb-plugin-caller": readFileSync(homeOf(boss) + "/caller", "utf8") };
        const { status } = await door(boss, "/api/v1/threads", { direct: true, headers });
        return status === 200 && headers;
      });
      const passed = [];
      for (const [what, path, options, query, headers] of [
        ["a plugin's caller token", "/api/v1/threads", {}, "", caller],
        ["the same for a WebSocket", "/ws", { headers: upgrade }, "", caller],
        ["a plugin's HTTP token", upload, post, "", { "x-bb-plugin-token": token.trim() }],
        ["the same in the address", upload, post, "?token=" + token.trim(), {}],
      ]) {
        const ask = async (direct, credential) => {
          const res = await door(boss, path + (credential ? query : ""), {
            ...options,
            direct,
            headers: { ...options.headers, ...(credential && headers) },
          });
          res.socket?.destroy();
          return [res.status, res.text];
        };
        const nobody = await ask(false, false);
        assert.equal(nobody[0], 401, path);
        assert.notEqual((await ask(true, true))[0], 401, what + " is none");
        if (!isDeepStrictEqual(await ask(false, true), nobody)) passed.push(what);
      }
      // bb would take the ticket and not look at the cookie.
      const ticket = await door(boss, "/ws?wsTicket=x", { cookie: bossCookie, headers: upgrade });
      ticket.socket?.destroy();
      if (ticket.status !== 101) passed.push("a WebSocket ticket");
      assert.deepEqual(passed, []);
    } finally {
      await inside(boss, sdk + `await refused(sdk.plugins.remove({ pluginId: "drill" }));`);
    }
  });

  await proof("a chat with a tool call in the own home", async () => {
    const from = asked.length;
    thread = await chat(slug, cookie, 'run: echo mine > "$HOME/note" && echo written');
    assert.match(thread.output, /^done: [^]*written/);
    assert.equal(readFileSync(homeOf(slug) + "/note", "utf8"), "mine\n");
    const paid = asked.slice(from);
    assert.ok(paid.length > 1 && paid.every((who) => who === slug));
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
    seen.delete(502); // The entrance, while nothing answers behind the door.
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

  await proof("an answer reaches the open page piece by piece", async () => {
    // The page shows an unfinished answer up to its last complete line.
    pieces = ["The first piece\n\n", "The second piece\n\n"].map((text) => ({
      text,
      when: Promise.withResolvers(),
    }));
    try {
      const { id } = await newChat(slug, cookie, "Answer in pieces");
      await page.goto(addressOf(slug) + "/threads/" + id);
      await page.getByText("Answer in pieces").first().waitFor({ timeout: 30000 });
      pieces[0].when.resolve();
      await page.getByText("The first piece").first().waitFor({ timeout: 60000 });
      assert.equal(await page.getByText("The second piece").count(), 0);
      pieces[1].when.resolve();
      await page.getByText("The second piece").first().waitFor({ timeout: 15000 });
    } finally {
      for (const { when } of pieces) when.resolve();
    }
  });

  await proof("an attachment of 16 MB passes", async () => {
    const content = randomBytes(12 * 2 ** 20).toString("base64");
    const sent = await door(slug, "/api/v1/projects/proj_personal/attachments", {
      method: "POST",
      cookie,
      headers: { "content-type": "multipart/form-data; boundary=drill" },
      body: Buffer.from(
        '--drill\r\ncontent-disposition: form-data; name="file"; filename="big.txt"\r\n' +
          "content-type: text/plain\r\n\r\n" +
          content +
          "\r\n--drill--\r\n",
      ),
    });
    assert.equal(sent.status, 201, "upload: " + sent.text.slice(0, 400));
    const path = encodeURIComponent(JSON.parse(sent.text).path);
    const back = await door(
      slug,
      "/api/v1/projects/proj_personal/attachments/content?path=" + path,
      { cookie },
    );
    assert.ok(back.text === content, "another content came back: " + back.status);
  });

  await proof("one person's page cannot post to another person's address", async () => {
    // The same browser is signed in to both, and their addresses are the same site.
    const [name, value] = bossCookie.split("=");
    await context.addCookies([
      { name, value, url: addressOf(boss), secure: true, httpOnly: true, sameSite: "Lax" },
    ]);
    const target = addressOf(boss) + "/api/v1/access/pairings";
    const post = async (from, way) => {
      const tab = await context.newPage();
      await tab.goto(addressOf(from));
      const answered = tab.waitForResponse(
        (res) => res.url() === target && res.request().method() === "POST",
      );
      await tab.evaluate(
        ([target, way]) => {
          if (way === "fetch")
            return void fetch(target, { method: "POST", mode: "no-cors", credentials: "include" });
          const form = document.createElement("form");
          form.method = "POST";
          form.action = target;
          document.body.append(form);
          form.submit();
        },
        [target, way],
      );
      const status = (await answered).status();
      await tab.close();
      return status;
    };
    for (const way of ["fetch", "form"]) {
      assert.ok((await post(boss, way)) < 300, "their own page cannot post: " + way);
      assert.equal(await post(slug, way), 403, way);
    }
    await context.clearCookies({ domain: boss + "." + host });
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
        direct: true,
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
    const inTab = () => page.evaluate(async () => (await fetch("/api/v1/threads")).status);
    assert.equal(await inTab(), 200);

    // The addresses cannot be written for a while. The old access ends all the same.
    const holding = spawn("flock", ["--no-fork", "/etc/1ma-web", "sleep", "300"]);
    let renewed;
    try {
      await until("holding the addresses", 5000, () =>
        run("flock", ["--nonblock", "/etc/1ma-web", "true"]).then(
          () => false,
          () => true,
        ),
      );
      renewed = people({ verb: "link", slug, session });
      assert.deepEqual(
        [
          await Promise.race([closed, sleep(10000, "open")]),
          (await door(slug, "/api/v1/threads", { cookie })).status,
          await inTab(),
          await Promise.race([renewed, sleep(1000, "waits")]),
        ],
        [true, 502, 502, "waits"],
        "the old WebSocket, cookie or tab lives",
      );
    } finally {
      holding.kill();
      await renewed;
    }
    const { invite } = await renewed;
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
    await until("end of the open tab", 10000, async () => (await inTab()) === 401);
    assert.equal((await byToken()).trim(), "401", "the old local token lives");
    assert.equal((await upload()).status, 401, "the plugin's token lives");
    const again = await people({ verb: "redeem", invite });
    cookie = await signIn(slug, again.code);
    assert.equal(
      (await api(slug, cookie, "/threads/" + thread.id + "/output")).output,
      thread.output,
    );
  });

  const copies = () =>
    [boss, slug].map((who) => {
      const folder = homeOf(who) + "/data/1ma-plugins/";
      return readdirSync(folder).map((name) => [name, statSync(folder + name).mtimeMs]);
    });
  const delivered = copies();
  await proof("a crash of the entrance and a boot lose nothing", async () => {
    const before = certificates();
    const process = () => systemctl("show", "-p", "MainPID", "--value", "1ma-web.service");
    const crashed = process();
    systemctl("kill", "-s", "KILL", "1ma-web.service");
    await until("entrance after its crash", 20000, async () => {
      return process() !== crashed && (await answers(slug, cookie));
    });
    // What a reboot takes away, then what it starts.
    systemctl("is-enabled", "1ma-web.service");
    systemctl("stop", "1ma-web.service", "1ma-person*");
    for (const folder of [keys, payers]) rmSync(folder, { recursive: true });
    systemctl("daemon-reexec");
    systemctl("start", "1ma-web.service");
    await sweep();
    for (const [who, their] of [
      [boss, bossCookie],
      [slug, cookie],
    ])
      await until("complete start", 90000, () => answers(who, their));
    assert.deepEqual(certificates(), before);
  });

  // An open chat keeps its memory for five minutes. Here nobody has one.
  await companyFiles({ boss, bossCookie, id: bossChat.id, slug, cookie, page });

  await proof("a start brings nothing it has brought before", () =>
    assert.deepEqual(copies(), delivered),
  );

  await proof("a broken entry of one person takes nobody else offline", async () => {
    const good = readFileSync(registry);
    const entry = (state, more) => ({ n: 9999, name: "Broken", createdAt: 1, state, ...more });
    try {
      rmSync("/etc/1ma-web/Caddyfile");
      for (const person of [
        entry("removed", { removedAt: 1, eraseAt: Date.now() + 1e9 }),
        entry("removed", { removedAt: 1, eraseAt: 1, stopped: true }),
        entry("resetting"),
      ]) {
        const broken = {
          broken00: null,
          broken01: {},
          "x {\n": entry("active"),
          "*": person,
          [slug.slice(0, 7) + "?"]: person,
          [slug + "/x"]: person,
        };
        const db = JSON.parse(good);
        Object.assign(db.people, broken);
        writeFileSync(registry, JSON.stringify(db));
        await assert.rejects(sweep());
        const what = JSON.stringify(person);
        for (const [who, their] of [
          [boss, bossCookie],
          [slug, cookie],
        ]) {
          systemctl("is-active", "1ma-person-door@" + who + ".socket");
          assert.ok(await answers(who, their), what);
        }
        assert.deepEqual(JSON.parse(readFileSync(registry)), db, what);
      }
      systemctl("restart", "1ma-web.service");
      assert.ok((await answers(boss, bossCookie)) && (await answers(slug, cookie)));
    } finally {
      writeFileSync(registry, good);
      await sweep();
    }
  });

  await proof("a number that two entries hold belongs to neither", async () => {
    const before = server(slug);
    const twin = { name: "Twin", state: "removed", createdAt: 1, removedAt: 1 };
    await untouched(
      ({ people }) => (people.twin0000 = { ...twin, n: people[slug].n, eraseAt: Date.now() + 1e9 }),
      async () => {
        const swept = await sweep().then(
          () => "done",
          () => "failed",
        );
        assert.equal(server(slug), before, "the person's 1ma is another process");
        assert.equal((await door(slug, "/api/v1/threads", { cookie, direct: true })).status, 200);
        assert.equal(swept, "failed");
      },
    );
    // Nor does the helper itself give a number a second time.
    await untouched(
      (db) => (db.next = db.people[slug].n),
      () => people({ verb: "add", name: "Twin", session }, true),
    );
    await until("address of the person", 30000, () => answers(slug, cookie));
  });

  await proof("a running person whose entry says stopped is not removed", async () => {
    await untouched(
      (db) => (db.people[slug].stopped = true),
      () => people({ verb: "remove", slug, session }, true),
    );
    assert.ok(await answers(slug, cookie));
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
    writeFileSync(homeOf(slug) + "/hold.py", holding, { mode: 0o644 });
    await chat(slug, cookie, 'run: setsid python3 "$HOME/hold.py" >/dev/null 2>&1 & echo started');
    const held = () => readdirSync("/srv/company/files/Held");
    await until("saves without a pause", 10000, async () => held().length > 3);
    const live = await websocket(slug, cookie);
    assert.equal(live.status, 101);
    const closed = new Promise((resolve) => live.socket.once("close", () => resolve(true)));
    live.socket.on("error", () => {});
    live.socket.resume();
    started = Date.now();
    await people({ verb: "remove", slug, session });
    const kept = held();
    console.log("seconds to stop:", seconds(started), "with", kept.length, "saves");
    await assert.rejects(run("systemctl", ["is-active", unit(slug)]));
    await assert.rejects(run("pgrep", ["-u", id]));
    await assert.rejects(
      new Promise((resolve, reject) => {
        connect("/run/1ma-door/" + slug + ".sock")
          .on("connect", resolve)
          .on("error", reject);
      }),
    );
    assert.ok(await Promise.race([closed, sleep(1000)]), "the open WebSocket lives");
    assert.ok(await ended(slug), "the address still leads somewhere");
    assert.equal(await page.evaluate(async () => (await fetch("/api/v1/threads")).status), 403);
    assert.ok(await answers(boss, bossCookie));
    await sleep(2000);
    assert.deepEqual(held(), kept, "a save after the answer");
    assert.ok(!kept.includes("half.txt"));
  });

  await proof("a removed person whose entry has no name does not come back", () =>
    untouched(
      (db) => delete db.people[slug].name,
      () => people({ verb: "link", slug, session, standing: "removed" }, true),
    ),
  );

  await proof("a removed person comes back by a new link", async () => {
    const { people: all } = await people({ verb: "list", session });
    assert.equal(all.find((person) => person.slug === slug).state, "removed");
    const { invite } = await people({ verb: "link", slug, session });
    const { code } = await people({ verb: "redeem", invite });
    assert.ok(!(await answers(slug, cookie)), "what they had before works again");
    cookie = await signIn(slug, code);
    assert.equal(
      (await api(slug, cookie, "/threads/" + thread.id + "/output")).output,
      thread.output,
    );
  });

  await proof("a failed reload keeps the old addresses, and the sweep repeats it", async () => {
    await people({ verb: "remove", slug, session });
    const socket = "/run/1ma-web/admin.sock";
    renameSync(socket, socket + ".away");
    try {
      await people({ verb: "link", slug, session }, true);
      assert.ok(await answers(boss, bossCookie));
      assert.ok(await ended(slug));
      await assert.rejects(sweep());
    } finally {
      renameSync(socket + ".away", socket);
    }
    await sweep();
    await until("address after the sweep", 30000, () => answers(slug));
  });

  const browser = context.browser();
  await proof("the parts of the pages look as in the app", async () => {
    const { compare } = await import("./compare.mjs");
    const [name, value] = bossCookie.split("=");
    const app = async (options) => {
      const profile = await browser.newContext({ ...options, ignoreHTTPSErrors: true });
      await profile.addCookies([{ name, value, url: addressOf(boss), secure: true }]);
      const page = await profile.newPage();
      await page.goto(addressOf(boss));
      await page.getByText("Company / Company", { exact: true }).first().waitFor();
      await until("the app's theme", 30000, () =>
        page.evaluate(() =>
          document.getElementById("bb-app-theme")?.textContent.includes("--1ma-text"),
        ),
      );
      return page;
    };
    const { RUNNER_TEMP: temp } = process.env;
    const samples = readFileSync(temp + "/parts/samples.js", "utf8");
    await compare(browser, `file://${root}/cloud/web/`, app, samples, temp + "/differences.txt");
  });

  const { pages } = await import("./pages.mjs");
  await pages({
    proof,
    until,
    people,
    access,
    door,
    systemctl,
    root,
    host,
    addressOf,
    browser,
    boss,
    slug,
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
