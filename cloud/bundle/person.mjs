import { existsSync, mkdirSync, readFileSync, renameSync, writeFileSync } from "node:fs";
import { basename, join } from "node:path";
import { setTimeout as sleep } from "node:timers/promises";
import { BBSdk } from "bb-app";
import { disabled, socketStatus } from "./policy.mjs";

const providers = "provider-acp";
export const agent = {
  id: "opencode",
  displayName: "OpenCode",
  command: "/opt/1ma/cloud/people/agent",
  args: ["acp"],
};
const providerId = "acp-" + agent.id;

// The journal belongs to the company. It gets these fixed sentences and
// nothing else: an error's own text can quote the person's 1ma.
const say = (line) => console.error("1ma: " + line);
class Stopped extends Error {}
const reason = (error) =>
  error instanceof Stopped
    ? error.message
    : "unexpected failure" + (/^[A-Z]{3,20}$/.test(error?.code) ? " " + error.code : "");

async function until(ms, check) {
  const end = Date.now() + ms;
  for (;;) {
    let failure;
    try {
      const value = await check();
      if (value) return value;
    } catch (error) {
      if (error instanceof Stopped) throw error;
      failure = error;
    }
    if (Date.now() >= end) throw failure ?? new Error("timeout");
    await sleep(500);
  }
}

// bb lets these two files override the environment of its start. The address
// decides which Host bb answers to, so it is ours; the rest is the person's.
export function dropAddress(data) {
  for (const [name, section] of [
    ["config.json", "config"],
    ["env.json", "env"],
  ]) {
    const file = join(data, name);
    if (!existsSync(file)) continue;
    const saved = JSON.parse(readFileSync(file, "utf8"));
    if (saved?.[section]?.BB_APP_URL === undefined) continue;
    delete saved[section].BB_APP_URL;
    writeFileSync(file + ".tmp", JSON.stringify(saved, null, 2) + "\n");
    renameSync(file + ".tmp", file);
  }
}

export function withAgent(setting) {
  let saved = [];
  try {
    saved = JSON.parse(setting);
  } catch {
    /* empty or broken */
  }
  if (!Array.isArray(saved)) saved = [];
  return [agent, ...saved.filter((entry) => entry?.id !== agent.id)];
}

async function general(sdk, change) {
  const { generalSettings } = await sdk.system.config();
  await sdk.system.updateGeneralSettings({ ...generalSettings, ...change });
}

const plugin = async (sdk, id) => (await sdk.plugins.list()).plugins.find((p) => p.id === id);

// bb adds the settings and the provider of a plugin while it loads, so a call
// can come too early. Every call here can be repeated. A first message sent
// before our agent lists its model fails, so the start waits for the list.
export const model = (sdk) =>
  until(60000, async () => {
    if (!(await plugin(sdk, providers)).enabled) await sdk.plugins.enable({ pluginId: providers });
    const { values } = await sdk.plugins.getSettings({ pluginId: providers });
    const customAgents = JSON.stringify(withAgent(values.customAgents));
    if (customAgents !== values.customAgents)
      await sdk.plugins.updateSettings({ pluginId: providers, values: { customAgents } });
    await sdk.providers.setEnabled({ providerId, enabled: true });
    const { models, modelLoadError } = await sdk.providers.models({ providerId });
    return !modelLoadError && models.length > 0;
  });

const always = (updater) => ({
  "sign-in required": async (sdk) => {
    await sdk.system.updateExperiments({ serverRoutes: true });
    await sdk.experimental_access.setRequireSignIn({ enabled: true });
  },
  "updates off": async (sdk) => {
    await sdk.system.updateExperiments({ pluginUpdates: false });
    await sdk.system.experimental_setAppUpdateAuto({ enabled: false });
    if ((await plugin(sdk, updater))?.enabled)
      await sdk.plugins.updateSettings({
        pluginId: updater,
        values: { providers: false, plugins: false, otherPlugins: false },
      });
  },
  "idle sessions closed": (sdk) => general(sdk, { idleProviderSessionTimeoutMinutes: 5 }),
  "company model": model,
});
const once = {
  "unused plugins off": async (sdk) => {
    const { plugins } = await sdk.plugins.list();
    for (const { id, enabled } of plugins)
      if (enabled && disabled.includes(id)) await sdk.plugins.disable({ pluginId: id });
  },
  "company model by default": (sdk) => general(sdk, { defaultProviderId: providerId }),
};

export async function apply(sdk, steps) {
  let complete = true;
  for (const [name, step] of Object.entries(steps)) {
    try {
      await step(sdk);
    } catch {
      complete = false;
      say("not applied: " + name);
    }
  }
  return complete;
}

export async function checkAnonymous(base, ms = 30000) {
  await until(ms, async () => {
    const res = await fetch(base + "/api/v1/threads", {
      redirect: "manual",
      signal: AbortSignal.timeout(5000),
    });
    await res.body?.cancel();
    if (res.status !== 401 || (await socketStatus(base)) !== 401)
      throw new Stopped("a request without a sign-in was not refused");
    return true;
  }).catch((error) => {
    throw error instanceof Stopped ? error : new Stopped("the sign-in check got no answer");
  });
}

async function configure(home, child, { url, pluginId }) {
  const sdk = new BBSdk({ baseUrl: url });
  await until(150000, async () => {
    if (child.exitCode !== null || child.signalCode !== null)
      throw new Stopped("the server ended while it was starting");
    return (await fetch(url + "/health", { signal: AbortSignal.timeout(2000) })).ok;
  }).catch((error) => {
    throw error instanceof Stopped ? error : new Stopped("the server did not start in time");
  });
  await until(
    60000,
    async () => !(await sdk.plugins.list()).plugins.some((p) => p.status === "starting"),
  ).catch(() => say("some plugins are still starting"));
  await apply(sdk, always(pluginId));
  const marker = join(home, "data/1ma-defaults");
  if (!existsSync(marker) && (await apply(sdk, once))) writeFileSync(marker, "applied\n");
  await checkAnonymous(url);
}

// `service` is what service.mjs, which starts this, shares with the company mode.
export async function person(home, service) {
  let server;
  try {
    process.umask(0o077);
    const data = join(home, "data");
    mkdirSync(data, { recursive: true });
    try {
      dropAddress(data);
    } catch {
      say("not applied: address, a settings file is damaged");
    }
    const host = readFileSync("/etc/1ma-people/host", "utf8").trim();
    Object.assign(process.env, { HOME: home, BB_SERVER_URL: service.url, BB_DATA_DIR: data });
    server = service.serve(home, { BB_APP_URL: `https://${basename(home)}.${host}` }, "ignore");
    await configure(home, server.child, service);
    // /tmp is new at every start of the unit. The helper waits for this file.
    writeFileSync("/tmp/1ma-ready", "");
    return server;
  } catch (error) {
    say("stopped: " + reason(error));
    await server?.stop();
    process.exit(1);
  }
}
