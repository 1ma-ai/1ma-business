// The ready parts of the pages beside the same parts in the running app. One script draws
// them on a page of the app and on an empty page with the pages' style, and every computed
// style of every element has to be the same.
import assert from "node:assert/strict";
import { readFileSync, writeFileSync } from "node:fs";
import { host, service } from "./site.mjs";

// Where the pages differ on purpose. The part in the app is given what the pages set, so
// what follows from it is the same on both, and everything else still has to be.
const handle = "[data-persistent-drawer-handle]";
const allowed = [
  {
    where: handle,
    property: "visibility",
    app: "visible",
    pages: "hidden",
    reason: "a phone's sheet cannot be dragged away, and a one-time link with it",
  },
  {
    where: handle,
    property: "height",
    app: "32px",
    pages: "8px",
    reason: "without its handle the title stands as far from the top as from the sides",
  },
  {
    where: "*",
    property: "--*",
    reason: "a variable draws nothing itself: it is not compared, and what it is used for is",
  },
];
const given = allowed.filter(({ app }) => app);
const sizes = [
  { viewport: { width: 1280, height: 800 }, hasTouch: false },
  { viewport: { width: 820, height: 1180 }, hasTouch: true },
  { viewport: { width: 375, height: 812 }, hasTouch: true },
];

// Runs in both pages.
function helper() {
  let all = [];
  let looks;
  const has = (node) => all.includes(node);
  const frame = () => new Promise(requestAnimationFrame);
  // Every movement at its end, an endless one at its start.
  async function settle() {
    for (;;) {
      await frame();
      const moving = document
        .getAnimations()
        .filter(({ effect, playState }) => playState === "running" && has(effect.target));
      if (!moving.length) return;
      for (const one of moving)
        if (one.effect.getComputedTiming().endTime === Infinity) {
          one.pause();
          one.currentTime = 0;
        } else one.finish();
    }
  }
  const nameOf = (node) => {
    const same = [...node.parentElement.children].filter(
      (one) => one.tagName === node.tagName && has(one),
    );
    const own = node.tagName.toLowerCase() + (same.length > 1 ? same.indexOf(node) + 1 : "");
    return has(node.parentElement) ? `${nameOf(node.parentElement)} ${own}` : own;
  };
  window.parts = {
    // Returns the numbers of the elements that a pointer or the keyboard can reach.
    async draw(sample, given) {
      const roots = window.samples.draw(sample);
      do await frame();
      while (roots.some((one) => one.querySelector("[data-responsive-drawer-placeholder]")));
      all = roots.flatMap((one) => [one, ...one.querySelectorAll("*")]);
      const was = given.map(({ where, property, pages }) =>
        all
          .filter((node) => node.matches(where))
          .map((node) => {
            const value = getComputedStyle(node).getPropertyValue(property);
            node.style.setProperty(property, pages);
            return value;
          }),
      );
      await document.fonts.ready;
      const reached = (selector) => all.flatMap((node, n) => (node.matches(selector) ? [n] : []));
      return {
        hover: reached("button:enabled, input:enabled, [role=listitem]"),
        focus: reached("button:enabled, input:enabled"),
        was,
      };
    },
    leaveOut: () => all.pop().remove(),
    middle(n) {
      const { x, y, width, height } = all[n].getBoundingClientRect();
      return [x + width / 2, y + height / 2];
    },
    focus: (n) => (n === undefined ? document.activeElement?.blur() : all[n].focus()),
    // The whole look is long, so a checksum of it goes first.
    async read(n, state) {
      await settle();
      if (state && !all[n].matches(state)) throw new Error(`${nameOf(all[n])} is not ${state}`);
      looks = all.map((node) => ({
        name: nameOf(node),
        looks: ["", "::before", "::after", ...(node.matches("input") ? ["::placeholder"] : [])].map(
          (part) => {
            const style = getComputedStyle(node, part);
            // Variables are on the list of differences.
            const lines = [...style]
              .filter((one) => !one.startsWith("--"))
              .map((one) => `${one}: ${style.getPropertyValue(one)}`);
            return [part, lines.join("\n").replaceAll(location.origin, "")];
          },
        ),
      }));
      const bytes = new TextEncoder().encode(JSON.stringify(looks));
      const sum = new Uint8Array(await crypto.subtle.digest("SHA-256", bytes));
      // The box around a sample is no part of it.
      const count = all.filter((node) => !node.matches("[data-samples]")).length;
      return { count, sum: sum.join() };
    },
    looks: () => looks,
  };
}

// What is different in one state of one sample, as lines of text.
function differences(app, pages) {
  const names = (list) => list.map((one) => one.name).join(", ");
  if (names(app) !== names(pages))
    return [`the app has ${names(app)}, and the pages have ${names(pages)}`];
  const table = (text) => new Map(text.split("\n").map((line) => line.split(/: (.*)/)));
  return app.flatMap(({ name, looks }, n) =>
    looks.flatMap(([part, look], m) => {
      if (look === pages[n].looks[m][1]) return [];
      const [theirs, ours] = [look, pages[n].looks[m][1]].map(table);
      return [...new Set([...theirs.keys(), ...ours.keys()])].flatMap((property) => {
        const [is, was] = [ours.get(property), theirs.get(property)];
        return is === was
          ? []
          : [`${name}${part} ${property}: ${was} in the app, ${is} on the pages`];
      });
    }),
  );
}

