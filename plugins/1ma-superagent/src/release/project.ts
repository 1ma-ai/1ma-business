import { repoFromRemoteUrl } from "../github/names.js";

interface ProjectRow {
  readonly id: string;
  readonly gitRemoteUrl: string | null;
  readonly sources: readonly { readonly hostId: string; readonly path: string }[];
}

export interface ProjectChoice {
  readonly projectId?: string | undefined;
  readonly repo: string;
  readonly repoPath: string;
}

// The project the target's tasks open in: the one it names, else the one that holds its clone.
export function projectOf<Row extends ProjectRow>(
  projects: readonly Row[],
  hostId: string,
  { projectId, repo, repoPath }: ProjectChoice,
): Row | undefined {
  if (projectId !== undefined) return projects.find((project) => project.id === projectId);
  const holds = (project: Row, matches: (path: string) => boolean) =>
    project.sources.some((source) => source.hostId === hostId && matches(source.path));
  return (
    projects.find((project) => holds(project, (path) => path === repoPath)) ??
    projects.find((project) => repoFromRemoteUrl(project.gitRemoteUrl) === repo) ??
    projects.find((project) => holds(project, (path) => repoPath.startsWith(path + "/")))
  );
}
