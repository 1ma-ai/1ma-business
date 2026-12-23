// Every state of the join page and the Team page as a picture, taken when the page
// shows what the state is about. The pages are the real ones; what the entry would
// answer is written here.
import assert from "node:assert/strict";
import { mkdirSync } from "node:fs";

const link = "a".repeat(64);
const key = { provider: "Example", connected: true, lastRefused: false, limitReached: false };
const everybody = [
  { slug: "a", name: "Anna", admin: true, standing: "joined" },
  { slug: "b", name: "Max", admin: false, standing: "joined" },
  { slug: "c", name: "Olga", admin: false, standing: "invited" },
  { slug: "d", name: "Peter", admin: false, standing: "removed", days: 29 },
];
const long = "-Example".repeat(6);
const full = { people: everybody, key };
const failure = { error: "Unavailable" };
const failed = "Couldn’t do that. Try again.";

export async function screens(browser, host, removed, folder) {
  const press = (scope, name) => scope.getByRole("button", { name, exact: true }).click();
  const inRow = (name, action) => (page) =>
    press(page.locator("#people .row", { hasText: name }), action);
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
      .locator(".spin");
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
    "access-ended": ["Your access has ended", removed],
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
    [1280, 800],
  ])
    for (const colorScheme of ["light", "dark"]) {
      const phone = width < 768;
      const context = await browser.newContext({
        ignoreHTTPSErrors: true,
        viewport: { width, height },
        colorScheme,
        reducedMotion: "reduce",
        isMobile: phone,
        hasTouch: phone,
        deviceScaleFactor: phone ? 2 : 1,
      });
      await context.grantPermissions(["clipboard-write"], { origin: "https://" + host });
      const place = `${folder}/${width}-${colorScheme}`;
      mkdirSync(place, { recursive: true });
      for (const [name, state] of Object.entries(states)) {
        const [must, path, { list, reply } = {}, action] = state;
        const page = await context.newPage();
        const wrong = [];
        page.on("pageerror", (error) => wrong.push(error.message));
        page.on("console", (message) => {
          if (/content security policy/i.test(message.text())) wrong.push(message.text());
        });
        await page.route("**/*", (route) => {
          if (route.request().method() !== "POST") return route.continue();
          const answer = route.request().postDataJSON().verb === "list" ? list : reply;
          // Without an answer the page shows how it waits.
          return answer && route.fulfill({ status: answer.error ? 400 : 200, json: answer });
        });
        await page.goto(path.startsWith("https:") ? path : `https://${host}${path}`);
        await action?.(page);
        const sign = typeof must === "string" ? page.getByText(must, { exact: true }) : must(page);
        await sign.waitFor({ timeout: 10000 }).catch(() => assert.fail(`${name} shows no ${must}`));
        const wide = await page.evaluate(() => document.documentElement.scrollWidth);
        assert.deepEqual([wide, wrong], [width, []], `${name} at ${width}, ${colorScheme}`);
        await page.screenshot({ path: `${place}/${name}.png`, animations: "disabled" });
        await page.close();
      }
      await context.close();
    }
}
