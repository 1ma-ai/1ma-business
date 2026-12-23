import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { mkdirSync, readFileSync, statSync, writeFileSync } from "node:fs";
import { networkInterfaces } from "node:os";
import { join, resolve } from "node:path";
import { setTimeout as sleep } from "node:timers/promises";
import { BBSdk } from "bb-app";
import { provider, servicePath } from "./provider.mjs";
import { json } from "./manifest.mjs";
import { person } from "./person.mjs";
import { checkPolicy, checkRoutes, disabled, pluginsReady } from "./policy.mjs";

const root = import.meta.dirname;
const url = "http://127.0.0.1:38886";
const pluginId = "1ma-auto-updates";

async function configure(sdk, plugins, agents) {
  await sdk.plugins.updateSettings({
    pluginId: "provider-acp",
    values: { customAgents: JSON.stringify(agents) },
  });
  const { generalSettings } = await sdk.system.config();
  await sdk.system.updateGeneralSettings({
    ...generalSettings,
    idleProviderSessionTimeoutMinutes: 5,
    localNetworkEnabled: false,
    machineServerUrl: null,
    machineGitCredentialsEnabled: false,
  });
  await sdk.system.updateExperiments({
    serverRoutes: true,
    mcpGateway: false,
    pluginUpdates: false,
  });
  await sdk.experimental_access.setRequireSignIn({ enabled: true });
  await sdk.system.experimental_setAppUpdateAuto({ enabled: false });
  await sdk.plugins.updateSettings({
    pluginId,
    values: { providers: false, plugins: false, otherPlugins: false },
  });
  for (const id of disabled) {
    if (plugins.get(id)?.enabled) await sdk.plugins.disable({ pluginId: id });
  }
}

async function running(sdk, manifest, child) {
  const deadline = Date.now() + 150000;
  let waiting = "server";
  while (Date.now() < deadline) {
    if (child.exitCode !== null || child.signalCode !== null)
      throw new Error("launcher exited during startup");
    if (
      await fetch(url + "/health", { signal: AbortSignal.timeout(2000) }).then(
        (res) => res.ok,
        () => false,
      )
    ) {
      const { plugins } = await sdk.plugins.list();
      const byId = new Map(plugins.map((p) => [p.id, p]));
      if (pluginsReady(byId, manifest.embedded)) {
        if ((await sdk.hosts.list()).some((host) => host.status === "connected")) return byId;
        waiting = "connected host";
      } else {
        waiting =
          "plugin startup " +
          plugins
            .filter((p) => p.enabled && p.status !== "running")
            .map((p) => p.id + "=" + p.status)
            .join(", ");
      }
    }
    await sleep(500);
  }
  throw new Error("timeout waiting for " + waiting);
}

function serve(home, extra, stdio = "inherit") {
  const child = spawn(
    process.execPath,
    [
      join(root, "node_modules/bb-app/dist/bb-app.js"),
      "--data-dir",
      join(home, "data"),
      "--server-bind-host",
      "127.0.0.1",
      "--server-port",
      "38886",
      "--host-daemon-port",
      "38896",
      "--no-in-app-updates",
      "--bundled",
    ],
    {
      cwd: home,
      stdio,
      env: {
        HOME: home,
        PATH: servicePath,
        BB_TELEMETRY: "false",
        BB_SKIP_ONBOARDING: "1",
        ...extra,
      },
    },
  );
  const done = new Promise((resolveExit) => child.once("exit", resolveExit));
  const terminate = () => child.kill("SIGTERM");
  for (const signal of ["SIGTERM", "SIGINT"]) process.once(signal, terminate);
  async function stop() {
    terminate();
    const timeout = setTimeout(() => child.kill("SIGKILL"), 20000);
    await done;
    clearTimeout(timeout);
    for (const signal of ["SIGTERM", "SIGINT"]) process.off(signal, terminate);
  }
  return { child, done, stop };
}

export async function launch(mode, home, providerFile = join(root, "cloud/worker/provider.json")) {
  assert.notEqual(process.getuid(), 0);
  assert.ok(["bootstrap", "start"].includes(mode));
  const agents = provider(providerFile);
  process.umask(0o077);
  const data = join(home, "data");
  const marker = join(data, "company-ready");
  if (mode === "bootstrap") {
    // The settings API only exists after first start. Isolate that first listener.
    assert.deepEqual(Object.keys(networkInterfaces()), ["lo"]);
    mkdirSync(data);
  } else {
    assert.equal(readFileSync(marker, "utf8"), "configured\n");
    assert.ok(statSync(join(data, "bb.db")).size > 0);
  }
  Object.assign(process.env, {
    HOME: home,
    BB_SERVER_URL: url,
    BB_DATA_DIR: data,
    PATH: servicePath,
  });
  const manifest = json(join(root, "manifest.json"));
  const sdk = new BBSdk({ baseUrl: url });
  const { child, done, stop } = serve(
    home,
    process.env.E2E_TELEGRAM_API_BASE
      ? { E2E_TELEGRAM_API_BASE: process.env.E2E_TELEGRAM_API_BASE }
      : {},
  );
  try {
    let plugins = await running(sdk, manifest, child);
    if (mode === "bootstrap") {
      await configure(sdk, plugins, agents);
      plugins = await running(sdk, manifest, child);
    }
    const saved = await sdk.plugins.getSettings({ pluginId: "provider-acp" });
    assert.deepEqual(JSON.parse(saved.values.customAgents), agents);
    const config = await sdk.system.config();
    checkPolicy(
      config,
      await sdk.system.appUpdate(),
      (await sdk.plugins.getSettings({ pluginId })).values,
    );
    assert.equal(config.serverAccess.localNetwork.bindHost, "127.0.0.1");
    assert.equal(plugins.has("connect"), false);
    for (const id of disabled) assert.ok(!plugins.get(id)?.enabled, id);
    for (const id of manifest.embedded) {
      const plugin = plugins.get(id);
      assert.equal(plugin.source, "builtin:" + id);
      assert.equal(plugin.version, manifest.plugins[id]);
    }
    await checkRoutes(url, plugins);
    if (mode === "bootstrap") {
      await stop();
      writeFileSync(marker, "configured\n", { flag: "wx" });
    }
    console.log("Company policy verified", mode);
    return { sdk, done, stop };
  } catch (error) {
    await stop();
    throw error;
  }
}

if (import.meta.main) {
  const [mode, folder] = process.argv.slice(2);
  const home = resolve(folder);
  const { done } = await (mode === "person"
    ? person(home, { serve, url, pluginId })
    : launch(mode, home));
  process.exitCode = (await done) ?? 1;
}
