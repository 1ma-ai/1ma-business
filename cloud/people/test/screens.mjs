// Every state of the pages as a picture, taken when the page shows what the state is
// about. The pages are the real ones; what the entry would answer is written here.
import assert from "node:assert/strict";
import { mkdirSync, readFileSync } from "node:fs";
import { host, open as visit, service } from "./site.mjs";

const link = "a".repeat(64);
const key = { provider: "Example", connected: true, lastRefused: false, limitReached: false };
const everybody = [
  { slug: "a", name: "Anna", admin: true, standing: "joined" },
  { slug: "b", name: "Max", admin: false, standing: "joined" },
  { slug: "c", name: "Olga", admin: false, standing: "invited" },
  { slug: "d", name: "Peter", admin: false, standing: "removed", days: 29 },
  { slug: "e", name: "Vera", admin: false, standing: "removed", days: 1 },
];
const long = "-Example".repeat(6);
const full = { people: everybody, key };
const failure = { error: "Unavailable" };
const failed = "Couldn’t do that. Try again.";
const palette = readFileSync(
  new URL("../../../core/plugins/1ma-theme/themes/1ma.css", import.meta.url),
  "utf8",
);
// The page stands in the theme's own colours for this scheme.
async function coloured(page, scheme) {
  const [block] = palette.split(`\n.${scheme} {`)[1].split("\n}");
  const wanted = ["canvas", "1ma-text"].map(
    (name) => new RegExp(`\\n *--${name}: ([^;]+);`).exec(block)[1],
  );
  const [is, must] = await page.evaluate((wanted) => {
    const { backgroundColor, color } = getComputedStyle(document.body);
    const probe = document.body.appendChild(document.createElement("i"));
    [probe.style.backgroundColor, probe.style.color] = wanted;
    const { backgroundColor: ground, color: ink } = getComputedStyle(probe);
    const must = [ground, ink];
    probe.remove();
    return [[backgroundColor, color], must];
  }, wanted);
  assert.deepEqual(is, must, "not the colours of the theme, " + scheme);
}

// The buttons beside a field that do not begin and end where the field does.
function uneven() {
  const seen = (selector) =>
    [...document.querySelectorAll(selector)]
      .map((node) => [node, node.getBoundingClientRect()])
      .filter(([, { height }]) => height);
  return seen("input").flatMap(([field, a]) =>
    seen("button")
      .filter(
        ([button, b]) =>
          (field.form ?? field.parentElement).contains(button) &&
          b.top < a.bottom &&
          b.bottom > a.top,
      )
      .filter(([, b]) => b.top !== a.top || b.bottom !== a.bottom)
      .map(
        ([button, b]) => `${button.textContent}: ${[a.top, a.bottom, b.top, b.bottom].join(" ")}`,
      ),
  );
}

