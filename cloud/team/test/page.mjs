// Run by drill.sh as the first employee: the page and the command in a real 1ma, in a browser,
// against the real service. The second employee acts through sudo.
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { createHash, randomBytes } from "node:crypto";
import {
  mkdirSync,
  mkdtempSync,
  readFileSync,
  statSync,
  truncateSync,
  writeFileSync,
} from "node:fs";
import { request } from "node:http";
import { tmpdir } from "node:os";
import path from "node:path";
import { Server } from "../../../core/e2e/lib/servers.mjs";

const { chromium } = await import(path.resolve("playwright/node_modules/playwright/index.mjs"));
const root = mkdtempSync(path.join(tmpdir(), "page-"));
const company = "/srv/company/files/";
const PAGE = "/plugins/1ma-team/files";
const FILE = "/api/v1/plugins/1ma-team/http/file";
const UNAVAILABLE = "Company files are unavailable. Try again later.";
const server = new Server({
  name: "anna",
  port: 39886,
  daemonPort: 39896,
  root,
  packageDir: path.resolve("package"),
});

const failed = [];
/** A failed step is named at once and the next one runs: one run on GitHub shows everything. */
const proof = async (name, work, page) => {
  const started = Date.now();
  try {
    await work();
    console.log("ok", name, Date.now() - started, "ms");
  } catch (error) {
    failed.push(name);
    console.log("FAILED", name, error);
    if (!page) return;
    const picture = `${process.env.SCREENS}/failed-${failed.length}.png`;
    await page.screenshot({ path: picture }).catch(console.log);
    await page.unrouteAll();
    await page.goto(server.url + PAGE);
  }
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

const madeUp = (name) => readFileSync(path.resolve("made-up", name));
/** A PDF with a text, made longer the way PDFs grow: its end is written once more. */
function priceList(size) {
  const pdf = madeUp("Invoices/Green Hill Dairy 1.pdf");
  const end = pdf.subarray(pdf.lastIndexOf("startxref"));
  return Buffer.concat([pdf, Buffer.alloc(size - pdf.length - end.length, "\n"), end]);
}

async function visit(browser, { width }) {
  const phone = width < 600;
  const context = await browser.newContext({
    viewport: { width, height: phone ? 812 : 800 },
    hasTouch: phone,
    isMobile: phone,
  });
  const page = await context.newPage();
  page.setDefaultTimeout(15000);
  const problems = [];
  page.on("pageerror", (error) => problems.push(error.message));
  const shot = async (name) => {
    for (const colorScheme of ["dark", "light"]) {
      await page.emulateMedia({ colorScheme });
      await page.waitForTimeout(100);
      const file = `${process.env.SCREENS}/${name}-${width}-${colorScheme}.png`;
      await page.screenshot({ path: file, animations: "disabled" });
    }
  };
  /** The open folder's name in the title bar, all of it. */
  const titled = async (name) => {
    const title = page.getByRole("heading", { name, exact: true });
    await title.waitFor();
    assert.ok(await title.evaluate((one) => one.scrollWidth <= one.clientWidth), `${name} is cut`);
  };
  const text = (value) => page.getByText(value, { exact: true });
  const rows = page.locator("[data-resource-row]");
  const row = (name) => rows.filter({ hasText: name });
  const dialog = page.getByRole("dialog");
  const button = (name) => page.getByRole("button", { name, exact: true });
  const choose = async (files, item = "Files") => {
    const open = async () => {
      await button("Upload").click();
      if (!phone) await page.getByRole("menuitem", { name: item }).click();
    };
    const [chooser] = await Promise.all([page.waitForEvent("filechooser"), open()]);
    await chooser.setFiles(files);
  };
  /** A phone cannot choose a folder, a narrow window on a computer can. */
  const chooseFolder = (folder) =>
    phone ? page.locator("[data-picker=folder]").setInputFiles(folder) : choose(folder, "Folder");
  /** The files a dialog names: every letter lies in its row, nothing overflows sideways. */
  const named = async () => {
    const names = dialog.getByRole("listitem").locator(".break-words");
    for (const name of await names.all())
      assert.ok(
        await name.evaluate((one) => {
          const text = document.createRange();
          text.selectNodeContents(one);
          const row = one.closest("[role=listitem]").getBoundingClientRect();
          return [...text.getClientRects()].every(
            ({ left, right, top, bottom }) =>
              left >= row.left && right <= row.right && top >= row.top && bottom <= row.bottom,
          );
        }),
        `${await name.textContent()} is cut`,
      );
    for (const box of [dialog, dialog.getByRole("list")])
      assert.ok(await box.evaluate((one) => one.scrollWidth <= one.clientWidth));
    return (await names.allTextContents()).toSorted();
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
  /** On a phone the "…" menu is a sheet with a name of its own. */
  const sheet = async (name) => {
    if (phone) await page.getByRole("dialog", { name: `More: ${name}`, exact: true }).waitFor();
  };
  const close = async () => {
    await dialog.getByRole("button", { name: "Close" }).last().click();
    await dialog.waitFor({ state: "hidden" });
  };

  const step = (name, work) => proof(`${width}: ${name}`, work, page);

  await page.goto(server.url + PAGE);
  await step("an empty folder", async () => {
    await text("No files yet").waitFor();
    await text("Everyone").waitFor();
    await titled("Company files");
    await shot("empty");
  });

  await step("several files, one of them refused", async () => {
    await refused(
      local({ "notes.txt": "one", "Price list.pdf": priceList(296000), "setup.exe": "MZ" }),
      [["setup.exe", "This type of file can't be added."]],
    );
    await shot("not-added");
    await close();
    await row("Price list.pdf")
      .getByText(/^Anna, /)
      .waitFor();
    await row("Price list.pdf").getByText("290 KB").waitFor();
    assert.equal(readFileSync(company + "notes.txt", "utf8"), "one");
  });

  await step("a document without readable text", async () => {
    await choose(local({ "Receipt.pdf": madeUp("Сложное/Чек.pdf") }));
    // Nobody touches the page: it looks again by itself.
    const line = row("Receipt.pdf").getByText("Text not readable", { exact: true });
    await line.waitFor();
    assert.ok(await line.evaluate((one) => one.scrollWidth <= one.clientWidth), "it is cut");
    while (listed().some((one) => one.text === "waiting")) await page.waitForTimeout(500);
    await page.reload();
    await row("Receipt.pdf").waitFor();
    assert.equal(await text("Text not readable").count(), 1);
    await shot("not-readable");
    boris("DELETE", "/item", { path: "Receipt.pdf" });
  });

  await step("a new folder and files in it", async () => {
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
    await button("New folder").click();
    await name.fill("Drafts");
    await dialog.getByRole("button", { name: "Create" }).click();
    await row("Drafts").waitFor();
    assert.ok(statSync(company + "Client docs/Drafts").isDirectory());
    await choose(local({ "plan.txt": "plan" }));
    await row("plan.txt").waitFor();
    await titled("Client docs");
    await shot("folder");
    // The sidebar has a "Company files" too.
    const back = page
      .getByRole("navigation")
      .filter({ has: page.getByRole("heading", { name: "Client docs" }) })
      .getByRole("button", { name: "Company files" });
    assert.equal((await button("More: plan.txt").boundingBox()).height, 28);
    assert.equal((await back.boundingBox()).height, phone ? 36 : 28);
    await back.click();
    await row("notes.txt").waitFor();
    assert.equal(readFileSync(company + "Client docs/plan.txt", "utf8"), "plan");
  });

  await step("a whole folder, without a word about system files", async () => {
    // Takes the messages of the steps before away.
    await page.reload();
    await row("notes.txt").waitFor();
    if (!phone) {
      await button("Upload").click();
      await page.getByRole("menuitem").first().waitFor();
      assert.deepEqual(await page.getByRole("menuitem").allInnerTexts(), ["Files", "Folder"]);
      await shot("upload-menu");
      await page.keyboard.press("Escape");
      await page.getByRole("menuitem").first().waitFor({ state: "hidden" });
    }
    // As long as a name may be, once without a place to break it.
    const unbroken = "Milk_Farm_supply_contract_".repeat(5).slice(0, 116) + ".txt";
    const worded = "Milk Farm supply contract ".repeat(5).slice(0, 116) + ".exe";
    const [file] = local({
      "Photos/a.txt": "a",
      "Photos/2026/b.txt": "b",
      [`Photos/${unbroken}`]: "c",
      "Photos/.DS_Store": "x",
    });
    await chooseFolder(path.dirname(file));
    await row("Photos").waitFor();
    await text("Uploaded").first().waitFor();
    assert.equal(await dialog.count(), 0);
    assert.equal(readFileSync(company + "Photos/2026/b.txt", "utf8"), "b");
    assert.deepEqual(
      boris("GET", "/list", { path: "Photos" }).items.map(({ name }) => name),
      ["2026", "a.txt", unbroken],
    );
    await chooseFolder(path.dirname(file));
    await dialog.getByRole("heading", { name: "Replace 3 files?" }).waitFor();
    assert.deepEqual(await named(), [
      "Photos / 2026 / b.txt",
      `Photos / ${unbroken}`,
      "Photos / a.txt",
    ]);
    await shot("replace-many");
    await dialog.getByRole("button", { name: "Cancel" }).click();
    await dialog.waitFor({ state: "hidden" });
    assert.equal(readFileSync(company + "Photos/a.txt", "utf8"), "a");
    const deep = "Pictures for the spring menu and the new price list";
    const [refusedFile] = local({
      "Photos/setup.exe": "MZ",
      [`Photos/${deep}/old.zip`]: "x",
      [`Photos/${worded}`]: "MZ",
    });
    await chooseFolder(path.dirname(refusedFile));
    await dialog.getByText("Some files were not added").waitFor();
    assert.deepEqual(await named(), [
      `Photos / ${worded}`,
      `Photos / ${deep} / old.zip`,
      "Photos / setup.exe",
    ]);
    await shot("not-added-folder");
    await close();
  });

  if (phone)
    await step("long names", async () => {
      const deep = "Contracts/Suppliers 2027";
      const [folder, file] = [
        "Addenda and price lists signed by both sides",
        "Milk Farm supply contract with delivery times and payment terms.docx",
      ];
      boris("PUT", "/file", { path: `${deep}/${file}` }, "x");
      boris("POST", "/folder", { path: `${deep}/${folder}` });
      await page.reload();
      for (const name of deep.split("/")) await row(name).click();
      await row(folder).waitFor();
      await row(file).waitFor();
      await shot("long-names");
      await page.goto(server.url + PAGE);
      await row("notes.txt").waitFor();
    });

  await step("replace only what the person has seen", async () => {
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

  await step("search by name", async () => {
    // Also takes the messages of the steps before off the screenshots.
    await page.reload();
    await row("notes.txt").waitFor();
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

  await step("download, always as a file to save", async () => {
    for (const start of [() => menu("notes.txt", "Download"), () => row("notes.txt").click()]) {
      const [file] = await Promise.all([page.waitForEvent("download"), start()]);
      assert.equal(file.suggestedFilename(), "notes.txt");
      assert.equal(readFileSync(await file.path(), "utf8"), "of Anna");
    }
  });

  await step("delete", async () => {
    await button("More: notes.txt").click();
    await sheet("notes.txt");
    await shot("menu");
    await page.getByRole("menuitem", { name: "Delete" }).click();
    await text("notes.txt moved to Trash").waitFor();
    await shot("trashed");
    await row("notes.txt").waitFor({ state: "hidden" });
    await button("More: Client docs").click();
    await sheet("Client docs");
    await page.getByRole("menuitem").first().waitFor();
    assert.deepEqual(await page.getByRole("menuitem").allInnerTexts(), ["Rename", "Delete"]);
    await page.getByRole("menuitem", { name: "Delete" }).click();
    await text("Client docs moved to Trash").waitFor();
    assert.ok(!listed().some(({ name }) => ["notes.txt", "Client docs"].includes(name)));
  });

  const name = `Prices-${width}.txt`;
  const fits = async (box) => {
    await box.waitFor();
    assert.ok(await box.evaluate((el) => el.scrollWidth <= el.clientWidth));
  };
  await step("rename and move", async () => {
    await page.reload();
    const rename = async (before, after) => {
      await menu(before, "Rename");
      const input = dialog.getByLabel("Name");
      if (after === name) {
        const focused = input.and(page.locator(":focus"));
        const range = await focused.evaluate((el) => [el.selectionStart, el.selectionEnd]);
        assert.deepEqual(range, [0, before.lastIndexOf(".")]);
      }
      await input.fill(after);
      if (after === name) await shot("rename");
      await button("Save").click();
      await row(after).waitFor();
    };
    await rename("Photos", "Album");
    await row("Album").click();
    await rename("a.txt", name);
    await menu(name, "Move");
    const select = page.getByRole("combobox", { name: "Folder" });
    await select.click();
    const option = page.getByRole("option", { name: "Album / 2026" });
    await option.waitFor();
    await fits(option);
    await shot("move");
    await page.keyboard.press("Escape");
    await option.waitFor({ state: "hidden" });
    await fits(select);
    await select.click();
    await option.click();
    await button("Move").click();
    await row("2026").click();
    await menu(name, "Move");
    await button("Move").click();
    await row(name).waitFor({ state: "hidden" });
    await page.goto(server.url + PAGE);
    await row(name).waitFor();
    assert.equal(readFileSync(company + name, "utf8"), "a");
  });

  await step("versions", async () => {
    const save = (i) => boris("PUT", "/file", { path: name, from: versionOf(name) }, String(i));
    for (let i = 1; i < 12; i++) save(i);
    await menu(name, "Versions");
    await dialog.getByText("Current").waitFor();
    save(12);
    const restore = dialog.getByRole("button", { name: "Restore" }).last();
    await restore.click();
    await dialog.getByText(/^Last saved by Boris/).waitFor();
    await fits(dialog);
    await fits(button("Upload new version"));
    await shot("versions");
    await restore.click();
    await dialog.waitFor({ state: "hidden" });
    assert.equal(readFileSync(company + name, "utf8"), "a");
    await menu(name, "Versions");
    const [chooser] = await Promise.all([
      page.waitForEvent("filechooser"),
      button("Upload new version").click(),
    ]);
    await chooser.setFiles(local({ "other.txt": "new" }));
    await dialog.waitFor({ state: "hidden" });
    assert.equal(readFileSync(company + name, "utf8"), "new");
  });

  await step("Undo and Trash", async () => {
    await menu(name, "Delete");
    await row(name).waitFor({ state: "hidden" });
    await button("Undo").click();
    await row(name).waitFor();
    await menu(name, "Delete");
    await row(name).waitFor({ state: "hidden" });
    await button("Trash").click();
    const item = page.getByRole("listitem").filter({ has: text(name) });
    await fits(item);
    await shot("trash");
    await item.getByRole("button", { name: "Restore" }).click();
    await item.waitFor({ state: "hidden" });
    assert.equal(readFileSync(company + name, "utf8"), "new");
    await page.route(
      "**/rpc/trash*",
      async (route) => {
        const response = await route.fetch();
        const body = JSON.stringify(await response.json(), (_, v) =>
          v?.items ? { items: [], next: null } : v,
        );
        await route.fulfill({ response, body });
      },
      { times: 1 },
    );
    await page.reload();
    await text("Trash is empty").waitFor();
    await shot("trash-empty");
    await page.goto(server.url + PAGE);
  });

  await step("every reason to stay out", async () => {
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

  await step("two closed folders", async () => {
    const trash = boris("GET", "/trash", {}).items;
    for (const folder of ["Estimates", "Decisions"]) {
      const { item } = trash.find((entry) => entry.name === folder);
      assert.equal(boris("POST", "/untrash", { item }).path, folder);
    }
    await page.reload();
    await row("Estimates").locator('svg rect[y="11"]').waitFor({ state: "attached" });
    await row("Decisions").locator('svg rect[y="11"]').waitFor({ state: "attached" });
    assert.equal(await button("More: Estimates").count(), 0);
    await button("More: Decisions").waitFor();
    await row("Estimates").click();
    await shot("locked");
    await titled("Company files");
    assert.equal(await text("sample.txt").count(), 0);
    const cwd = mkdtempSync(path.join(root, "agent-"));
    assert.throws(
      () => server.bb(["files", "get", "Estimates/sample.txt"], { cwd }),
      /There is no/,
    );
    await row("Decisions").click();
    await text("Anna, Boris").waitFor();
    await row("sample.txt").waitFor();
    assert.equal(await text("Everyone").count(), 0);
    await shot("chosen");
    await page.goto(server.url + PAGE);
  });

  await step("no error in the page", async () => assert.deepEqual(problems, []));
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
  // A fresh server puts its first-run setup in front of every page.
  const { generalSettings } = await server.api("GET", "/system/config");
  const onboardingCompletedAt = new Date().toISOString();
  await server.api("PUT", "/settings/general", { ...generalSettings, onboardingCompletedAt });
  browser = await chromium.launch();
  const wide = await visit(browser, { width: 1280 });

  await proof("100 MB that are no JSON go up and down unchanged", async () => {
    // In the page itself, as its upload does it: bb must neither read nor limit the body.
    const bytes = randomBytes(100 * 1024 * 1024);
    writeFileSync(path.join(root, "random.bin"), bytes);
    await wide.page.locator("[data-picker=files]").setInputFiles(path.join(root, "random.bin"));
    await wide.page
      .locator("[data-resource-row]", { hasText: "random.bin" })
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
    const since = new Date().toISOString();
    boris("PUT", "/file", { path: "Offers/plan.txt" }, "of Boris");
    assert.match(files("mv", "/company/Offers/plan.txt", "2027/plan.txt"), /is now/);
    boris("PUT", "/file", { path: "2027/boris.txt" }, "x");
    const said = files("undo", "--since", since);
    assert.match(
      said,
      /as they were: 1\nNot taken back: 1\n[^]*\n\/company\/2027: it, or something in it, was changed later/,
    );
    assert.equal(readFileSync(company + "Offers/plan.txt", "utf8"), "of Boris");
    // The command it prints takes the undo back.
    const again = said.match(/take this undo back: 1ma files (undo --run \d+)/)[1];
    assert.match(files(...again.split(" ")), /as they were: 1\nNot taken back: 0/);
    assert.equal(readFileSync(company + "2027/plan.txt", "utf8"), "of Boris");
    assert.throws(() => files("undo", "--since", "10:00"), /time zone/);
    for (const { name } of listed()) boris("DELETE", "/item", { path: name });
  });

  await (await visit(browser, { width: 375 })).context.close();
} catch (error) {
  failed.push("the run itself");
  console.log("FAILED", error);
} finally {
  if (failed.length)
    console.log(readFileSync(server.logFile, "utf8").split("\n").slice(-60).join("\n"));
  await browser?.close();
  await server.stop();
}
assert.deepEqual(failed, []);
