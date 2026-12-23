// The join page and the Team page in a real browser: the entrance, the entry, the
// helper and the gateway are real, only the vendor of the AI is a stand-in.
import assert from "node:assert/strict";
import { execFile, execFileSync, spawn } from "node:child_process";
import { randomBytes } from "node:crypto";
import {
  chmodSync,
  mkdirSync,
  readdirSync,
  readFileSync,
  renameSync,
  rmSync,
  writeFileSync,
} from "node:fs";
import { DatabaseSync } from "node:sqlite";
import { promisify } from "node:util";
import { screens } from "./screens.mjs";

const run = promisify(execFile);
const files = "/var/lib/1ma-people/";
const registry = files + "registry.json";
const links = files + "links.json";
const token = () => randomBytes(32).toString("hex");
const failed = "Couldn’t do that. Try again.";
const ended = /<h1>Your access has ended<\/h1>/;

export async function pages({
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
}) {
  const origin = "https://" + host;
  const newProfile = () => browser.newContext({ ignoreHTTPSErrors: true });
  const press = (scope, name) => scope.getByRole("button", { name, exact: true }).click();
  const see = (scope, text) =>
    scope.getByText(text, { exact: true }).first().waitFor({ timeout: 60000 });
  const row = (page, name) => page.locator("#people .row", { hasText: name });
  const site = (path, { headers, ...options } = {}) =>
    door(slug, path, { tls: host, ...options, headers: { host, origin, ...headers } });
  const ask = async (cookie, body, headers) => {
    const res = await site("/team", { method: "POST", cookie, body, headers });
    return res.text && JSON.parse(res.text);
  };
  const entries = () => JSON.parse(readFileSync(registry, "utf8")).people;
  function edit(file, change) {
    const data = JSON.parse(readFileSync(file, "utf8"));
    change(data);
    writeFileSync(file + ".drill", JSON.stringify(data), { mode: 0o600 });
    renameSync(file + ".drill", file);
  }

  // Another browser that has opened a link and pressed the button.
  async function open(link, { profile, press: pressed = true } = {}) {
    const page = await (profile ?? (await newProfile())).newPage();
    await page.goto(link.startsWith("https:") ? link : `${origin}/join#${link}`);
    if (pressed) await press(page, "Open");
    return page;
  }
  async function inside(page, who) {
    await page.waitForURL(addressOf(who) + "/", { timeout: 60000 });
    const session = () => fetch("/api/v1/access/session").then((res) => res.json());
    assert.equal((await page.evaluate(session)).via, "credential");
    const cookies = await page.context().cookies(addressOf(who));
    return cookies.map(({ name, value }) => name + "=" + value).join("; ");
  }
  const allowed = async (who, cookie) =>
    (await door(who, "/api/v1/threads", { cookie })).status === 200;
  const refused = async (link) => {
    const page = await open(link);
    await see(page, "This link doesn’t work");
    const text = await page.locator("body").innerText();
    await page.context().close();
    return text;
  };

  let session;
  const cookieOf = (value) => "__Host-team=" + value;
  async function administrator() {
    const good = session && !(await ask(cookieOf(session), { verb: "list" })).error;
    if (!good) {
      const { invite } = await people({ verb: "admin", slug: boss });
      ({ session } = await people({ verb: "redeem", invite }));
    }
    return session;
  }
  async function team() {
    const profile = await newProfile();
    await profile.addCookies([
      {
        name: "__Host-team",
        value: await administrator(),
        url: origin,
        secure: true,
        httpOnly: true,
        sameSite: "Strict",
      },
    ]);
    const page = await profile.newPage();
    await page.goto(origin + "/team");
    await page.getByRole("heading", { name: "Team", exact: true }).waitFor({ timeout: 30000 });
    return page;
  }
  const dialogOf = (page) => page.getByRole("dialog");
  // The link that the page shows once.
  async function shown(page, name) {
    await see(dialogOf(page), "Link for " + name);
    await see(dialogOf(page), "Works once, for 7 days.");
    const link = await page.getByLabel("Link", { exact: true }).inputValue();
    assert.match(link, new RegExp(`^${origin}/join#[a-f0-9]{64}$`));
    return link;
  }
  const colleague = () =>
    Object.entries(entries()).findLast(([, person]) => person.name === "Olga")[0];

  await proof("only the button spends a link, and it leads into the own 1ma", async () => {
    const { invite } = await people({ verb: "link", slug, session: await administrator() });
    const before = readFileSync(links, "utf8");
    // A preview in a chat, a scanner of mail, the person who only looks.
    for (const method of ["GET", "HEAD"]) {
      const res = await site("/join", { method });
      assert.equal(res.status, 200);
      assert.ok(!res.text.includes(invite));
    }
    const page = await open(invite, { press: false });
    for (let n = 0; n < 2; n++) {
      await see(page, "Your 1ma is ready");
      await see(page, "Acme");
      await see(page, "Your company can request a copy of your chats.");
      await page.reload();
    }
    assert.ok(readFileSync(links, "utf8") === before, "looking has spent the link");
    await press(page, "Open");
    await inside(page, slug);
    const used = await refused(invite);
    const second = await people({ verb: "link", slug, session });
    edit(links, ({ invites }) => (invites[slug].until = Date.now() - 1));
    const texts = [used, await refused(second.invite), await refused(token())];
    texts.push(await open("not-a-link", { press: false }).then((p) => p.innerText("body")));
    assert.deepEqual(new Set(texts).size, 1, texts.join("\n--\n"));
  });

  await proof("the administrator's link leads to Team, and Team into their own 1ma", async () => {
    const { invite } = await people({ verb: "admin", slug: boss });
    const page = await open(invite);
    await page.waitForURL(origin + "/team", { timeout: 60000 });
    await page.getByRole("heading", { name: "Team", exact: true }).waitFor();
    await see(row(page, "Boss"), "Administrator");
    assert.equal(await row(page, "Boss").getByRole("button").count(), 1);
    const [cookie, ...others] = await page.context().cookies(origin);
    assert.deepEqual(others, []);
    const { value, expires, ...rest } = cookie;
    assert.deepEqual(rest, {
      name: "__Host-team",
      domain: host,
      path: "/",
      httpOnly: true,
      secure: true,
      sameSite: "Strict",
    });
    assert.ok(Math.abs(expires - Date.now() / 1000 - 30 * 86400) < 600);
    session = value;
    await press(page, "Open 1ma");
    await inside(page, boss);
  });

  await proof("an invited colleague joins in another browser", async () => {
    const page = await team();
    await page.context().grantPermissions(["clipboard-read", "clipboard-write"], { origin });
    await page.getByLabel("Name", { exact: true }).fill("Olga");
    await press(page, "Invite");
    const first = await shown(page, "Olga");
    await press(dialogOf(page), "Copy");
    await see(dialogOf(page), "Copied");
    assert.equal(await page.evaluate(() => navigator.clipboard.readText()), first);
    await press(dialogOf(page), "Done");
    await see(row(page, "Olga"), "Invited");
    // As after a first start that failed: a new link finishes the adding.
    const olga = colleague();
    edit(registry, (db) => (db.people[olga].state = "adding"));
    await press(row(page, "Olga"), "New link");
    const second = await shown(page, "Olga");
    await press(dialogOf(page), "Done");
    await refused(first);
    await inside(await open(second), olga);
    await page.reload();
    await row(page, "Olga").waitFor();
    assert.equal(await row(page, "Olga").getByText("Invited").count(), 0);
  });

  const { Gateway } = await import(root + "/cloud/proxy/gateway.mjs");
  const { admin } = await import(root + "/cloud/proxy/server.mjs");
  const vendorKeys = {};
  let waits;
  let checks = 0;
  const gateway = new Gateway(
    new DatabaseSync(":memory:"),
    {
      provider: "Example",
      endpoint: "https://vendor.example/v1/chat/completions",
      model: "example",
      context: 100,
      input: 2,
      output: 3,
      limit: 1e6,
    },
    token(),
    async (_, { headers }) => {
      checks++;
      const key = headers.authorization.slice(7);
      if (key === vendorKeys.slow) await waits.promise;
      if (key === vendorKeys.wrong) return new Response("", { status: 401 });
      if (key === vendorKeys.down) return new Response("", { status: 500 });
      return new Response(
        'data: {"choices":[{"index":0,"delta":{"content":"Hi"},"finish_reason":"stop"}]}\n\n' +
          'data: {"choices":[],"usage":{"prompt_tokens":1,"completion_tokens":1}}\n\ndata: [DONE]\n\n',
      );
    },
  );
  mkdirSync("/run/1ma-proxy", { recursive: true });
  const socket = "/run/1ma-proxy/admin.sock";
  rmSync(socket, { force: true });
  await new Promise((resolve) => admin(gateway).listen(socket, resolve));
  chmodSync(socket, 0);

  await proof(
    "the AI key: saved, refused, limit reached, and it stays with the gateway",
    async () => {
      for (const name of ["first", "slow", "wrong", "down"])
        vendorKeys[name] = `${name}-${token()}`;
      checks = 0;
      delete gateway.key;
      gateway.db.exec("DELETE FROM usage");
      gateway.policy.limit = 1e6;
      const page = await team();
      const seen = [];
      const reading = [];
      page.on("response", (res) =>
        reading.push(res.text().then((text) => seen.push(text, JSON.stringify(res.headers())))),
      );
      const field = page.getByLabel("Example API key", { exact: true });
      const save = async (key) => {
        await field.fill(key);
        await press(page, "Save");
      };
      const saved = page.locator("#saved");
      // The session is checked before the vendor hears of a key.
      const body = { verb: "key", key: vendorKeys.first };
      assert.deepEqual(await ask(cookieOf(token()), body), { error: "Denied" });
      assert.deepEqual([checks, gateway.key], [0, undefined]);
      await save(vendorKeys.first);
      await see(saved, "Example");
      assert.equal(gateway.key, vendorKeys.first);

      waits = Promise.withResolvers();
      await press(saved, "Replace");
      await save(vendorKeys.slow);
      const places = [];
      try {
        await until("check of the key", 10000, async () => checks === 2);
        for (const lock of ["/var/lib/1ma-backup", links + ".lock", files])
          await run("flock", ["--nonblock", lock, "true"]).catch(() =>
            assert.fail("the vendor's check holds " + lock),
          );
        for (const pid of readdirSync("/proc").filter((name) => /^\d+$/.test(name)))
          for (const name of ["cmdline", "environ"])
            try {
              const text = readFileSync(`/proc/${pid}/${name}`, "utf8");
              if (text.includes(vendorKeys.slow)) places.push(name);
            } catch {
              /* the process has ended */
            }
      } finally {
        waits.resolve();
      }
      await see(saved, "Example");
      assert.equal(gateway.key, vendorKeys.slow);

      await press(saved, "Replace");
      await save(vendorKeys.wrong);
      await see(page.locator("#key-error"), "Key not accepted.");
      await save(vendorKeys.down);
      await see(page.locator("#key-error"), failed);
      gateway.policy.limit = 1;
      await save(vendorKeys.first);
      await see(page.locator("#key-error"), "Monthly limit reached");
      assert.equal(gateway.key, vendorKeys.slow);
      await page.reload();
      await see(saved, "Monthly limit reached");
      gateway.policy.limit = 1e6;
      await page.reload();
      await see(saved, "Example");
      assert.equal(
        await saved.locator(".error").count(),
        0,
        "a refused new key marks the saved one",
      );
      gateway.db.exec(
        "INSERT INTO usage(time,model,purpose,cost,outcome) VALUES('2020','example','chat',0,'key-refused')",
      );
      await page.reload();
      await see(saved, "Key not accepted.");

      await Promise.allSettled(reading);
      assert.ok(seen.length > 10);
      const secrets = Object.values(vendorKeys);
      if (secrets.some((key) => seen.some((text) => text.includes(key)))) places.push("an answer");
      const journal = execFileSync("journalctl", ["-b", "-o", "cat"], { maxBuffer: 2 ** 28 });
      if (secrets.some((key) => journal.includes(key))) places.push("the journal");
      const search = spawn("grep", [
        ..."-rslF -D skip --exclude=homes.img -f -".split(" "),
        ..."/etc /run /tmp /var/log /var/tmp".split(" "),
        ...["people", "backup", "staging", "web"].map((name) => "/var/lib/1ma-" + name),
      ]);
      search.stdin.end(secrets.join("\n"));
      for await (const text of search.stdout) places.push(...String(text).trim().split("\n"));
      assert.deepEqual(places, []);
    },
  );

  await proof("a new link ends the earlier one, and for the administrator Team too", async () => {
    const olga = colleague();
    const { invite } = await people({ verb: "link", slug: olga, session: await administrator() });
    const cookie = await inside(await open(invite), olga);
    const page = await team();
    await press(row(page, "Olga"), "New link");
    await see(dialogOf(page), "New link for Olga?");
    await see(dialogOf(page), "Olga will be signed out on every device.");
    assert.ok(await allowed(olga, cookie), "the question alone signs out");
    await press(dialogOf(page), "New link");
    const first = await shown(page, "Olga");
    assert.ok(!(await allowed(olga, cookie)), "the old sign-in lives");
    await press(dialogOf(page), "Done");
    await see(row(page, "Olga"), "Invited");
    await press(row(page, "Olga"), "New link");
    const second = await shown(page, "Olga");
    await refused(first);
    await inside(await open(second), olga);
    await press(dialogOf(page), "Done");

    const old = cookieOf(session);
    await press(row(page, "Boss"), "New link");
    await see(dialogOf(page), "New link for Boss?");
    await press(dialogOf(page), "New link");
    const own = await shown(page, "Boss");
    assert.deepEqual(await ask(old, { verb: "list" }), { error: "Denied" });
    await press(dialogOf(page), "Done");
    await see(page, "You’re signed out");
    await see(page, "Ask 1ma for a new link.");
    const again = await open(own);
    await again.waitForURL(origin + "/team", { timeout: 60000 });
    [{ value: session }] = await again.context().cookies(origin);
  });

  await proof("another person's page cannot post to Team", async () => {
    const page = await team();
    const body = JSON.stringify({ verb: "remove", slug: colleague() });
    const before = readFileSync(registry, "utf8");
    for (const path of ["/team", "/join"])
      for (const way of ["fetch", "form"]) {
        const tab = await page.context().newPage();
        await tab.goto(addressOf(slug));
        const answered = tab.waitForResponse(
          (res) => res.url() === origin + path && res.request().method() === "POST",
        );
        await tab.evaluate(
          ([target, way, body]) => {
            if (way === "fetch")
              return void fetch(target, {
                method: "POST",
                mode: "no-cors",
                credentials: "include",
                body,
              });
            const form = document.createElement("form");
            Object.assign(form, { method: "POST", action: target, enctype: "text/plain" });
            const [name, value] = body.replace(/}$/, ',"x":"=y"}').split("=");
            form.append(Object.assign(document.createElement("input"), { name, value }));
            document.body.append(form);
            form.submit();
          },
          [origin + path, way, body],
        );
        const response = await answered;
        assert.equal(response.status(), 403, way + " to " + path);
        const { cookie } = await response.request().allHeaders();
        assert.ok(cookie?.includes(session), "the browser sends no session with it");
        await tab.close();
      }
    assert.ok(readFileSync(registry, "utf8") === before);
    assert.ok(!(await ask(cookieOf(session), { verb: "list" })).error);
  });

  await proof("nobody but the administrator gets anything from Team", async () => {
    const olga = colleague();
    const { invite } = await people({ verb: "link", slug: olga, session: await administrator() });
    const page = await open(invite);
    const cookie = await inside(page, olga);
    await page.goto(origin + "/team");
    await see(page, "You’re signed out");
    const before = readFileSync(registry, "utf8");
    const auth = JSON.parse(readFileSync(links, "utf8"));
    for (const held of [
      cookie,
      cookieOf(cookie.split("=")[1]),
      cookieOf(invite),
      cookieOf(token()),
      cookieOf(auth.team.hash),
    ])
      for (const body of [
        { verb: "list" },
        { verb: "open" },
        { verb: "add", name: "Another" },
        { verb: "link", slug: olga },
        { verb: "remove", slug },
        { verb: "key", key: vendorKeys.first },
      ])
        assert.deepEqual(await ask(held, body), { error: "Denied" }, body.verb);
    assert.ok(readFileSync(registry, "utf8") === before);
  });

  await proof("a link stays good while 1ma starts or is updated", async () => {
    const olga = colleague();
    const { invite } = await people({ verb: "link", slug: olga, session: await administrator() });
    const page = await open(invite, { press: false });
    const unit = `1ma-person@${olga}.service`;
    systemctl("stop", unit);
    try {
      await press(page, "Open");
      await see(page, "Your 1ma is starting");
      await see(page, "Try again in a minute.");
    } finally {
      systemctl("start", unit);
    }
    await until("start", 90000, () => access(olga, "health").then(() => true));
    const update = spawn("flock", ["--no-fork", "/var/lib/1ma-backup", "sleep", "300"]);
    try {
      await until("update", 5000, () =>
        run("flock", ["--nonblock", "/var/lib/1ma-backup", "true"]).then(
          () => false,
          () => true,
        ),
      );
      await page.reload();
      await press(page, "Open");
      await see(page, "1ma is updating");
      await see(page, "Try again in a few minutes.");
      // A link that is no good looks the same as ever.
      await refused(token());
    } finally {
      const gone = new Promise((resolve) => update.once("close", resolve));
      update.kill();
      await gone;
    }
    await page.reload();
    await press(page, "Open");
    await inside(page, olga);
  });

  await proof("a full team, and a crash of the entry", async () => {
    const page = await team();
    const good = readFileSync(registry, "utf8");
    try {
      edit(registry, (db) => {
        for (let n = 10; n < 25; n++)
          db.people["exampl" + n] = { n: 9000 + n, name: "Example", createdAt: 1, state: "active" };
      });
      await page.getByLabel("Name", { exact: true }).fill("Peter");
      await press(page, "Invite");
      await see(page.locator("#invite-error"), "Team is full.");
    } finally {
      writeFileSync(registry, good);
    }
    systemctl("is-enabled", "1ma-entry.socket");
    const { invite } = await people({ verb: "link", slug, session });
    const process = () => systemctl("show", "-p", "MainPID", "--value", "1ma-entry.service");
    const crashed = process();
    systemctl("kill", "-s", "KILL", "1ma-entry.service");
    // The first request after the crash already gets its answer.
    assert.equal((await site("/join")).status, 200);
    assert.notEqual(process(), crashed);
    await page.reload();
    await row(page, "Olga").waitFor();
    await inside(await open(invite), slug);
  });

  await proof("a removed person is told so and has nothing left", async () => {
    const olga = colleague();
    if (entries()[olga].state === "removed")
      await people({ verb: "link", slug: olga, session: await administrator() });
    const { invite } = await people({ verb: "link", slug: olga, session: await administrator() });
    const theirs = await open(invite);
    const cookie = await inside(theirs, olga);
    const code = await access(olga, "mint");
    const page = await team();
    await press(row(page, "Olga"), "Remove");
    await see(dialogOf(page), "Remove Olga?");
    await see(
      dialogOf(page),
      "Access ends now. Chats and files are erased in 30 days. In Telegram, remove Olga with /people.",
    );
    await press(dialogOf(page), "Remove");
    await see(row(page, "Olga"), "Removed. Erased in 30 days");
    assert.equal(await row(page, "Olga").getByRole("button").count(), 1);
    for (const path of ["/", "/api/v1/threads", "/pair", "/team", "/join"]) {
      const res = await door(olga, path, { cookie });
      assert.equal(res.status, 403, path);
      assert.match(res.text, ended);
    }
    await theirs.goto(addressOf(olga));
    await see(theirs, "Your access has ended");
    // Coming back: only the new link works.
    await press(row(page, "Olga"), "New link");
    const link = await shown(page, "Olga");
    assert.ok(!(await allowed(olga, cookie)), "the old sign-in lives again");
    const redeemed = await door(olga, "/api/v1/access/pairings/redeem", {
      method: "POST",
      body: { kind: "browser", code },
    });
    assert.ok(redeemed.status >= 400, "the old code lives again");
    await refused(invite);
    await inside(await open(link, { profile: theirs.context() }), olga);
    await people({ verb: "remove", slug: olga, session });
  });

  await proof("every screen, on a phone and a desktop, light and dark", () =>
    screens(browser, host, addressOf(colleague()), process.env.RUNNER_TEMP + "/screens"),
  );
}
