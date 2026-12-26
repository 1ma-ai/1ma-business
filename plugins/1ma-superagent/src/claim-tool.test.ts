import {
  createFakePluginHost,
  makePluginAgentConfigurationContext,
  makeThreadResponse,
} from "@get-bb/plugin-sdk/testing";
import { describe, expect, it, vi } from "vitest";
import { PASS_SCHEDULE_NAME, RELAY_SCHEDULE_NAME, createPlugin } from "../server.js";
import { CLAIM_TOOL } from "./claim-tool.js";

const REPOS = JSON.stringify([
  { repo: "example/app", accounts: { mac: ["mac-bot"] } },
  { repo: "example/site" },
  { repo: "example/private" },
]);

const HEAD = "a".repeat(40);
const PULL = {
  number: 7,
  state: "open",
  merged: false,
  draft: true,
  mergeable_state: "clean",
  merge_commit_sha: null,
  head: { sha: HEAD },
  base: { ref: "main" },
};

async function setup(
  remoteUrl: string | null,
  rootRepo = false,
  extra: {
    settings?: Record<string, string>;
    fetch?: typeof fetch;
    branchName?: string | null;
    storageHost?: string;
    checkoutHead?: string | null;
    gh?: { status: "ok"; body: string } | { status: "error"; message: string };
  } = {},
) {
  const metadata: Record<string, unknown> = {};
  const reading = { during: async () => {} };
  const { bb, harness } = createFakePluginHost({
    pluginId: "1ma-superagent",
    settings: { repos: REPOS, excludedRepos: "example/private", ...extra.settings },
    experimental_callHostRpc: ({ method, hostId, input }) => {
      expect(hostId).toBe("host_folder");
      if (method === "checkoutOrigins") {
        return JSON.stringify(input).includes("/empty") ? [] : ["https://github.com/example/app"];
      }
      if (method === "gh") {
        expect(input).toEqual({ op: "pull", repo: "example/site", number: 7 });
        return extra.gh ?? { status: "ok", body: JSON.stringify(PULL) };
      }
      expect(method).toBe("inspectCheckout");
      const head = extra.checkoutHead === undefined ? HEAD : extra.checkoutHead;
      const { environmentPath, checkout } = input as { environmentPath: string; checkout: string };
      expect(environmentPath).toBe("/folder");
      expect(input).toMatchObject({ projectPaths: ["/project", "/storage/thr_1"] });
      if (checkout === ".")
        return rootRepo
          ? { origin: "https://github.com/example/app", branch: "feat-a", head }
          : null;
      if (checkout === "detached")
        return { origin: "https://github.com/example/app", branch: null, head };
      if (checkout === "on-main")
        return { origin: "https://github.com/example/app", branch: "main", head };
      return {
        origin: `https://github.com/example/${checkout}`,
        branch: checkout === "app" ? "feat-a" : checkout === "site" ? "feat-b" : null,
        head,
      };
    },
    sdk: {
      projects: {
        list: async () =>
          ["folder", "empty"].map((name) => ({
            id: name,
            gitRemoteUrl: null,
            sources: [{ hostId: "host_folder", path: "/" + name }],
          })),
        get: async () => ({
          id: "proj_app",
          gitRemoteUrl: remoteUrl,
          sources: [
            { hostId: "host_folder", path: "/project" },
            { hostId: "host_other", path: "/elsewhere" },
          ],
        }),
      },
      threads: {
        get: async () => makeThreadResponse({ id: "thr_1", environmentId: "env_1" }),
        storageLocation: async ({ threadId }) => ({
          hostId: extra.storageHost ?? "host_folder",
          storageRootPath: `/storage/${threadId}`,
        }),
        getPluginMetadata: async () => {
          await reading.during();
          return metadata;
        },
        updatePluginMetadata: async (args: { set?: Record<string, unknown> }) =>
          Object.assign(metadata, args.set),
        list: async () => [],
        experimental_listPluginMetadata: async ({ threadIds }) => ({
          threads: threadIds.map((threadId) => ({ threadId, metadata })),
        }),
      },
      environments: {
        list: async () => [],
        get: async () => ({
          id: "env_1",
          branchName: extra.branchName === undefined ? "feature/x" : extra.branchName,
          path: "/folder",
          hostId: "host_folder",
        }),
      },
    },
  });
  await createPlugin({
    executors: () => [],
    gh: () => async () => ({ status: "error", message: "unused" }),
    ...(extra.fetch ? { fetch: extra.fetch } : {}),
  })(bb);
  return { harness, metadata, reading };
}

function configure(gitRemoteUrl: string | null) {
  return makePluginAgentConfigurationContext({ project: { gitRemoteUrl } });
}

