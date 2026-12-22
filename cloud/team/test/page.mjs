// Run by drill.sh as the first employee: the page and the command in a real 1ma, in a browser,
// against the real service. The second employee acts through sudo.
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { createHash, randomBytes } from "node:crypto";
import { mkdirSync, mkdtempSync, readFileSync, truncateSync, writeFileSync } from "node:fs";
import { request } from "node:http";
import { tmpdir } from "node:os";
import path from "node:path";
import { Server } from "../../../core/e2e/lib/servers.mjs";

const { chromium } = await import(path.resolve("playwright/node_modules/playwright/index.mjs"));
const root = mkdtempSync(path.join(tmpdir(), "page-"));
const company = "/srv/company/files/";
const FILE = "/api/v1/plugins/1ma-team/http/file";
const UNAVAILABLE = "Company files are unavailable. Try again later.";
const server = new Server({
  name: "anna",
  port: 39886,
  daemonPort: 39896,
  root,
  packageDir: path.resolve("package"),
});

const proof = async (name, work) => {
  const started = Date.now();
  await work();
  console.log("ok", name, Date.now() - started, "ms");
};
function boris(method, call, query, body = "") {
  const argv = [
    "-u",
    "boris",
    "python3",
    "-I",
    "cloud/team/test/drill.py",
    "call",
    method,
    call,
    JSON.stringify(query),
  ];
  const [, answer] = execFileSync("sudo", argv, { input: body, encoding: "utf8" }).split(/\n(.*)/s);
  return JSON.parse(answer);
}
const listed = () => boris("GET", "/list", {}).items;
const versionOf = (name) => listed().find((row) => row.name === name).version;
/** Files to choose from, as on the person's computer. */
function local(files) {
  const folder = mkdtempSync(path.join(root, "local-"));
  return Object.entries(files).map(([name, text]) => {
    const file = path.join(folder, name);
    mkdirSync(path.dirname(file), { recursive: true });
    writeFileSync(file, text);
    return file;
  });
}

