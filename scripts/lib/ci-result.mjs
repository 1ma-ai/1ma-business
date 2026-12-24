import { pathToFileURL } from "node:url";

// The one verdict of a CI run, by the `needs` context of its last job. A job that did not have to
// run is skipped; one skipped because another failed is caught by that other one.
export function problems(needs) {
  const { check } = needs;
  if (check?.result !== "success") return [`check is ${check?.result ?? "missing"}`];
  const found = [];
  for (const name of ["company", "superagent"])
    if (!["true", "false"].includes(check.outputs?.[name]))
      found.push(`check did not say whether ${name} has to run`);
  for (const [id, { result }] of Object.entries(needs))
    if (result !== "success" && result !== "skipped") found.push(`${id} is ${result}`);
  for (const [name, id] of [
    ["company", "company-files"],
    ["company", "people"],
    ["superagent", "superagent-e2e"],
  ])
    if (check.outputs?.[name] === "true" && needs[id]?.result === "skipped")
      found.push(`${id} had to run and was skipped`);
  return found;
}

if (import.meta.url === pathToFileURL(process.argv[1] ?? "").href) {
  const needs = JSON.parse(process.env.NEEDS);
  for (const [id, { result }] of Object.entries(needs)) console.log(`${id}: ${result}`);
  const found = problems(needs);
  for (const problem of found) console.log(`::error::${problem}`);
  if (found.length > 0) process.exit(1);
}
