import { BBSdk } from "bb-app";
import { setTimeout as sleep } from "node:timers/promises";
if (!process.getuid() || process.getgroups().some((group) => group !== process.getgid()))
  throw Error();
const url = "http://127.0.0.1:38886";
const sdk = new BBSdk({ baseUrl: url });
const rpc = (method, input = {}, pluginId = "1ma-bots", client = sdk) =>
  client.plugins.callRpc({
    pluginId,
    method: pluginId === "1ma-bots" ? "bots.v2." + method : method,
    input,
    outputSchema: { parse: (value) => value },
  });
const intake = async (paused, client) => {
  if ((await rpc("setIntake", { paused }, "1ma-bots", client)).paused !== paused) throw Error();
};
const state = async () => {
  const polls = await rpc("telegramHealth");
  if (polls.length !== 1) throw Error();
  return polls[0].state;
};
const busy = async (client) =>
  (await client.threads.list({ includeHidden: true, limit: Number.MAX_SAFE_INTEGER })).some(
    ({ status, activity }) =>
      ["active", "starting"].includes(status) ||
      activity?.activeBackgroundAgentCount ||
      activity?.activeBackgroundCommandCount ||
      activity?.activeWorkflowCount,
  );

export async function switches(authorized) {
  const client = authorized ? new BBSdk({ baseUrl: url, fetch: authorized }) : sdk;
  const [action, saved] = process.argv.slice(3);
  const limit = "concurrency-limit";
  const jobs = "automations";
  const { plugins } = await client.plugins.list();
  const on = (id) => plugins.find((p) => p.id === id).enabled;
  const enable = async (pluginId, enabled) => {
    if (enabled !== on(pluginId))
      await client.plugins[enabled ? "enable" : "disable"]({ pluginId });
  };
  const get = () => rpc("getConfiguration", null, limit, client);
  if (action === "original") {
    const bots = on("1ma-bots");
    const mode = authorized ? "polling" : await state();
    if (!["polling", "paused"].includes(mode)) throw Error();
    const paused = mode === "paused";
    return { bots, paused, jobs: on(jobs), enabled: on(limit) };
  }
  const original = JSON.parse(saved);
  if (action === "limit") {
    if (original.bots) await intake(true, client);
    await enable(limit, true);
    return (await get()).globalLimit;
  }
  if (action === "putback" || action === "hold") {
    const back = action === "putback";
    if ("limit" in original) {
      await enable(limit, true);
      const { hostOverrides } = await get();
      const globalLimit = back ? original.limit : 0;
      await rpc("setConfiguration", { globalLimit, hostOverrides }, limit, client);
    }
    if (back) {
      if (!original.enabled && (on(limit) || "limit" in original))
        await client.plugins.disable({ pluginId: limit });
      if (original.jobs) await enable(jobs, true);
      if (original.bots) await intake(original.paused, client);
      return true;
    }
  }
  if (on(jobs)) {
    const call = (method, input) => rpc("automations_" + method, input, jobs, client);
    const { automations } = await call("overview", null);
    for (const { project, automation } of automations) {
      if (automation.execution?.mode !== "script") continue;
      const ids = { projectId: project.id, automationId: automation.id };
      let cursor;
      do {
        const page = await call("runs", { ...ids, cursor });
        if (page.runs.some((run) => run.status === "running")) return false;
        cursor = page.nextCursor;
      } while (cursor);
    }
    await enable(jobs, false);
  }
  return !(await busy(client));
}
const action = process.argv[2];
if (action === "switches") {
  if (import.meta.main) console.log(JSON.stringify(await switches()));
} else if (action === "state") {
  console.log(await state());
} else if (action === "pause") {
  await intake(true);
  while (await busy(sdk)) await sleep(1000);
} else {
  const response = await fetch(url + "/health", { signal: AbortSignal.timeout(3000) });
  if (!response.ok) throw Error();
  if (action === "ready") {
    if ((await state()) !== "paused") throw Error();
  } else if (action === "reopen") {
    // The old release must keep serving even during an external outage.
    await intake(false);
  } else if (action === "resume") {
    await intake(false);
    for (;;) {
      const status = await state();
      if (status === "polling") break;
      if (status !== "starting" && status !== "network") throw Error();
      await sleep(500);
    }
  } else throw Error();
}