async function visit(browser, { width, theme }) {
  const phone = width < 600;
  const context = await browser.newContext({
    viewport: { width, height: phone ? 812 : 800 },
    colorScheme: theme,
    hasTouch: phone,
    isMobile: phone,
  });
  const page = await context.newPage();
  page.setDefaultTimeout(15000);
  const problems = [];
  page.on("pageerror", (error) => problems.push(error.message));
  const shot = (name) =>
    page.screenshot({ path: `${process.env.SCREENS}/${name}-${width}-${theme}.png` });
  const text = (value) => page.getByText(value, { exact: true });
  // Not any list item: a toast is one too.
  const rows = page.locator("ul.divide-y > li");
  const row = (name) => rows.filter({ hasText: name });
  const dialog = page.getByRole("dialog");
  const button = (name) => page.getByRole("button", { name, exact: true });
  const choose = async (files) => {
    const chooser = page.waitForEvent("filechooser");
    await button("Upload").click();
    if (!phone) await page.getByRole("menuitem", { name: "Files" }).click();
    await (await chooser).setFiles(files);
  };
  const menu = async (name, item) => {
    await button(`More: ${name}`).click();
    await page.getByRole("menuitem", { name: item }).click();
  };
  /** Chooses files that stay out, reads the reasons, closes. */
  const refused = async (files, reasons) => {
    await choose(files);
    await dialog.getByText("Some files were not added").waitFor();
    assert.deepEqual(
      await dialog
        .getByRole("listitem")
        .allInnerTexts()
        .then((all) => all.map((one) => one.split(/\n+/))),
      reasons,
    );
  };
  const close = async () => {
    await dialog.getByRole("button", { name: "Close" }).last().click();
    await dialog.waitFor({ state: "hidden" });
  };

  await page.goto(server.url + "/plugins/1ma-team/files");
  const skip = page.getByRole("button", { name: "Skip setup" });
  await skip.or(text("No files yet")).first().waitFor();
  if (await skip.isVisible()) {
    await skip.click();
    await page.goto(server.url + "/plugins/1ma-team/files");
  }
  await proof(`${width}: an empty folder`, async () => {
    await text("No files yet").waitFor();
    await text("Everyone").waitFor();
    await shot("empty");
  });

  await proof(`${width}: several files, one of them refused`, async () => {
    await refused(
      local({ "notes.txt": "one", "Price list.pdf": "x".repeat(296000), "setup.exe": "MZ" }),
      [["setup.exe", "This type of file can't be added."]],
    );
    await shot("not-added");
    await close();
    await row("Price list.pdf")
      .getByText(/^Anna, /)
      .waitFor();
    assert.equal(await row("Price list.pdf").getByText("290 KB").isVisible(), !phone);
    assert.equal(readFileSync(company + "notes.txt", "utf8"), "one");
  });

  await proof(`${width}: a new folder and files in it`, async () => {
    await button("New folder").click();
    const name = dialog.getByPlaceholder("Name");
    for (const [wrong, why] of [
      ["Knowledge", "This name can't be used."],
      ["Notes.TXT", "This name is already used."],
    ]) {
      await name.fill(wrong);
      await dialog.getByRole("button", { name: "Create" }).click();
      await dialog.getByText(why).waitFor();
    }
    await shot("new-folder");
    await name.fill("Client docs");
    await dialog.getByRole("button", { name: "Create" }).click();
    await row("Client docs").click();
    await text("No files yet").waitFor();
    assert.equal(await button("New folder").count(), 0);
    await choose(local({ "plan.txt": "plan" }));
    await row("plan.txt").waitFor();
    await shot("folder");
    await page
      .getByRole("navigation")
      .getByRole("button", { name: "Company files" })
      .last()
      .click();
    await row("notes.txt").waitFor();
    assert.equal(readFileSync(company + "Client docs/plan.txt", "utf8"), "plan");
  });

  if (!phone)
    await proof(`${width}: a whole folder, without a word about system files`, async () => {
      const [file] = local({
        "Photos/a.txt": "a",
        "Photos/2026/b.txt": "b",
        "Photos/.DS_Store": "x",
      });
      await page.locator("[data-picker=folder]").setInputFiles(path.dirname(file));
      await row("Photos").waitFor();
      await text("Uploaded").first().waitFor();
      assert.equal(await dialog.count(), 0);
      assert.equal(readFileSync(company + "Photos/2026/b.txt", "utf8"), "b");
      assert.deepEqual(
        boris("GET", "/list", { path: "Photos" }).items.map(({ name }) => name),
        ["2026", "a.txt"],
      );
      const before = readFileSync(company + "Photos/a.txt", "utf8");
      await page.locator("[data-picker=folder]").setInputFiles(path.dirname(file));
      await dialog.getByRole("heading", { name: "Replace 2 files?" }).waitFor();
      await shot("replace-many");
      await dialog.getByRole("button", { name: "Cancel" }).click();
      assert.equal(readFileSync(company + "Photos/a.txt", "utf8"), before);
    });

  await proof(`${width}: replace only what the person has seen`, async () => {
    boris("PUT", "/file", { path: "notes.txt", from: versionOf("notes.txt") }, "of Boris");
    await page.evaluate(() => window.dispatchEvent(new Event("focus")));
    await row("notes.txt")
      .getByText(/^Boris, /)
      .waitFor();
    const mine = local({ "notes.txt": "of Anna" });
    await choose(mine);
    await dialog.getByText("Replace “notes.txt”?").first().waitFor();
    await dialog.getByText(/^Last saved by Boris, /).waitFor();
    await shot("replace");
    await dialog.getByRole("button", { name: "Cancel" }).click();
    await dialog.waitFor({ state: "hidden" });
    assert.equal(readFileSync(company + "notes.txt", "utf8"), "of Boris");
    await choose(mine);
    await dialog.getByText(/^Last saved by Boris, /).waitFor();
    // Saved once more while the question is open: the answer was about another version.
    boris("PUT", "/file", { path: "notes.txt", from: versionOf("notes.txt") }, "of Boris again");
    await dialog.getByRole("button", { name: "Replace" }).click();
    await page.waitForTimeout(1500);
    await dialog.getByText("Replace “notes.txt”?").first().waitFor();
    assert.equal(readFileSync(company + "notes.txt", "utf8"), "of Boris again");
    await dialog.getByRole("button", { name: "Replace" }).click();
    await row("notes.txt")
      .getByText(/^Anna, /)
      .waitFor();
    assert.equal(readFileSync(company + "notes.txt", "utf8"), "of Anna");
  });

  await proof(`${width}: search by name`, async () => {
    await page.getByPlaceholder("Search").last().fill("PRICE");
    await row("notes.txt").waitFor({ state: "hidden" });
    assert.equal(await rows.count(), 1);
    await page.getByPlaceholder("Search").last().fill("zzz");
    await text("Nothing found").waitFor();
    await shot("nothing-found");
    await page.getByPlaceholder("Search").last().fill("");
    await row("notes.txt").waitFor();
    await shot("list");
  });

  await proof(`${width}: download, always as a file to save`, async () => {
    const download = page.waitForEvent("download");
    await menu("notes.txt", "Download");
    const file = await download;
    assert.equal(file.suggestedFilename(), "notes.txt");
    assert.equal(readFileSync(await file.path(), "utf8"), "of Anna");
  });

  await proof(`${width}: delete`, async () => {
    await button("More: notes.txt").click();
    await shot("menu");
    await page.getByRole("menuitem", { name: "Delete" }).click();
    await text("notes.txt moved to Trash").waitFor();
    await shot("trashed");
    await row("notes.txt").waitFor({ state: "hidden" });
    await button("More: Client docs").click();
    assert.deepEqual(await page.getByRole("menuitem").allInnerTexts(), ["Delete"]);
    await page.getByRole("menuitem").click();
    await text("Client docs moved to Trash").waitFor();
    assert.ok(!listed().some(({ name }) => ["notes.txt", "Client docs"].includes(name)));
  });

  await proof(`${width}: every reason to stay out`, async () => {
    const files = local({
      "AGENTS.md": "x",
      "old.zip": "x",
      "run.ps1": "x",
      "long.bin": "",
      "good.txt": "x",
    });
    truncateSync(files[3], 101 * 1024 * 1024);
    await refused(files, [
      ["AGENTS.md", "This type of file can't be added."],
      ["old.zip", "Unpack it first."],
      ["run.ps1", "This type of file can't be added."],
      ["long.bin", "Files can be up to 100 MB."],
    ]);
    await shot("reasons");
    await close();
    await row("good.txt").waitFor();
    // The two that cannot be had here for the asking.
    await page.route("**" + FILE + "?*", (route) =>
      route.fulfill({ status: 409, json: { code: "full" } }),
    );
    await refused(local({ "more.txt": "x" }), [["more.txt", "The company folder is full."]]);
    await close();
    await page.unroute("**" + FILE + "?*");
    await page.route("**" + FILE + "?*", (route) => route.abort());
    await refused(local({ "more.txt": "x", "most.txt": "x" }), [
      ["more.txt", UNAVAILABLE],
      ["most.txt", UNAVAILABLE],
    ]);
    await close();
    await page.unroute("**" + FILE + "?*");
  });

  assert.deepEqual(problems, []);
  for (const { name } of listed()) boris("DELETE", "/item", { path: name });
  return { context, page };
}