describe("sa_claim_pr", () => {
  it("brings a claim made while this server had no token to the control once it calls in", async () => {
    const bodies: unknown[] = [];
    const fetch = vi.fn(async (_url: string | URL | Request, init?: RequestInit) => {
      bodies.push(JSON.parse(String(init?.body)));
      return new Response("busy", { status: 503 });
    });
    const { harness } = await setup("https://github.com/example/app.git", false, {
      settings: {
        role: "executor",
        serverName: "mac",
        peerTransport: "relay",
        controlServerUrl: "http://192.0.2.10:38886",
      },
      fetch: fetch as typeof globalThis.fetch,
    });
    await harness.behavior.callAgentTool(
      CLAIM_TOOL,
      { url: "https://github.com/example/app/pull/7" },
      { threadId: "thr_1", projectId: "proj_app" },
    );
    await harness.behavior.runSchedule(RELAY_SCHEDULE_NAME);
    expect(fetch).not.toHaveBeenCalled();
    await harness.behavior.setSettings({ controlToken: "k".repeat(40) });
    await harness.behavior.runSchedule(RELAY_SCHEDULE_NAME);
    expect(bodies[0]).toMatchObject({
      metadata: {
        read: ["thr_1"],
        rows: [{ threadId: "thr_1", metadata: { claims: [{ repo: "example/app", number: 7 }] } }],
      },
      dirty: [{ threadId: "thr_1" }],
    });
    await harness.lifecycle.dispose();
  });

  it("records the claim with the chat's branch in the chat's metadata", async () => {
    const { harness, metadata } = await setup("https://github.com/example/app.git");
    const result = await harness.behavior.callAgentTool(
      CLAIM_TOOL,
      { url: "https://github.com/example/app/pull/7" },
      { threadId: "thr_1", projectId: "proj_app" },
    );
    expect(JSON.stringify(result)).toContain("Claimed example/app#7");
    expect(metadata).toEqual({
      claims: [
        { repo: "example/app", number: 7, branch: "feature/x", claimedAt: expect.any(Number) },
      ],
    });
    await harness.lifecycle.dispose();
  });

  it.each(["main", "feature/x", null])(
    "records the branch of the passed checkout when the environment is on %s",
    async (branchName) => {
      const { harness, metadata } = await setup("https://github.com/example/app.git", false, {
        branchName,
      });
      await harness.behavior.callAgentTool(
        CLAIM_TOOL,
        { url: "https://github.com/example/app/pull/7", checkout: "app" },
        { threadId: "thr_1", projectId: "proj_app" },
      );
      expect(metadata.claims).toMatchObject([{ repo: "example/app", number: 7, branch: "feat-a" }]);
      await harness.lifecycle.dispose();
    },
  );

  it.each([
    ["feature/x", "on-main", "nothing was claimed"],
    ["feature/x", "detached", "nothing was claimed"],
    ["feature/x", "site", "watched repository"],
    ["feature/x", ".", "Pass checkout"],
    ["main", undefined, "nothing was claimed"],
    [null, undefined, "nothing was claimed"],
  ])("writes no claim with the environment on %s and checkout %s", async (...row) => {
    const [branchName, checkout, problem] = row;
    const { harness, metadata } = await setup("https://github.com/example/app.git", false, {
      branchName,
    });
    const result = await harness.behavior.callAgentTool(
      CLAIM_TOOL,
      { url: "https://github.com/example/app/pull/7", ...(checkout ? { checkout } : {}) },
      { threadId: "thr_1", projectId: "proj_app" },
    );
    expect(result).toMatchObject({ isError: true });
    expect(JSON.stringify(result)).toContain(problem);
    expect(metadata).toEqual({});
    await harness.lifecycle.dispose();
  });

  it("writes no claim when the project is excluded while the claim is being prepared", async () => {
    const { harness, metadata, reading } = await setup("https://github.com/example/app.git");
    reading.during = () =>
      harness.behavior.setSettings({ excludedRepos: "example/private, example/app" });
    const result = await harness.behavior.callAgentTool(
      CLAIM_TOOL,
      { url: "https://github.com/example/app/pull/7" },
      { threadId: "thr_1", projectId: "proj_app" },
    );
    expect(result).toMatchObject({ isError: true });
    expect(metadata).toEqual({});
    await harness.lifecycle.dispose();
  });

  it("refuses a PR of another repository than the chat's project", async () => {
    const { harness, metadata } = await setup("https://github.com/example/app.git");
    const result = await harness.behavior.callAgentTool(
      CLAIM_TOOL,
      { url: "https://github.com/example/other/pull/7" },
      { threadId: "thr_1", projectId: "proj_app" },
    );
    expect(result).toMatchObject({ isError: true });
    expect(metadata).toEqual({});
    await harness.lifecycle.dispose();
  });

  it("claims a PR of a second watched repository from a clone in the task's own storage", async () => {
    const { harness, metadata } = await setup("https://github.com/example/app.git");
    await harness.behavior.callAgentTool(
      CLAIM_TOOL,
      { url: "https://github.com/example/site/pull/7", checkout: "site" },
      { threadId: "thr_1", projectId: "proj_app" },
    );
    expect(metadata.claims).toEqual([
      {
        repo: "example/site",
        number: 7,
        branch: "feat-b",
        checkoutConfirmed: true,
        claimedAt: expect.any(Number),
      },
    ]);
    await harness.lifecycle.dispose();
  });

  it.each([
    ["an empty Git directory", { checkoutHead: null }, "not on the pull request's commit"],
    [
      "a branch of unrelated work",
      { checkoutHead: "b".repeat(40) },
      "not on the pull request's commit",
    ],
    ["GitHub out of reach", { gh: { status: "error", message: "down" } as const }, "GitHub"],
    ["an answer without a head", { gh: { status: "ok", body: "{}" } as const }, "GitHub"],
  ])("refuses a second repository's PR with %s", async (_name, extra, problem) => {
    const { harness, metadata } = await setup("https://github.com/example/app.git", false, extra);
    const result = await harness.behavior.callAgentTool(
      CLAIM_TOOL,
      { url: "https://github.com/example/site/pull/7", checkout: "site" },
      { threadId: "thr_1", projectId: "proj_app" },
    );
    expect(result).toMatchObject({ isError: true });
    expect(JSON.stringify(result)).toContain(problem);
    expect(metadata).toEqual({});
    await harness.lifecycle.dispose();
  });

  it.each([
    ["https://github.com/example/app.git", "site", undefined, "checkout"],
    ["https://github.com/example/app.git", "site", "app", "watched repository"],
    ["https://github.com/example/app.git", "other", "other", "watched repository"],
    ["https://github.com/example/app.git", "private", "private", "watched repository"],
    ["https://github.com/example/other.git", "site", "site", "watched repository"],
    ["https://github.com/example/private.git", "site", "site", "excluded"],
  ])("project %s, PR of %s, checkout %s: refused", async (remote, repo, checkout, problem) => {
    const { harness, metadata } = await setup(remote);
    const result = await harness.behavior.callAgentTool(
      CLAIM_TOOL,
      { url: `https://github.com/example/${repo}/pull/7`, ...(checkout ? { checkout } : {}) },
      { threadId: "thr_1", projectId: "proj_app" },
    );
    expect(result).toMatchObject({ isError: true });
    expect(JSON.stringify(result)).toContain(problem);
    expect(metadata).toEqual({});
    await harness.lifecycle.dispose();
  });

  it("refuses a claim from a chat of an excluded project", async () => {
    const { harness, metadata } = await setup("https://github.com/example/private.git");
    const result = await harness.behavior.callAgentTool(
      CLAIM_TOOL,
      { url: "https://github.com/example/private/pull/7" },
      { threadId: "thr_1", projectId: "proj_app" },
    );
    expect(result).toMatchObject({ isError: true });
    expect(metadata).toEqual({});
    await harness.lifecycle.dispose();
  });
});

