import { pathToFileURL } from "node:url";

// The jobs each decision of the job `check` starts.
export const GROUPS = {
  company: ["company-files", "people"],
  bundle: [
    "company-build",
    "company-attest",
    "company-smoke",
    "company-people",
    "company-vm",
    "cloud-worker",
  ],
  superagent: ["superagent-e2e"],
};

// The one verdict of a CI run, by the `needs` context of its last job. A job that had to run must
// have passed; any other may only be skipped or pass.
export function problems(needs) {
  const { check } = needs;
  if (check?.result !== "success") return [`check is ${check?.result ?? "missing"}`];
  const found = [];
  for (const name of Object.keys(GROUPS))
    if (!["true", "false"].includes(check.outputs?.[name]))
      found.push(`check did not say whether ${name} has to run`);
  for (const [id, { result }] of Object.entries(needs))
    if (result !== "success" && result !== "skipped") found.push(`${id} is ${result}`);
  for (const [name, ids] of Object.entries(GROUPS))
    for (const id of check.outputs?.[name] === "true" ? ids : []) {
      const result = needs[id]?.result ?? "missing";
      if (result === "skipped" || result === "missing")
        found.push(`${id} had to run and was ${result}`);
    }
  return found;
}

if (import.meta.url === pathToFileURL(process.argv[1] ?? "").href) {
  const needs = JSON.parse(process.env.NEEDS);
  for (const [id, { result }] of Object.entries(needs)) console.log(`${id}: ${result}`);
  const found = problems(needs);
  for (const problem of found) console.log(`::error::${problem}`);
  if (found.length > 0) process.exit(1);
}
