import type { Checked, Saved } from "./contract.js";

export interface Picked {
  /** In the company folder. */
  path: string;
  file: File;
}
export interface Conflict extends Picked {
  saved: Saved;
}
export interface NotAdded {
  path: string;
  code: string;
}
/** What the person sees and what goes over the wire; the page gives both. */
export interface UploadSteps {
  check(files: { path: string; size: number }[]): Promise<Checked[]>;
  send(file: Picked, from: string | undefined): Promise<Checked>;
  replace(files: Conflict[]): Promise<boolean>;
  progress(now: number, all: number): void;
}

/** One person's choice of files: asks once about what exists, saves the rest, names what stayed out. */
export async function upload(picked: Picked[], steps: UploadSteps) {
  const notAdded: NotAdded[] = [];
  let waiting: (Picked & { from?: string })[] = [];
  let conflicts: Conflict[] = [];
  let saved = 0;
  let sent = 0;
  let down = false;

  const sort = (file: Picked, answer: Checked, fine: () => void) => {
    if (answer.code === undefined) fine();
    else if ("version" in answer)
      conflicts.push({ path: file.path, file: file.file, saved: answer });
    else if (answer.code !== "skipped") notAdded.push({ path: file.path, code: answer.code });
    // No answer to this one means none to the next: the rest is named, not tried.
    down ||= answer.code === "unavailable";
  };

  const answers = await steps.check(picked.map(({ path, file }) => ({ path, size: file.size })));
  picked.forEach((file, index) => sort(file, answers[index]!, () => waiting.push(file)));

  while (waiting.length || conflicts.length) {
    if (conflicts.length) {
      const asked = conflicts;
      conflicts = [];
      // Holds for the versions shown: if someone saves in between, it is asked again.
      if (await steps.replace(asked))
        waiting.push(...asked.map((file) => ({ ...file, from: file.saved.version })));
    }
    const now = waiting;
    waiting = [];
    const all = sent + now.length;
    for (const file of now) {
      steps.progress(++sent, all);
      const answer = down ? { code: "unavailable" } : await steps.send(file, file.from);
      sort(file, answer, () => saved++);
    }
  }
  return { saved, notAdded };
}