describe("claim instructions", () => {
  it("go only to chats of watched projects, never to excluded ones, and stay short", async () => {
    const { harness } = await setup(null);
    const watched = await harness.behavior.resolveAgentConfiguration(
      configure("git@github.com:example/app.git"),
    );
    expect(watched.tools.map((tool) => (typeof tool === "string" ? tool : tool.name))).toEqual([
      "sa_review_reply",
      CLAIM_TOOL,
    ]);
    expect(watched.instructions?.length ?? 0).toBeGreaterThan(0);
    expect(watched.instructions?.length ?? 0).toBeLessThanOrEqual(300);
    const others = await Promise.all(
      ["https://github.com/example/private.git", "https://github.com/example/other.git", null].map(
        (remote) => harness.behavior.resolveAgentConfiguration(configure(remote)),
      ),
    );
    for (const other of others) {
      expect(other.tools).toEqual([]);
      expect(other.instructions ?? null).toBeNull();
    }
    await harness.lifecycle.dispose();
  });
});

describe("folder projects", () => {
  it("publishes completed sources when a slow source exhausts the refresh budget", async () => {
    const origin = "https://github.com/example/app";
    const budget = new AbortController();
    const calls: string[] = [];
    let slow = false;
    const { bb, harness } = createFakePluginHost({
      pluginId: "1ma-superagent",
      settings: { repos: REPOS },
      experimental_callHostRpc: ({ input }) => {
        const { environmentPath } = input as { environmentPath: string };
        calls.push(environmentPath);
        if (slow && environmentPath === "/slow") {
          budget.abort();
          throw budget.signal.reason;
        }
        return (slow ? environmentPath === "/first" : environmentPath === "/last") ? [origin] : [];
      },
      sdk: {
        projects: {
          list: async () =>
            ["first", "slow", "last"].map((id) => ({
              id,
              gitRemoteUrl: null,
              sources: [{ hostId: "host_folder", path: "/" + id }],
            })),
        },
      },
    });
    await createPlugin()(bb);
    const selection = (id: string) =>
      harness.behavior.resolveAgentConfiguration(
        makePluginAgentConfigurationContext({
          project: { id, gitRemoteUrl: null },
          host: { id: "host_folder" },
        }),
      );
    try {
      await harness.behavior.runSchedule(PASS_SCHEDULE_NAME);
      expect((await selection("first")).tools).toEqual([]);
      expect((await selection("last")).instructions).toContain("checkout");
      expect(
        (await selection("last")).tools.map((tool) =>
          typeof tool === "string" ? tool : tool.name,
        ),
      ).toEqual(["sa_review_reply", CLAIM_TOOL]);
      calls.length = 0;
      slow = true;
      const timeout = AbortSignal.timeout;
      using _timeoutMock = vi
        .spyOn(AbortSignal, "timeout")
        .mockImplementation((ms) => (ms === 30_000 ? budget.signal : timeout(ms)));
      await harness.behavior.runSchedule(PASS_SCHEDULE_NAME);
      expect(calls).toEqual(["/first", "/slow"]);
      expect((await selection("first")).instructions ?? "").toContain("checkout");
      expect((await selection("last")).instructions).toContain("checkout");
    } finally {
      await harness.lifecycle.dispose();
    }
  });

  it.each([
    ["app", "feat-a"],
    ["site", "feat-b"],
  ])("records the host-confirmed checkout of %s", async (checkout, branch) => {
    const { harness, metadata } = await setup(null);
    await harness.behavior.callAgentTool(
      CLAIM_TOOL,
      { url: `https://github.com/example/${checkout}/pull/7`, checkout },
      { threadId: "thr_1", projectId: "folder" },
    );
    expect(metadata.claims).toEqual([
      {
        repo: "example/" + checkout,
        number: 7,
        branch,
        checkoutConfirmed: true,
        claimedAt: expect.any(Number),
      },
    ]);
    await harness.lifecycle.dispose();
  });

  it.each([
    [undefined, "app", "checkout"],
    ["app", "site", "watched repository"],
    ["private", "private", "excluded"],
    ["other", "other", "watched repository"],
    ["detached", "app", "branch"],
    ["on-main", "app", "nothing was claimed"],
  ])("refuses checkout %s for %s", async (checkout, repo, problem) => {
    const { harness, metadata } = await setup(null);
    const result = await harness.behavior.callAgentTool(
      CLAIM_TOOL,
      { url: `https://github.com/example/${repo}/pull/7`, ...(checkout ? { checkout } : {}) },
      { threadId: "thr_1", projectId: "folder" },
    );
    expect(JSON.stringify(result)).toContain(problem);
    expect(result).toMatchObject({ isError: true });
    expect(metadata).toEqual({});
    await harness.lifecycle.dispose();
  });

  it("uses the environment root when it is a checkout and the parameter is omitted", async () => {
    const { harness, metadata } = await setup(null, true);
    await harness.behavior.callAgentTool(
      CLAIM_TOOL,
      { url: "https://github.com/example/app/pull/7" },
      { threadId: "thr_1", projectId: "folder" },
    );
    expect(metadata.claims).toMatchObject([
      { repo: "example/app", branch: "feat-a", checkoutConfirmed: true },
    ]);
    await harness.lifecycle.dispose();
  });

  it("offers claims only after discovering a watched checkout in the project", async () => {
    const { harness } = await setup(null);
    const selection = (id: string) =>
      harness.behavior.resolveAgentConfiguration(
        makePluginAgentConfigurationContext({
          project: { id, gitRemoteUrl: null },
          host: { id: "host_folder" },
        }),
      );
    expect((await selection("folder")).tools).toEqual([]);
    await harness.behavior.runSchedule(PASS_SCHEDULE_NAME);
    expect((await selection("folder")).instructions).toContain("checkout");
    expect((await selection("empty")).tools).toEqual([]);
    await harness.behavior.setSettings({ excludedRepos: "example/app" });
    expect((await selection("folder")).tools).toEqual([]);
    await harness.lifecycle.dispose();
  });
});