export async function screens(browser, web, folder) {
  const serve = await service(web);
  const press = (scope, name) => scope.getByRole("button", { name, exact: true }).click();
  const inRow = (name, action) => (page) =>
    press(page.locator("#people [role=listitem]", { hasText: name }), action);
  const inDialog = (name, action, text) => async (page) => {
    await inRow(name, action)(page);
    await press(page.getByRole("dialog"), text);
  };
  const invite = async (page) => {
    await page.getByLabel("Name", { exact: true }).fill("Olga");
    await press(page, "Invite");
  };
  const saveKey = async (page) => {
    await page.getByLabel("Example API key", { exact: true }).fill("an-example-key");
    await press(page, "Save");
  };
  const replaceKey = async (page) => {
    await press(page, "Replace");
    await saveKey(page);
  };
  const join = "/join#" + link;
  const made = { invite: `https://${host}/join#${link}` };
  const team = (list, action, reply) => ["/team", { list, reply }, action];
  const open = (page) => press(page, "Open");
  const working = (part, name) => (page) =>
    page
      .locator(`${part}[aria-busy=true]`)
      .getByRole("button", { name, exact: true, disabled: true })
      .locator("[data-motion=spin]");
  const field = (page) => page.getByLabel("Example API key", { exact: true });
  const ready = (part, name) => (page) =>
    page.locator(part).getByRole("button", { name, exact: true, disabled: false });
  // What the page must show, and how it gets there.
  const states = {
    "join-ready": ["Your 1ma is ready", join],
    "join-busy": [working("#card", "Open"), join, {}, open],
    "join-dead": ["This link doesn’t work", join, { reply: { error: "Denied" } }, open],
    "join-starting": [
      ready("#card:has-text('Your 1ma is starting')", "Open"),
      join,
      { reply: { error: "Try again in a minute" } },
      open,
    ],
    "join-updating": [
      ready("#card:has-text('1ma is updating')", "Open"),
      join,
      { reply: { error: "Updating, try again in a few minutes" } },
      open,
    ],
    "join-failed": [failed, join, { reply: failure }, open],
    "access-ended": ["Your access has ended", "/ended"],
    "team-first": [
      field,
      ...team({ people: everybody.slice(0, 1), key: { ...key, connected: false } }),
    ],
    team: ["Connected", ...team(full)],
    "team-busy": [working("#team", "Invite"), ...team(full, invite)],
    "team-new-link": ["New link for Max?", ...team(full, inRow("Max", "New link"))],
    "team-new-link-failed": [
      failed,
      ...team(full, inDialog("Max", "New link", "New link"), failure),
    ],
    "team-link": ["Link for Olga", ...team(full, invite, made)],
    "team-link-copied": [
      "Copied",
      ...team(
        full,
        async (page) => {
          await invite(page);
          await press(page, "Copy");
        },
        made,
      ),
    ],
    "team-remove": ["Remove Max?", ...team(full, inRow("Max", "Remove"))],
    "team-remove-failed": [failed, ...team(full, inDialog("Max", "Remove", "Remove"), failure)],
    "team-full": ["Team is full.", ...team(full, invite, { error: "Full" })],
    "team-full-row": [
      "Team is full.",
      ...team(full, inRow("Peter", "New link"), { error: "Full" }),
    ],
    "team-open-failed": [failed, ...team(full, (page) => press(page, "Open 1ma"), failure)],
    "team-replace": [ready("#model", "Cancel"), ...team(full, (page) => press(page, "Replace"))],
    "team-key-not-accepted": [
      "Key not accepted.",
      ...team(full, replaceKey, { error: "Key refused" }),
    ],
    "team-key-limit": [
      "Monthly limit reached",
      ...team(full, replaceKey, { error: "Limit reached" }),
    ],
    "team-key-failed": [failed, ...team(full, replaceKey, failure)],
    "team-saved-key-refused": [
      "Key not accepted.",
      ...team({ ...full, key: { ...key, lastRefused: true } }),
    ],
    "team-limit-reached": [
      "Monthly limit reached",
      ...team({ ...full, key: { ...key, limitReached: true } }),
    ],
    "team-gateway-silent": [failed, ...team({ ...full, key: null })],
    "team-long-names": [
      "Anna" + long,
      ...team({ ...full, people: everybody.map((p) => ({ ...p, name: p.name + long })) }),
    ],
    "team-signed-out": ["You’re signed out", ...team({ error: "Denied" })],
    "team-updating": [
      "1ma is updating",
      ...team({ error: "Updating, try again in a few minutes" }),
    ],
    "team-failed": [failed, ...team(failure)],
  };
  for (const [width, height] of [
    [375, 812],
    [820, 1180],
    [1280, 800],
  ]) {
    const draw = async (colorScheme) => {
      const other = colorScheme === "light" ? "dark" : "light";
      const options = {
        viewport: { width, height },
        colorScheme,
        reducedMotion: "reduce",
        hasTouch: width < 1024,
        deviceScaleFactor: width < 768 ? 2 : 1,
      };
      const place = `${folder}/${width}-${colorScheme}`;
      mkdirSync(place, { recursive: true });
      for (const [name, state] of Object.entries(states)) {
        const [must, path, { list, reply } = {}, action] = state;
        const answers = Object.fromEntries(
          (reply ? ["join", "open", "add", "link", "remove", "key"] : []).map((verb) => [
            verb,
            [reply],
          ]),
        );
        if (list) answers.list = [list];
        const { page, close } = await visit(browser, serve, path, answers, options);
        try {
          await action?.(page);
          const sign =
            typeof must === "string" ? page.getByText(must, { exact: true }) : must(page);
          await sign.waitFor({ timeout: 10000 }).catch(() => assert.fail("shows no " + must));
          await page.evaluate(() => document.fonts.ready);
          assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), width);
          assert.deepEqual(await page.evaluate(uneven), [], "not in one line with its field");
          await page.screenshot({ path: `${place}/${name}.png`, animations: "disabled" });
          await coloured(page, colorScheme);
          await page.emulateMedia({ colorScheme: other });
          // The page hears of it with a frame.
          await page.evaluate(
            () => new Promise((heard) => requestAnimationFrame(() => requestAnimationFrame(heard))),
          );
          await coloured(page, other);
          await close();
        } catch (error) {
          error.message = `${name} at ${width}, ${colorScheme}: ${error.message}`;
          throw error;
        }
      }
    };
    await Promise.all(["light", "dark"].map(draw));
  }
}
