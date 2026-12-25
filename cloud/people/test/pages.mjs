// The join page and the Team page in a real browser: the entrance, the entry, the
// helper and the gateway are real, only the vendor of the AI is a stand-in.
import assert from "node:assert/strict";
import { execFile, execFileSync, spawn } from "node:child_process";
import { randomBytes } from "node:crypto";
import { once } from "node:events";
import {
  chmodSync,
  existsSync,
  mkdirSync,
  readdirSync,
  readFileSync,
  renameSync,
  rmSync,
  writeFileSync,
} from "node:fs";
import { DatabaseSync } from "node:sqlite";
import { promisify } from "node:util";
import { dialogs } from "./dialogs.mjs";
import { screens } from "./screens.mjs";

const run = promisify(execFile);
const files = "/var/lib/1ma-people/";
const registry = files + "registry.json";
const links = files + "links.json";
const backup = "/var/lib/1ma-backup";
const token = () => randomBytes(32).toString("hex");
const failed = "Couldn’t do that. Try again.";
const ended = /role="heading"[^>]*>Your access has ended</;

export async function pages({
  proof: prove,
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
  // No proof passes over an error in the pages' own script.
  let errors = [];
  const proof = (name, action) =>
    prove(name, async () => {
      errors = [];
      await action();
      assert.deepEqual(errors, []);
    });
  async function newProfile() {
    const profile = await browser.newContext({ ignoreHTTPSErrors: true });
    profile.on("weberror", (event) => {
      const url = event.page()?.url() ?? "";
      if (url.startsWith(origin + "/")) errors.push(event.error().stack);
    });
    return profile;
  }
  const press = (scope, name) => scope.getByRole("button", { name, exact: true }).click();
  const see = (scope, text) =>
    scope.getByText(text, { exact: true }).first().waitFor({ timeout: 60000 });
  const row = (page, name) => page.locator("#people [role=listitem]", { hasText: name });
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

  // As an update holds the backup directory, or an operation its turn.
  async function hold(path) {
    const holder = spawn("flock", ["--no-fork", path, "sh", "-c", "echo; exec sleep 300"]);
    await once(holder.stdout, "data");
    return async () => {
      holder.kill();
      await once(holder, "close");
    };
  }

  // So many requests are waiting for their turn. Without one, pgrep ends as failed.
  const waiting = (count, ms = 10000) =>
    until("line of " + count, ms, async () => {
      const { stdout } = await run("pgrep", ["-fc", "^flock -w "]).catch((error) => error);
      return Number(stdout) === count;
    });
  const idle = () =>
    until("end of the helper", 60000, async () => {
      const units = systemctl("list-units", "--plain", "--no-legend", "1ma-people@*");
      return !units.includes("running");
    });
  const holds = (who) => who in JSON.parse(readFileSync(links, "utf8")).invites;
  // The page's next request of this kind waits until it is let go or refused.
  async function gate(page, verb) {
    const [arrived, opened] = [Promise.withResolvers(), Promise.withResolvers()];
    let next = true;
    await page.route("**/team", async (route) => {
      if (!next || route.request().postDataJSON()?.verb !== verb) return route.fallback();
      next = false;
      arrived.resolve();
      return (await opened.promise) ? route.continue() : route.abort();
    });
    return {
      arrived: arrived.promise,
      open: () => opened.resolve(true),
      refuse: () => opened.resolve(),
    };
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
      const { invite } = await people({ verb: "admin", user: 1 });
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
  // A closed dialog fades, and until then the page behind it cannot be reached.
  const gone = (page) => dialogOf(page).waitFor({ state: "detached", timeout: 5000 });
  // The team as the page shows it: the page's frame, and every row in the document.
  const drawn = (page) =>
    Promise.all(["#team", "[role=listitem]"].map((one) => page.locator(one).count()));
  // The link that the page shows once.
  async function shown(page, name) {
    await see(dialogOf(page), "Link for " + name);
    await see(dialogOf(page), "Works once, for 7 days.");
    const link = await page.getByLabel("Link", { exact: true }).inputValue();
    assert.match(link, new RegExp(`^${origin}/join#[a-f0-9]{64}$`));
    return link;
  }
  const named = (name) =>
    Object.entries(entries()).findLast(([, person]) => person.name === name)?.[0];
  const colleague = () => named("Olga");
  const guest = () => "Guest " + randomBytes(3).toString("hex");
  const invite = async (page, name) => {
    await page.getByLabel("Name", { exact: true }).fill(name);
    await press(page, "Invite");
  };
  const renew = async (page, name) => {
    await press(row(page, name), "New link");
    await see(dialogOf(page), `New link for ${name}?`);
    await see(dialogOf(page), name + " will be signed out on every device.");
  };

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
    const wrong = await open("not-a-link", { press: false });
    await see(wrong, "This link doesn’t work");
    texts.push(await wrong.innerText("body"));
    assert.deepEqual(new Set(texts).size, 1, texts.join("\n--\n"));
  });

  await proof("the administrator's link leads to Team, and Team into their own 1ma", async () => {
    const { invite } = await people({ verb: "admin", user: 1 });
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
    await invite(page, "Olga");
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
      const fonts = new Set();
      page.on("response", (res) => {
        seen.push(JSON.stringify(res.headers()));
        // The browser gives no content for a font it has kept: it is asked for below.
        if (res.request().resourceType() === "font") fonts.add(new URL(res.url()).pathname);
        else reading.push(res.text().then((text) => seen.push(text)));
      });
      const reload = async () => {
        await Promise.all(reading);
        await page.reload();
      };
      // On the page a key stands only in its field, and there only until it is saved.
      const typed = async (value) =>
        assert.deepEqual(
          await page.evaluate((secrets) => {
            const { type, value } = document.getElementById("key");
            const others = [...document.querySelectorAll("input:not(#key)")].map((n) => n.value);
            const all = [document.documentElement.outerHTML, location.href, ...others].join("\n");
            return { type, value, repeated: secrets.some((key) => all.includes(key)) };
          }, Object.values(vendorKeys)),
          { type: "password", value, repeated: false },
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
      await see(saved, "Connected");
      await typed("");
      assert.equal(gateway.key, vendorKeys.first);

      waits = Promise.withResolvers();
      await press(saved, "Replace");
      await typed("");
      await save(vendorKeys.slow);
      const places = [];
      try {
        await until("check of the key", 10000, async () => checks === 2);
        await typed(vendorKeys.slow);
        for (const lock of [backup, links + ".lock", files])
          await run("flock", ["--nonblock", lock, "true"]).catch(() =>
            assert.fail("the vendor's check holds " + lock),
          );
        for (const pid of readdirSync("/proc").filter((name) => /^\d+$/.test(name)))
          for (const name of ["cmdline", "environ"])
            try {
              const text = readFileSync(`/proc/${pid}/${name}`, "utf8");
              if (text.includes(vendorKeys.slow)) places.push(name);
            } catch (error) {
              // The process has ended.
              if (!["ENOENT", "ESRCH"].includes(error.code)) throw error;
            }
      } finally {
        waits.resolve();
      }
      await see(saved, "Connected");
      await typed("");
      assert.equal(gateway.key, vendorKeys.slow);

      await press(saved, "Replace");
      await save(vendorKeys.wrong);
      await see(page.locator("#key-error"), "Key not accepted.");
      await typed(vendorKeys.wrong);

      // Cancel: the row is as it was before Replace, and nothing is sent.
      const sent = [];
      const send = (req) => sent.push(req.method());
      page.on("request", send);
      await field.fill(vendorKeys.down);
      await press(page, "Cancel");
      await see(saved, "Connected");
      await typed("");
      assert.equal(await page.locator("#key-error").textContent(), "");
      assert.equal(await page.evaluate(() => document.activeElement.textContent), "Replace");
      await press(saved, "Replace");
      await typed("");
      page.off("request", send);
      assert.deepEqual([sent, gateway.key], [[], vendorKeys.slow]);

      await save(vendorKeys.down);
      await see(page.locator("#key-error"), failed);
      await typed(vendorKeys.down);
      gateway.policy.limit = 1;
      await save(vendorKeys.first);
      await see(page.locator("#key-error"), "Monthly limit reached");
      await typed(vendorKeys.first);
      assert.equal(gateway.key, vendorKeys.slow);
      await reload();
      await see(saved, "Monthly limit reached");
      gateway.policy.limit = 1e6;
      await reload();
      await see(saved, "Connected");
      assert.equal(
        await saved.locator("[role=alert]").count(),
        0,
        "a refused new key marks the saved one",
      );
      gateway.db.exec(
        "INSERT INTO usage(time,model,purpose,cost,outcome) VALUES('2020','example','chat',0,'key-refused')",
      );
      await reload();
      await see(saved, "Key not accepted.");
      assert.equal(await saved.locator("[role=alert]").count(), 1);
      await typed("");

      await Promise.all(reading);
      assert.ok(fonts.size, "no font");
      for (const path of fonts) seen.push((await site(path)).text);
      assert.ok(seen.length > 10);
      const secrets = Object.values(vendorKeys);
      if (secrets.some((key) => seen.some((text) => text.includes(key)))) places.push("an answer");
      const journal = execFileSync("journalctl", ["-b", "-o", "cat"], { maxBuffer: 2 ** 28 });
      if (secrets.some((key) => journal.includes(key))) places.push("the journal");
      const folders = [
        ..."/etc /run /tmp /var/log /var/tmp".split(" "),
        ...["people", "backup", "staging", "web"].map((name) => "/var/lib/1ma-" + name),
      ];
      for (const folder of folders) assert.ok(existsSync(folder), folder);
      const search = run("grep", [
        ..."-rlF -D skip --exclude=homes.img -f -".split(" "),
        ...folders,
      ]);
      search.child.stdin.end(secrets.join("\n"));
      // 0: found, 1: not found, 2: something could not be read.
      const { code = 0, stdout, stderr } = await search.catch((error) => error);
      places.push(...stdout.split("\n").filter(Boolean));
      const unread = stderr.split("\n").filter(Boolean);
      // A file of a running system can go between the look into a folder and the reading.
      // The handles of network namespaces in /run/netns have nothing to read.
      const known = unread.filter(
        (line) =>
          line.endsWith(": No such file or directory") || line.startsWith("grep: /run/netns/"),
      );
      assert.deepEqual([places, unread], [[], known]);
      assert.ok([0, 1].includes(code) || (code === 2 && known.length), "no search: " + code);
    },
  );

  await proof("a key checked for one administrator is not saved after the next one's", async () => {
    const olga = colleague();
    const old = cookieOf(await administrator());
    waits = Promise.withResolvers();
    checks = 0;
    const late = ask(old, { verb: "key", key: vendorKeys.slow });
    try {
      await until("check of the key", 10000, async () => checks === 1);
      await people({ verb: "admin", clear: true, slug: olga });
      const { invite } = await people({ verb: "admin", user: 2 });
      const next = await people({ verb: "redeem", invite });
      assert.equal(next.slug, olga);
      const saved = await ask(cookieOf(next.session), { verb: "key", key: vendorKeys.first });
      assert.deepEqual(saved, {});
    } finally {
      waits.resolve();
    }
    assert.deepEqual(await late, { error: "Denied" });
    assert.equal(gateway.key, vendorKeys.first);
    await people({ verb: "admin", clear: true, slug: boss });
    assert.ok(await administrator());
  });

  await proof("a new link ends the earlier one, and for the administrator Team too", async () => {
    const olga = colleague();
    const { invite } = await people({ verb: "link", slug: olga, session: await administrator() });
    const cookie = await inside(await open(invite), olga);
    const page = await team();
    await renew(page, "Olga");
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

  await proof("nobody is signed out without the question, however old the list is", async () => {
    const olga = colleague();
    const { invite } = await people({ verb: "link", slug: olga, session: await administrator() });
    const [page, other] = [await team(), await team()];
    await see(row(page, "Olga"), "Invited");
    let cookie = await inside(await open(invite), olga);
    await renew(page, "Olga");
    assert.ok(await allowed(olga, cookie), "signed out before the question");
    assert.equal(await row(page, "Olga").getByText("Invited").count(), 0);
    await press(dialogOf(page), "New link");
    await shown(page, "Olga");
    assert.ok(!(await allowed(olga, cookie)), "the old sign-in lives");
    await press(dialogOf(page), "Done");
    // Somebody who was removed comes back while another tab still shows the removal.
    await people({ verb: "remove", slug: olga, session });
    await Promise.all([page.reload(), other.reload()]);
    await press(row(other, "Olga"), "New link");
    cookie = await inside(await open(await shown(other, "Olga")), olga);
    await see(row(page, "Olga"), "Removed. Erased in 30 days");
    await renew(page, "Olga");
    assert.ok(await allowed(olga, cookie), "signed out before the question");
  });

  await proof("a new link that waited is only for the person as listed", async () => {
    const olga = colleague();
    const { invite } = await people({ verb: "link", slug: olga, session: await administrator() });
    const [page, other] = [await team(), await team()];
    async function overtaken(scope) {
      const release = await hold(links + ".lock");
      try {
        await press(scope, "New link");
        await waiting(1);
        await other.reload();
        await press(row(other, "Olga"), "Remove");
        await press(dialogOf(other), "Remove");
        await see(row(other, "Olga"), "Removed. Erased in 30 days");
      } finally {
        await release();
      }
      await see(row(page, "Olga"), "Removed. Erased in 30 days");
      await see(row(page, "Olga"), failed);
      await gone(page);
      await idle();
      assert.deepEqual([entries()[olga].state, holds(olga)], ["removed", false]);
    }
    await see(row(page, "Olga"), "Invited");
    await overtaken(row(page, "Olga"));
    await refused(invite);
    // Only the removed row brings them back.
    await press(row(page, "Olga"), "New link");
    await inside(await open(await shown(page, "Olga")), olga);
    await press(dialogOf(page), "Done");
    await page.reload();
    await renew(page, "Olga");
    await overtaken(dialogOf(page));
  });

  await proof("a request whose sender has gone while it waited is not carried out", async () => {
    const olga = colleague();
    const { invite: link } = await people({
      verb: "link",
      slug: olga,
      session: await administrator(),
    });
    const theirs = await open(link, { press: false });
    const [inviting, renewing] = [await team(), await team()];
    await renew(renewing, "Boss");
    const name = guest();
    // Each page is closed while its request waits.
    async function leave(...tabs) {
      const release = await hold(links + ".lock");
      try {
        for (const [n, [, send]] of tabs.entries()) {
          await send();
          await waiting(n + 1);
        }
        for (const [page] of tabs) await page.context().close();
        return await waiting(0).then(
          () => true,
          () => false,
        );
      } finally {
        await release();
        await idle();
      }
    }
    const free = [
      await leave([theirs, () => press(theirs, "Open")], [inviting, () => invite(inviting, name)]),
      await leave([renewing, () => press(dialogOf(renewing), "New link")]),
    ];
    const names = Object.values(entries()).filter((person) => person.name === name);
    const list = await ask(cookieOf(session), { verb: "list" });
    assert.deepEqual(
      { free, link: holds(olga), invited: names.length, session: list.error ?? "good" },
      { free: [true, true], link: true, invited: 0, session: "good" },
    );
    await inside(await open(link), olga);
    const page = await team();
    await invite(page, name);
    await shown(page, name);
    await press(dialogOf(page), "Done");
    await row(page, name).first().waitFor();
    assert.equal(await row(page, name).count(), 1);
    await people({ verb: "remove", slug: named(name), session });
  });

  await proof("a connection that is lost without a word ends the wait too", async () => {
    const olga = colleague();
    const { invite } = await people({ verb: "link", slug: olga, session: await administrator() });
    const page = await open(invite, { press: false });
    const release = await hold(links + ".lock");
    try {
      await press(page, "Open");
      await waiting(1);
      const chain = 'chain input { type filter hook input priority 0; iifname "browser" drop; }';
      execFileSync("nft", [`table inet drill { ${chain}; }`]);
      // After 95 seconds the wait would end by itself.
      await waiting(0, 80000);
    } finally {
      await run("nft", ["delete table inet drill"]).catch(() => {});
      await release();
    }
    assert.ok(holds(olga), "the link is used up");
    await page.context().close();
    await inside(await open(invite), olga);
  });

  await proof("what has been done is shown, whatever the page did meanwhile", async () => {
    const olga = colleague();
    await people({ verb: "link", slug: olga, session: await administrator() });
    const page = await team();
    const asked = [];
    page.on("request", (req) => req.method() === "POST" && asked.push(req.postDataJSON().verb));
    // A press that does not wait for the button, as a finger does not.
    const now = (target) => target.evaluate((node) => node.click());
    const linkOf = (name) => row(page, name).getByRole("button", { name: "New link", exact: true });

    // While the list is read after Done, nothing starts.
    await press(row(page, "Olga"), "New link");
    await shown(page, "Olga");
    let list = await gate(page, "list");
    await press(dialogOf(page), "Done");
    await list.arrived;
    asked.length = 0;
    await now(linkOf("Olga"));
    await page.waitForTimeout(500);
    assert.deepEqual(asked, []);
    list.open();
    await press(row(page, "Olga"), "New link");
    await shown(page, "Olga");
    await press(dialogOf(page), "Done");
    await until("list", 10000, async () => !(await linkOf("Olga").isDisabled()));
    assert.equal(await dialogOf(page).count(), 0, "the link comes twice");

    // Escape closes a question.
    await press(row(page, "Boss"), "New link");
    await see(dialogOf(page), "New link for Boss?");
    await page.keyboard.press("Escape");
    await gone(page);

    // Escape closes a dialog the second time, even while its operation runs.
    await press(row(page, "Olga"), "New link");
    await inside(await open(await shown(page, "Olga")), olga);
    await press(dialogOf(page), "Done");
    await page.reload();
    for (const [verb, start] of [
      ["link", () => renew(page, "Olga")],
      ["remove", () => press(row(page, "Olga"), "Remove")],
    ]) {
      const running = await gate(page, verb);
      await start();
      await press(dialogOf(page), verb === "link" ? "New link" : "Remove");
      await running.arrived;
      for (let n = 0; n < 2; n++) await page.keyboard.press("Escape");
      await gone(page);
      running.open();
      if (verb === "remove") {
        await see(row(page, "Olga"), "Removed. Erased in 30 days");
        continue;
      }
      const link = await shown(page, "Olga");
      // The event of that closing may come only now. It is not about the open dialog.
      await dialogOf(page).evaluate((node) => node.dispatchEvent(new Event("close")));
      assert.equal(await shown(page, "Olga"), link);
      await dialogOf(page).getByRole("button", { name: "Done", exact: true }).waitFor();
      asked.length = 0;
      await page.keyboard.press("Escape");
      await gone(page);
      await until("list", 10000, async () => !(await linkOf("Olga").isDisabled()));
      assert.deepEqual(asked, ["list"], "Escape is not Done");
    }
    assert.equal(await dialogOf(page).count(), 0);

    // The list after Done is refused: an Invite pressed meanwhile has not begun.
    await press(row(page, "Olga"), "New link");
    await shown(page, "Olga");
    assert.ok((await drawn(page)).every(Boolean));
    list = await gate(page, "list");
    await press(dialogOf(page), "Done");
    await list.arrived;
    asked.length = 0;
    await page.locator("#name").evaluate((node) => (node.value = "Example"));
    await now(page.getByRole("button", { name: "Invite", exact: true }));
    await page.waitForTimeout(500);
    list.refuse();
    await see(page, failed);
    assert.deepEqual([asked, await drawn(page)], [[], [0, 0]]);
  });

  await proof("a list that cannot be read again is not shown", async () => {
    const olga = colleague();
    await people({ verb: "link", slug: olga, session: await administrator() });
    const remove = async (page) => {
      await press(row(page, "Olga"), "Remove");
      await press(dialogOf(page), "Remove");
    };
    const updating = async (page) => {
      await see(page, "1ma is updating");
      await see(page, "Try again in a few minutes.");
      assert.deepEqual(await drawn(page), [0, 0]);
    };
    delete gateway.key;
    const [removing, saving, failing] = [await team(), await team(), await team()];
    for (const page of [removing, saving, failing]) {
      await row(page, "Olga").waitFor();
      assert.ok((await drawn(page)).every(Boolean));
    }
    const release = await hold(backup);
    try {
      await remove(removing);
      await updating(removing);
      assert.equal(entries()[olga].state, "removed");
      await saving.getByLabel("Example API key", { exact: true }).fill(vendorKeys.first);
      await press(saving, "Save");
      await updating(saving);
      assert.equal(gateway.key, vendorKeys.first);
    } finally {
      await release();
    }
    await failing.route("**/team", (route) =>
      route.request().postDataJSON()?.verb === "list" ? route.abort() : route.continue(),
    );
    await remove(failing);
    await see(failing, failed);
    assert.deepEqual(await drawn(failing), [0, 0]);
  });

  await proof("a link opens while somebody else is being invited", async () => {
    const olga = colleague();
    const { invite: link } = await people({
      verb: "link",
      slug: olga,
      session: await administrator(),
    });
    const theirs = await open(link, { press: false });
    const page = await team();
    const name = guest();
    await invite(page, name);
    await until("invitation", 10000, async () => named(name));
    await press(theirs, "Open");
    await inside(theirs, olga);
    await shown(page, name);
    await people({ verb: "remove", slug: named(name), session });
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
        { verb: "link", slug: olga, standing: "invited" },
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
    // The same page tries again, from either card.
    let release = await hold(backup);
    try {
      await press(page, "Open");
      await see(page, "1ma is updating");
      await see(page, "Try again in a few minutes.");
      // A link that is no good looks the same as ever.
      await refused(token());
    } finally {
      await release();
    }
    await page.route("**/join", (route) => route.abort(), { times: 1 });
    await press(page, "Open");
    await see(page.locator("#error"), failed);
    release = await hold(links + ".lock");
    try {
      await press(page, "Open");
      await page.locator("#card[aria-busy=true] #open:disabled [data-motion=spin]").waitFor();
      assert.ok(await page.locator("#error").isHidden());
    } finally {
      await release();
    }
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
      await invite(page, "Peter");
      await see(page.locator("#invite-error"), "Team is full.");
    } finally {
      writeFileSync(registry, good);
    }
    systemctl("is-enabled", "1ma-entry.socket");
    const { invite: link } = await people({ verb: "link", slug, session });
    const process = () => systemctl("show", "-p", "MainPID", "--value", "1ma-entry.service");
    const crashed = process();
    systemctl("kill", "-s", "KILL", "1ma-entry.service");
    // The first request after the crash already gets its answer.
    assert.equal((await site("/join")).status, 200);
    assert.notEqual(process(), crashed);
    await page.reload();
    await row(page, "Olga").waitFor();
    await inside(await open(link), slug);
  });

  await proof("an answer that is lost in a crash: a new link lets the person in", async () => {
    const olga = colleague();
    // The helper has the request and waits for its turn, the entry stops, the helper
    // finishes, the entry is killed. systemd starts it for the next request.
    async function lose(page, ask, finished) {
      const release = await hold(links + ".lock");
      try {
        await ask();
        await waiting(1);
        systemctl("kill", "-s", "STOP", "1ma-entry.service");
      } finally {
        await release();
      }
      await until("end of the operation", 150000, async () => finished());
      await idle();
      systemctl("kill", "-s", "KILL", "1ma-entry.service");
      await see(page, failed);
    }
    const { invite: link } = await people({
      verb: "link",
      slug: olga,
      session: await administrator(),
    });
    const joining = async (invite, who) => {
      const page = await open(invite, { press: false });
      await lose(
        page,
        () => press(page, "Open"),
        () => !holds(who),
      );
      await refused(invite);
    };
    await joining(link, olga);
    const page = await team();
    const listed = Object.values(entries()).filter(({ name }) => name);
    assert.equal(await page.locator("#people [role=listitem]").count(), listed.length);
    assert.equal(await row(page, "Olga").getByText("Invited").count(), 0);
    await renew(page, "Olga");
    await press(dialogOf(page), "New link");
    await inside(await open(await shown(page, "Olga")), olga);
    await press(dialogOf(page), "Done");

    const name = guest();
    await lose(
      page,
      () => invite(page, name),
      () => holds(named(name)),
    );
    await see(row(page, name), "Invited");
    await press(row(page, name), "New link");
    await inside(await open(await shown(page, name)), named(name));
    await people({ verb: "remove", slug: named(name), session });

    const own = () => people({ verb: "admin", user: 1 });
    await joining((await own()).invite, boss);
    const again = await open((await own()).invite);
    await again.waitForURL(origin + "/team", { timeout: 60000 });
    [{ value: session }] = await again.context().cookies(origin);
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
      "Access ends now. Chats and files are erased in 30 days. Files in the company folder stay. In Telegram, remove Olga with /people.",
    );
    await press(dialogOf(page), "Remove");
    await see(row(page, "Olga"), "Removed. Erased in 30 days");
    await gone(page);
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

  await proof("the pages' files pass the entrance, on a removed person's address too", async () => {
    const olga = colleague();
    assert.equal(entries()[olga].state, "removed");
    const theirs = (path, options) => door(olga, path, options);
    const { text } = await site("/team");
    const [style, script] = ["css", "js"].map(
      (end) => new RegExp(`"(/_pages/[^"/]+[.]${end})"`).exec(text)[1],
    );
    const [font] = /\/_pages\/[^")]+[.]woff2/.exec((await site(style)).text);
    const headers = { "accept-encoding": "br" };
    for (const from of [site, theirs]) {
      for (const [path, type, coding] of [
        [style, "text/css; charset=utf-8", "br"],
        [script, "text/javascript; charset=utf-8", "br"],
        [font, "font/woff2", undefined],
      ]) {
        const res = await from(path, { headers });
        assert.deepEqual(
          [res.status, ...["type", "encoding"].map((name) => res.headers["content-" + name])],
          [200, type, coding],
          path,
        );
        assert.equal(res.headers["cache-control"], "public, max-age=31536000, immutable");
      }
      for (const path of ["/_pages/", "/_pages/another.js", script + "/more"])
        assert.equal((await from(path)).status, 404, path);
    }
    for (const path of ["/", "/ended", "/_pages", "/api/v1/threads", "/team/more"])
      assert.equal((await site(path)).status, 404, path);
    for (const path of ["/join", "/team", "/api/v1/threads"]) {
      const page = await (await newProfile()).newPage();
      const files = [];
      page.on("response", (res) => files.push([new URL(res.url()).pathname, res.status()]));
      await page.goto(addressOf(olga) + path);
      await see(page, "Your access has ended");
      await page.evaluate(() => document.fonts.ready);
      assert.deepEqual(files.slice(0, 2), [
        [path, 403],
        [style, 200],
      ]);
      const fonts = files.slice(2);
      assert.ok(fonts.length, "no font");
      for (const [name, status] of fonts) {
        assert.match(name, /^\/_pages\/.+[.]woff2$/);
        assert.equal(status, 200, name);
      }
      await page.context().close();
    }
  });

  const web = `file://${root}/cloud/web/`;
  await proof("every screen, in three sizes, light and dark", () =>
    screens(browser, web, process.env.RUNNER_TEMP + "/screens"),
  );

  await proof("what closes a dialog, and what is left of it", () => dialogs(browser, web));
}