/** A request from outside the browser, with headers a browser would not let a page set. */
const put = (query, headers, body) =>
  new Promise((resolve, reject) => {
    const call = request(`${server.url}${FILE}?${query}`, { method: "PUT", headers }, (reply) => {
      reply.resume();
      resolve(reply.statusCode);
    });
    call.on("error", reject);
    call.end(body);
  });

server.start();
let browser;
try {
  await server.waitReady();
  await proof("the plugin is built and installed", async () =>
    console.log(server.installPlugin(path.resolve("plugins/1ma-team"))),
  );
  browser = await chromium.launch();
  const wide = await visit(browser, { width: 1280, theme: "light" });

  await proof("100 MB that are no JSON go up and down unchanged", async () => {
    // In the page itself, as its upload does it: bb must neither read nor limit the body.
    const bytes = randomBytes(100 * 1024 * 1024);
    writeFileSync(path.join(root, "random.bin"), bytes);
    await wide.page.locator("[data-picker=files]").setInputFiles(path.join(root, "random.bin"));
    await wide.page
      .locator("ul.divide-y > li", { hasText: "random.bin" })
      .waitFor({ timeout: 60000 });
    const sha256 = (data) => createHash("sha256").update(data).digest("hex");
    assert.equal(sha256(readFileSync(company + "random.bin")), sha256(bytes));
    const reply = await fetch(`${server.url}${FILE}?path=random.bin`);
    assert.match(reply.headers.get("content-disposition"), /^attachment;/);
    assert.equal(sha256(Buffer.from(await reply.arrayBuffer())), sha256(bytes));
  });
  await proof("no other site can upload", async () => {
    assert.equal(await put("path=x.txt", { "content-type": "text/plain" }, "x"), 415);
    const foreign = { "content-type": "application/json", origin: "https://other.example" };
    assert.equal(await put("path=x.txt", foreign, "x"), 403);
    assert.ok(!listed().some(({ name }) => name === "x.txt"));
  });
  await wide.context.close();
  boris("DELETE", "/item", { path: "random.bin" });

  await proof("the agents' command", async () => {
    const cwd = mkdtempSync(path.join(root, "agent-"));
    const files = (...argv) => server.bb(["files", ...argv], { cwd });
    const copy = path.join(cwd, "plan.txt");
    boris("PUT", "/file", { path: "plan.txt" }, "of Boris");
    const [, version] = files("get", "/company/plan.txt").match(/Version (\S+)/);
    assert.equal(readFileSync(copy, "utf8"), "of Boris");
    writeFileSync(copy, "of Anna's agent");
    assert.throws(() => files("put", "plan.txt", "plan.txt"), /get it first/);
    files("put", "plan.txt", "plan.txt", "--from", version);
    assert.equal(readFileSync(company + "plan.txt", "utf8"), "of Anna's agent");
    assert.equal(listed()[0].who, "Anna");
    assert.throws(
      () => files("put", "plan.txt", "plan.txt", "--from", version),
      /Nothing was saved/,
    );
    files("rm", "/company/plan.txt");
    assert.deepEqual(listed(), []);
  });

  await (await visit(browser, { width: 375, theme: "dark" })).context.close();
} catch (error) {
  for (const context of browser?.contexts() ?? [])
    for (const page of context.pages())
      await page.screenshot({ path: `${process.env.SCREENS}/failed.png` });
  console.log(readFileSync(server.logFile, "utf8").split("\n").slice(-60).join("\n"));
  throw error;
} finally {
  await browser?.close();
  await server.stop();
}
