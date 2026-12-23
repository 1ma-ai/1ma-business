// Every state of the join page and the Team page as a picture. The pages are the
// real ones; what the entry would answer is written here.
import assert from "node:assert/strict";
import { mkdirSync } from "node:fs";

const link = "a".repeat(64);
const key = { provider: "Example", connected: true, lastRefused: false, limitReached: false };
const everybody = [
  { slug: "a", name: "Anna", admin: true, invited: false },
  { slug: "b", name: "Max", admin: false, invited: false },
  { slug: "c", name: "Olga", admin: false, invited: true },
  { slug: "d", name: "Peter", admin: false, invited: true, days: 29 },
];
const full = { people: everybody, key };
const failure = { error: "Unavailable" };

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
  const states = {
    "join-ready": [join],
    "join-dead": [join, { reply: { error: "Denied" } }, open],
    "join-starting": [join, { reply: { error: "Try again in a minute" } }, open],
    "join-updating": [join, { reply: { error: "Updating, try again in a few minutes" } }, open],
    "join-failed": [join, { reply: failure }, open],
    "access-ended": [removed],
    "team-first": team({ people: everybody.slice(0, 1), key: { ...key, connected: false } }),
    team: team(full),
    "team-busy": team(full, invite),
    "team-new-link": team(full, inRow("Max", "New link")),
    "team-new-link-failed": team(full, inDialog("Max", "New link", "New link"), failure),
    "team-link": team(full, invite, made),
    "team-remove": team(full, inRow("Max", "Remove")),
    "team-remove-failed": team(full, inDialog("Max", "Remove", "Remove"), failure),
    "team-full": team(full, invite, { error: "Full" }),
    "team-full-row": team(full, inRow("Peter", "New link"), { error: "Full" }),
    "team-open-failed": team(full, (page) => press(page, "Open 1ma"), failure),
    "team-replace": team(full, (page) => press(page, "Replace")),
    "team-key-not-accepted": team(full, replaceKey, { error: "Key refused" }),
    "team-key-limit": team(full, replaceKey, { error: "Limit reached" }),
    "team-key-failed": team(full, replaceKey, failure),
    "team-saved-key-refused": team({ ...full, key: { ...key, lastRefused: true } }),
    "team-limit-reached": team({ ...full, key: { ...key, limitReached: true } }),
    "team-gateway-silent": team({ ...full, key: null }),
    "team-long-names": team({
      ...full,
      people: everybody.map((person) => ({ ...person, name: person.name + "-Example".repeat(6) })),
    }),
    "team-signed-out": team({ error: "Denied" }),
    "team-updating": team({ error: "Updating, try again in a few minutes" }),
    "team-failed": team(failure),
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
      const place = `${folder}/${width}-${colorScheme}`;
      mkdirSync(place, { recursive: true });
      for (const [name, [path, { list, reply } = {}, action]] of Object.entries(states)) {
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
        await page.locator("main:visible").waitFor();
        await action?.(page);
        await page.waitForTimeout(300);
        const over = await page.evaluate(
          () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
        );
        assert.deepEqual([over, wrong], [0, []], `${name} at ${width}, ${colorScheme}`);
        await page.screenshot({ path: `${place}/${name}.png` });
        await page.close();
      }
      await context.close();
    }
}