// `app` opens a page of the running app, `samples` is the script that draws the parts.
export async function compare(browser, web, app, samples, report) {
  const serve = await service(web);
  const { style } = JSON.parse(readFileSync(new URL(web + "pages/dist/pages.json"), "utf8"));
  const body = `<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<link rel="stylesheet" href="${style}"><body><div style="height: 100dvh"></div></body></html>`;
  async function empty(options) {
    const page = await (await browser.newContext(options)).newPage();
    await page.route("**/*", async (route) => {
      const { pathname } = new URL(route.request().url());
      if (pathname === "/") return route.fulfill({ contentType: "text/html", body });
      return route.fulfill(await serve("GET", pathname));
    });
    await page.goto(`https://${host}/`);
    await page.evaluate(
      (dark) => document.documentElement.classList.toggle("dark", dark),
      options.colorScheme === "dark",
    );
    return page;
  }

  // The same parts side by side, in one size and one scheme.
  async function pair(size, colorScheme, used) {
    const options = { ...size, isMobile: size.hasTouch, colorScheme };
    const both = await Promise.all([app(options), empty(options)]);
    const each = (action) => Promise.all(both.map(action));
    const run = (name, ...args) =>
      each((page) => page.evaluate(([name, args]) => window.parts[name](...args), [name, args]));
    await each(async (page) => {
      await page.evaluate(samples);
      await page.evaluate(helper);
    });
    const [dark, ours] = await each((page) =>
      page.evaluate(() => document.documentElement.classList.contains("dark")),
    );
    assert.deepEqual([dark, ours], Array(2).fill(colorScheme === "dark"), "the scheme");
    const rest = async () => {
      await run("focus");
      if (!size.hasTouch) await each((page) => page.mouse.move(0, 0));
    };
    return {
      ours: both[1],
      names: await both[1].evaluate(() => window.samples.names),
      async draw(sample) {
        const [reached] = await Promise.all(
          both.map((page, n) =>
            page.evaluate(
              ([sample, given]) => window.parts.draw(sample, given),
              [sample, n ? [] : given],
            ),
          ),
        );
        for (const [n, values] of reached.was.entries())
          for (const value of values) {
            const { property, app } = given[n];
            assert.equal(value, app, `the ${property} of the handle in the app`);
            used.add(given[n]);
          }
        // From here on the focus is that of a keyboard.
        await each((page) => page.keyboard.press("Tab"));
        await rest();
        return reached;
      },
      async hover(n) {
        const [middle] = await run("middle", n);
        await each((page) => page.mouse.move(...middle));
      },
      focus: (n) => run("focus", n),
      rest,
      // How many elements were compared, and what is different.
      async check(n, state) {
        const [theirs, ours] = await run("read", n, state);
        const lines = theirs.sum === ours.sum ? [] : differences(...(await run("looks")));
        return { count: theirs.count, lines };
      },
      close: () => each((page) => page.context().close()),
    };
  }

  // This check itself has to see another colour, a missing element and an empty sample.
  const trial = await pair(sizes[0], "light", new Set());
  await trial.draw("SettingsList");
  assert.deepEqual((await trial.check()).lines, []);
  const token = (value) =>
    trial.ours.evaluate(
      (value) => document.documentElement.style.setProperty("--border", value),
      value,
    );
  await token("red");
  const [first = "nothing"] = (await trial.check()).lines;
  assert.match(first, /color: .* in the app, rgb\(255, 0, 0\) on the pages/);
  await token("");
  await trial.ours.evaluate(() => window.parts.leaveOut());
  assert.match((await trial.check()).lines[0], /^the app has /);
  await trial.draw("no sample of this name");
  assert.equal((await trial.check()).count, 0, "an empty sample counts");
  await trial.close();

  const used = new Set();
  const found = [];
  const counts = new Map();
  async function all(size, colorScheme) {
    const parts = await pair(size, colorScheme, used);
    for (const sample of parts.names) {
      const note = async (n, state = "") => {
        const { count, lines } = await parts.check(n, state);
        assert.ok(count, sample + " is empty");
        counts.set(sample, (counts.get(sample) ?? 0) + count);
        const where = `${size.viewport.width} ${colorScheme}, ${sample}${state}: `;
        found.push(...lines.map((line) => where + line));
      };
      const reached = await parts.draw(sample);
      await note();
      for (const n of size.hasTouch ? [] : reached.hover) {
        await parts.hover(n);
        await note(n, ":hover");
      }
      await parts.rest();
      for (const n of reached.focus) {
        await parts.focus(n);
        await note(n, ":focus-visible");
      }
    }
    await parts.close();
  }
  for (const size of sizes)
    await Promise.all(["light", "dark"].map((colorScheme) => all(size, colorScheme)));
  for (const [sample, count] of counts) console.log(`${sample}: ${count} elements compared`);
  for (const one of given)
    if (!used.has(one)) found.push(`${one.property} is allowed and not there: ${one.reason}`);
  if (found.length) writeFileSync(report, found.join("\n") + "\n");
  assert.ok(!found.length, `${found.length} differences:\n${found.slice(0, 40).join("\n")}`);
}
