// The three dialogs of the Team page, on a computer and on a phone: what closes them,
// what does not, and what is left afterwards.
import assert from "node:assert/strict";
import { open, service } from "./site.mjs";

const link = "https://team.example/join#" + "a".repeat(64);
const key = { provider: "Example", connected: true, lastRefused: false, limitReached: false };
const people = [
  { slug: "a", name: "Anna", admin: true, standing: "joined" },
  { slug: "b", name: "Max", admin: false, standing: "joined" },
  { slug: "c", name: "Olga", admin: false, standing: "invited" },
];
const list = { people, key };
const sizes = {
  computer: { viewport: { width: 1280, height: 800 }, hasTouch: false },
  phone: { viewport: { width: 375, height: 812 }, hasTouch: true },
};

export async function dialogs(browser, web, only = "") {
  const serve = await service(web);
  const press = (scope, name) => scope.getByRole("button", { name, exact: true }).click();
  const row = (page, name) => page.locator("#people [role=listitem]", { hasText: name });
  const dialog = (page) => page.getByRole("dialog");
  const titled = (page, title) =>
    dialog(page).getByRole("heading", { name: title, exact: true }).waitFor({ timeout: 5000 });
  const closed = (page) => dialog(page).waitFor({ state: "detached", timeout: 5000 });
  // Nothing happens for this long: more than any animation of a dialog.
  const quiet = (page) => page.waitForTimeout(400);
  const focused = (page) =>
    page.evaluate(() => document.activeElement.ariaLabel ?? document.activeElement.textContent);
  const live = (page) => page.evaluate(() => window.watchers.filter((one) => one.live).length);
  // What a phone's Back asks the page, when the browser lets the page refuse.
  const back = (page) =>
    page.evaluate(() => window.watchers.find((one) => one.live).requestClose());
  const ready = (page) =>
    page.locator("#team[aria-busy=false]").waitFor({ state: "attached", timeout: 5000 });
  const outside = (page, size) =>
    size === "phone" ? page.touchscreen.tap(180, 40) : page.mouse.click(40, 40);

  async function proof(name, where, action) {
    if (!`${name}`.includes(only)) return;
    for (const size of where) {
      const pages = [];
      const start = async (answers = {}, path = "/team") => {
        const one = await open(browser, serve, path, { list: [list], ...answers }, sizes[size]);
        pages.push(one);
        if (path === "/team") await ready(one.page);
        one.asked.length = 0;
        return one;
      };
      try {
        await action(start, size);
        for (const one of pages) await one.close();
      } catch (error) {
        error.message = `${name}, ${size}: ${error.message}`;
        throw error;
      }
      console.log(`ok: ${name}, ${size}`);
    }
  }
  const both = ["computer", "phone"];
  const remove = async (page) => {
    await press(row(page, "Max"), "Remove");
    await titled(page, "Remove Max?");
  };
  const renew = async (page) => {
    await press(row(page, "Max"), "New link");
    await titled(page, "New link for Max?");
  };

  await proof("Escape and a press outside", both, async (start, size) => {
    const reply = Promise.withResolvers();
    const { page, asked } = await start({ link: [reply.promise] });
    await remove(page);
    await outside(page, size);
    await quiet(page);
    await titled(page, "Remove Max?");
    await page.keyboard.press("Escape");
    await closed(page);

    await renew(page);
    await press(dialog(page), "New link");
    await page.keyboard.press("Escape");
    // A press in between: the next request is a first one again.
    await outside(page, size);
    await page.keyboard.press("Escape");
    await quiet(page);
    await titled(page, "New link for Max?");
    await page.keyboard.press("Escape");
    await closed(page);
    assert.deepEqual(asked, ["link"]);
    reply.resolve({ invite: link });
    await titled(page, "Link for Max");
    await outside(page, size);
    await quiet(page);
    await titled(page, "Link for Max");
    assert.deepEqual(asked, ["link"]);
    await page.keyboard.press("Escape");
    await closed(page);
    await ready(page);
    await quiet(page);
    assert.deepEqual(asked, ["link", "list"]);
  });

  await proof("a closed dialog is closed", ["computer"], async (start) => {
    const { page, asked } = await start({ remove: [{}], add: [{ invite: link }] });
    await page.evaluate(() => {
      window.seen = [];
      addEventListener("click", ({ target }) => window.seen.push(target.textContent), true);
    });
    await remove(page);
    const middle = async (name) => {
      const at = await dialog(page).getByRole("button", { name, exact: true }).boundingBox();
      return [at.x + at.width / 2, at.y + at.height / 2];
    };
    const [cancel, go] = [await middle("Cancel"), await middle("Remove")];
    await page.evaluate(() => (window.seen.length = 0));
    await page.mouse.click(...cancel);
    await page.mouse.click(...go);
    // The second press was really on the button that fades out.
    assert.deepEqual(await page.evaluate(() => window.seen), ["Cancel", "Remove"]);
    await quiet(page);
    assert.deepEqual(asked, []);

    await page.getByLabel("Name", { exact: true }).fill("Olga");
    await press(page, "Invite");
    await titled(page, "Link for Olga");
    asked.length = 0;
    await quiet(page);
    await page.mouse.click(...(await middle("Done")));
    // While the list is read, nothing is taken anyway.
    await ready(page);
    await page.keyboard.press("Escape");
    assert.equal(await page.locator("[role=dialog]").count(), 1, "the dialog is gone already");
    await quiet(page);
    assert.deepEqual(asked, ["list"]);
  });

  await proof("a request to close that is not a key", both, async (start) => {
    const replies = [Promise.withResolvers(), Promise.withResolvers()];
    const { page, asked } = await start({
      link: replies.map((reply) => reply.promise),
      remove: [{}],
    });
    assert.equal(await live(page), 0);
    await remove(page);
    assert.equal(await live(page), 1);
    await back(page);
    await closed(page);
    assert.deepEqual([asked, await live(page)], [[], 0]);

    await renew(page);
    await press(dialog(page), "New link");
    await back(page);
    await quiet(page);
    await titled(page, "New link for Max?");
    assert.equal(await live(page), 1);
    replies[0].resolve({ invite: link });
    await titled(page, "Link for Max");
    assert.deepEqual([asked, await live(page)], [["link"], 1]);
    asked.length = 0;
    await back(page);
    await closed(page);
    await ready(page);
    await quiet(page);
    assert.deepEqual([asked, await live(page)], [["list"], 0]);

    // As the browser itself does it: the second one it does not let the page refuse.
    await renew(page);
    await press(dialog(page), "New link");
    asked.length = 0;
    // No look at the page in between: the browser takes one for something the person did.
    await page.evaluate(() => (window.deaf = true));
    await page.keyboard.press("Escape");
    await quiet(page);
    await page.keyboard.press("Escape");
    await closed(page);
    assert.deepEqual(await page.evaluate(() => window.watchers.at(-1).requests), [true, false]);
    assert.equal(await live(page), 0);
    replies[1].resolve({ invite: link });
    await titled(page, "Link for Max");
    await quiet(page);
    assert.deepEqual([asked, await live(page)], [[], 1]);
    await page.keyboard.press("Escape");
    await closed(page);
    await ready(page);
    await quiet(page);
    assert.deepEqual([asked, await live(page)], [["list"], 0]);
    assert.ok(page.url().endsWith("/team"));
    await page.evaluate(() => (window.deaf = false));

    for (const [button, title] of [
      ["Cancel", "Remove Max?"],
      ["Remove", "Remove Max?"],
    ]) {
      await remove(page);
      await titled(page, title);
      assert.equal(await live(page), 1);
      await press(dialog(page), button);
      await closed(page);
      assert.equal(await live(page), 0, button);
      await ready(page);
    }
  });

  await proof("a swipe where the sheet has its handle", ["phone"], async (start) => {
    const reply = Promise.withResolvers();
    const { page, asked } = await start({ link: [reply.promise] });
    const touch = await page.context().newCDPSession(page);
    const place = () => dialog(page).boundingBox();
    async function swipe(title) {
      await titled(page, title);
      await quiet(page);
      const before = await place();
      // Where the sheet has its handle, as high as the title lets it be.
      const heading = await dialog(page).getByRole("heading").boundingBox();
      const [left, top] = [heading.x - before.x, heading.y - before.y];
      assert.ok(
        Math.abs(top - left) <= 1,
        `the title is ${top} from the top, ${left} from the side`,
      );
      const [x, y] = [before.x + before.width / 2, before.y + 5];
      const send = (type, points) =>
        touch.send("Input.dispatchTouchEvent", { type, touchPoints: points });
      await send("touchStart", [{ x, y }]);
      for (let n = 1; n <= 10; n++) await send("touchMove", [{ x, y: y + n * 20 }]);
      const during = await place();
      await send("touchEnd", []);
      await page.mouse.move(x, y);
      await page.mouse.down();
      await page.mouse.move(x, y + 200, { steps: 5 });
      await page.mouse.up();
      await quiet(page);
      await titled(page, title);
      assert.deepEqual([during, await place()], [before, before]);
    }
    await renew(page);
    await swipe("New link for Max?");
    assert.deepEqual(asked, []);
    await press(dialog(page), "New link");
    await swipe("New link for Max?");
    reply.resolve({ invite: link });
    await swipe("Link for Max");
    assert.equal(await page.getByLabel("Link", { exact: true }).inputValue(), link);
    assert.deepEqual(asked, ["link"]);
  });

  await proof("nothing of the link stays", both, async (start) => {
    const { page } = await start({ add: [{ invite: link }] });
    for (const way of ["Done", "request"]) {
      await page.getByLabel("Name", { exact: true }).fill("Olga");
      await press(page, "Invite");
      await titled(page, "Link for Olga");
      const look = (act) =>
        page.evaluate(
          ([secret, act]) =>
            new Promise((resolve) => {
              const has = () => [
                document.documentElement.outerHTML.includes(secret),
                [...document.querySelectorAll("input")].some((one) => one.value.includes(secret)),
              ];
              const before = has();
              if (act === "Done")
                [...document.querySelectorAll("button")]
                  .find((one) => one.textContent === "Done")
                  .click();
              if (act === "request") window.watchers.find((one) => one.live).requestClose();
              requestAnimationFrame(() => resolve({ before, after: has() }));
            }),
          [link.slice(-64), act],
        );
      assert.deepEqual(await look(way), { before: [false, true], after: [false, false] }, way);
      await closed(page);
      await ready(page);
    }
  });

  await proof("the focus", both, async (start) => {
    const { page } = await start({ link: [{ invite: link }], add: [{ invite: link }] });
    const at = () =>
      page.evaluate(() => {
        const { activeElement: now } = document;
        const row = now.closest("[role=listitem]")?.querySelector("span").textContent;
        return [row, now.textContent].filter(Boolean).join(": ");
      });
    const becomes = (what) =>
      page
        .waitForFunction(
          (what) => {
            const { activeElement: now } = document;
            const row = now.closest("[role=listitem]")?.querySelector("span").textContent;
            return [row, now.textContent].filter(Boolean).join(": ") === what;
          },
          what,
          { timeout: 5000 },
        )
        .catch(async () => assert.fail(`the focus is not on "${what}" but "${await at()}"`));
    await remove(page);
    await becomes("Cancel");
    await press(dialog(page), "Cancel");
    await becomes("Max: Remove");
    await renew(page);
    await becomes("Cancel");
    await press(dialog(page), "New link");
    await titled(page, "Link for Max");
    await becomes("Copy");
    await press(dialog(page), "Done");
    await becomes("Max: New link");
    await page.getByLabel("Name", { exact: true }).fill("Olga");
    await press(page, "Invite");
    await titled(page, "Link for Olga");
    await becomes("Copy");
    await page.keyboard.press("Escape");
    await becomes("Invite");
  });

  await proof("the focus when its button has gone", both, async (start) => {
    const after = { ...list, people: [people[0], { ...people[1], standing: "removed", days: 30 }] };
    const { page } = await start({ list: [list, after], remove: [{}] });
    await remove(page);
    await press(dialog(page), "Remove");
    await closed(page);
    await page.getByText("Removed. Erased in 30 days", { exact: true }).waitFor();
    await quiet(page);
    assert.equal(await focused(page), "New link");
    assert.equal(await row(page, "Max").locator("button:focus").count(), 1);
  });

  await proof("a phone that is turned", both, async (start, size) => {
    const reply = Promise.withResolvers();
    const { page, asked } = await start({
      remove: [{ error: "Unavailable" }],
      link: [reply.promise],
    });
    const [here, there] =
      size === "phone"
        ? [sizes.phone.viewport, { width: 812, height: 375 }]
        : [sizes.computer.viewport, { width: 700, height: 800 }];
    async function turned(title, check) {
      for (const viewport of [there, here]) {
        await page.setViewportSize(viewport);
        await quiet(page);
        await titled(page, title);
        await check();
        assert.equal(await live(page), 1);
      }
    }
    const inside = async () =>
      assert.ok(await dialog(page).evaluate((node) => node.contains(document.activeElement)));
    await remove(page);
    await turned("Remove Max?", inside);
    await press(dialog(page), "Remove");
    const problem = dialog(page).getByText("Couldn’t do that. Try again.", { exact: true });
    await problem.waitFor();
    await turned("Remove Max?", async () => {
      assert.ok(await problem.isVisible());
      await inside();
    });
    await press(dialog(page), "Cancel");
    await closed(page);
    await renew(page);
    await press(dialog(page), "New link");
    await turned("New link for Max?", async () => {
      const busy = dialog(page).getByRole("button", { name: "New link", disabled: true });
      assert.equal(await busy.locator("[data-motion=spin]").count(), 1);
    });
    reply.resolve({ invite: link });
    await titled(page, "Link for Max");
    asked.length = 0;
    await press(dialog(page), "Copy");
    await dialog(page).getByText("Copied", { exact: true }).waitFor();
    await page.setViewportSize(there);
    await dialog(page).getByText("Copied", { exact: true }).waitFor({ timeout: 1000 });
    await turned("Link for Max", async () => {
      assert.equal(await page.getByLabel("Link", { exact: true }).inputValue(), link);
      await inside();
    });
    assert.deepEqual(asked, []);
  });

  await proof("a link that cannot be copied is selected", both, async (start) => {
    const { page } = await start({ add: [{ invite: link }] });
    await page.evaluate(() => (navigator.clipboard.writeText = () => Promise.reject()));
    await page.getByLabel("Name", { exact: true }).fill("Olga");
    await press(page, "Invite");
    await titled(page, "Link for Olga");
    await press(dialog(page), "Copy");
    await page.locator("[data-link]:focus").waitFor();
    assert.equal(
      await page.evaluate(() => {
        const { value, selectionStart, selectionEnd } = document.activeElement;
        return value.slice(selectionStart, selectionEnd);
      }),
      link,
    );
  });

  // The window becomes a phone's, or stops being one, while the browser still thinks.
  await proof("a refused copy after a turn", both, async (start, size) => {
    const [here, there] =
      size === "phone"
        ? [sizes.phone.viewport, { width: 812, height: 375 }]
        : [sizes.computer.viewport, { width: 700, height: 800 }];
    for (const [from, to] of [
      [here, there],
      [there, here],
    ])
      for (const when of ["in the turn", "after it"]) {
        const { page } = await start({ add: [{ invite: link }] });
        await page.setViewportSize(from);
        await page.evaluate((when) => {
          navigator.clipboard.writeText = () => new Promise((_, no) => (window.refuse = no));
          if (when === "in the turn")
            matchMedia("(max-width: 767px)").addEventListener("change", () => window.refuse());
        }, when);
        await page.getByLabel("Name", { exact: true }).fill("Olga");
        await press(page, "Invite");
        await titled(page, "Link for Olga");
        await press(dialog(page), "Copy");
        await page.setViewportSize(to);
        await titled(page, "Link for Olga");
        await quiet(page);
        if (when === "after it") await page.evaluate(() => window.refuse());
        await page.locator("[data-link]:focus").waitFor({ timeout: 5000 });
        const { value, selectionStart, selectionEnd } = await page.evaluate(() => {
          const { value, selectionStart, selectionEnd } = document.activeElement;
          return { value, selectionStart, selectionEnd };
        });
        assert.equal(value.slice(selectionStart, selectionEnd), link, `${from.width}, ${when}`);
      }
  });

  await proof("another link in the same tab", ["computer"], async (start) => {
    const { page } = await start({}, "/join#none");
    await page.getByText("This link doesn’t work", { exact: true }).waitFor();
    await page.evaluate((hash) => (location.hash = hash), "a".repeat(64));
    await page.getByText("Your 1ma is ready", { exact: true }).waitFor();
  });
}
