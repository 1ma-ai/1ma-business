import type { BbPluginApi, PluginAgentToolResult } from "@get-bb/plugin-sdk";
import { z } from "zod";
import { strings } from "../strings.js";
import { addClaim, readClaims } from "./claims.js";
import { parsePullRequestUrl, repoFromRemoteUrl } from "./github/names.js";
import type { Checkout } from "./host-contract.js";
import { type RepoPolicy, isExcludedRepo, isWatchedRepo } from "./repos.js";
import { type MarkedWrite, unmarked } from "./relay/caller.js";

export const CLAIM_TOOL = "sa_claim_pr";

function refuse(text: string): PluginAgentToolResult {
  return { content: [{ type: "text", text }], isError: true };
}

export function registerClaimTool(
  bb: BbPluginApi,
  policy: () => RepoPolicy,
  onClaimed: (threadId: string) => void,
  inspect: (
    hostId: string,
    input: { environmentPath: string; checkout: string; projectPaths: string[] },
    signal: AbortSignal,
  ) => Promise<Checkout | null>,
  pullHead: (
    hostId: string,
    pull: { repo: string; number: number },
    signal: AbortSignal,
  ) => Promise<string | null>,
  now: () => number = Date.now,
  marked: MarkedWrite = unmarked,
): void {
  bb.agents.registerTool({
    name: CLAIM_TOOL,
    description: strings.claimToolDescription,
    presentation: {
      label: { pending: strings.claimPending, completed: strings.claimCompleted },
      icon: { glyph: "GitPullRequest" },
    },
    parameters: z
      .object({ url: z.string().min(1).max(300), checkout: z.string().min(1).max(4096).optional() })
      .strict(),
    async execute({ url, checkout }, ctx) {
      const ref = parsePullRequestUrl(url);
      if (ref === null)
        return refuse("Pass the pull request URL, like https://github.com/owner/name/pull/12.");
      const project = await bb.sdk.projects.get({ projectId: ctx.projectId, signal: ctx.signal });
      const thread = await bb.sdk.threads.get({ threadId: ctx.threadId, signal: ctx.signal });
      const environment =
        thread.environmentId === null
          ? null
          : await bb.sdk.environments.get({
              environmentId: thread.environmentId,
              signal: ctx.signal,
            });
      let projectRepo = repoFromRemoteUrl(project.gitRemoteUrl);
      let branch = environment?.branchName ?? null;
      let checkoutRepo = projectRepo;
      let checkoutHead: string | null = null;
      const fromCheckout = project.gitRemoteUrl === null || checkout !== undefined;
      if (fromCheckout) {
        const storage = await bb.sdk.threads
          .storageLocation({ threadId: ctx.threadId, signal: ctx.signal })
          .catch(() => null);
        const confirmed = environment?.path
          ? await inspect(
              environment.hostId,
              {
                environmentPath: environment.path,
                checkout: checkout ?? ".",
                projectPaths: [
                  ...project.sources
                    .filter((source) => source.hostId === environment.hostId)
                    .map((source) => source.path)
                    .slice(0, 31),
                  ...(storage?.hostId === environment.hostId ? [storage.storageRootPath] : []),
                ],
              },
              ctx.signal,
            )
          : null;
        if (confirmed === null) return refuse(strings.claimNeedsCheckout);
        checkoutRepo = repoFromRemoteUrl(confirmed.origin);
        if (project.gitRemoteUrl === null) projectRepo = checkoutRepo;
        branch = confirmed.branch;
        checkoutHead = confirmed.head;
      }
      const current = policy();
      if (isExcludedRepo(current, projectRepo)) {
        return refuse("This project is excluded from the superagent; nothing was claimed.");
      }
      if (
        !isWatchedRepo(current, projectRepo) ||
        !isWatchedRepo(current, ref.repo) ||
        checkoutRepo !== ref.repo
      ) {
        return refuse(
          fromCheckout
            ? strings.claimCheckoutMismatch(ref.repo)
            : `This chat's project is not ${ref.repo}, a watched repository; nothing was claimed. If you worked in a clone of ${ref.repo}, pass its folder as checkout.`,
        );
      }
      // The pass drops a claim made off the pull request's branch, and none comes from `main`.
      if (!branch || branch === "main") return refuse(strings.claimNeedsBranch);
      // The project says nothing about a chat's work in another repository, and a branch name alone
      // may stand on no commit or on other work.
      if (projectRepo !== ref.repo && environment) {
        const head = await pullHead(environment.hostId, ref, ctx.signal);
        if (head === null) return refuse(strings.claimHeadUnread(ref.repo));
        if (checkoutHead !== head) return refuse(strings.claimHeadMismatch);
      }
      const existing = readClaims(
        await bb.sdk.threads.getPluginMetadata({ threadId: ctx.threadId, signal: ctx.signal }),
      );
      const settled = policy();
      if (!isWatchedRepo(settled, projectRepo) || !isWatchedRepo(settled, ref.repo))
        return refuse("The superagent's settings changed during the claim; nothing was claimed.");
      await marked(ctx.threadId, () =>
        bb.sdk.threads.updatePluginMetadata({
          threadId: ctx.threadId,
          set: {
            claims: addClaim(existing, {
              repo: ref.repo,
              number: ref.number,
              branch,
              ...(fromCheckout ? { checkoutConfirmed: true } : {}),
              claimedAt: now(),
            }),
          },
        }),
      );
      onClaimed(ctx.threadId);
      return `Claimed ${ref.repo}#${ref.number} for this chat on branch ${branch}. The superagent checks the claim against GitHub on its next pass and drops it if that is not the pull request's branch; then claim again with checkout.`;
    },
  });
}

export function claimSelection(
  policy: RepoPolicy,
  gitRemoteUrl: string | null,
  watchedFolder = false,
): { tools: string[]; instructions?: string } {
  const repo = repoFromRemoteUrl(gitRemoteUrl);
  if (!(gitRemoteUrl === null && watchedFolder) && !isWatchedRepo(policy, repo))
    return { tools: [] };
  return { tools: [CLAIM_TOOL], instructions: strings.claimInstruction };
}
