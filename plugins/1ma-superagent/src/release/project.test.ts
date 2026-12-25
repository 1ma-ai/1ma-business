import { expect, it } from "vitest";
import { strings } from "../../strings.js";
import { projectOf } from "./project.js";

const row = (id: string, gitRemoteUrl: string | null, path: string) => ({
  id,
  gitRemoteUrl,
  sources: [{ hostId: "host_a", path }],
});
const projects = [
  row("app", "https://github.com/example/app.git", "/work/app"),
  row("site", "https://github.com/example/site.git", "/work/site"),
];
const target = { repo: "example/app", repoPath: "/clones/app" };

it("takes the project the target names before any other", () => {
  expect(projectOf(projects, "host_a", target)?.id).toBe("app");
  expect(projectOf(projects, "host_a", { ...target, projectId: "site" })?.id).toBe("site");
});

it("finds no other project for a named one that is gone", () => {
  expect(projectOf(projects, "host_a", { ...target, projectId: "gone" })).toBeUndefined();
});

it("falls back to the folder, then the repository, then the folder above", () => {
  const other = { repo: "example/other", repoPath: "/work/site" };
  expect(projectOf(projects, "host_a", other)?.id).toBe("site");
  expect(projectOf(projects, "host_a", { ...other, repoPath: "/work/site/deep" })?.id).toBe("site");
  expect(projectOf(projects, "host_b", { ...other, repoPath: "/work/site/deep" })).toBeUndefined();
});

it("tells a helper in another repository's project to work in its own clone", () => {
  const own = strings.helperPrompt("example/app", 7, "abc", "[]", false);
  const foreign = strings.helperPrompt("example/app", 7, "abc", "[]", true);
  expect(own).not.toContain("holds another repository");
  expect(foreign).toContain("holds another repository");
  expect(foreign).toContain("git clone --recurse-submodules https://github.com/example/app.git");
  expect(foreign).toContain("checkout");
});

it("sends a helper whose branch another worktree uses to its own clone", () => {
  const own = strings.helperPrompt("example/app", 7, "abc", "[]", false);
  expect(own).toMatch(/another worktree uses the branch.*change nothing in it.*git clone/);
  expect(own).not.toContain("is gone");
});
