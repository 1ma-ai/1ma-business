// Writes the app's ready parts, as the pinned core publishes them, into parts/.
import { mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const registry = fileURLToPath(new URL("../../../core/desktop/registry/r/", import.meta.url));
const folder = fileURLToPath(new URL("parts/", import.meta.url));
export const used = [
  "activity-motion",
  "button",
  "card",
  "copy-button",
  "dialog",
  "input",
  "settings-section",
];

rmSync(folder, { recursive: true, force: true });
const items = new Set(used);
// A set grows while it is walked, so what a part needs is taken too.
for (const name of items) {
  const { files, registryDependencies = [] } = JSON.parse(
    readFileSync(join(registry, name + ".json"), "utf8"),
  );
  for (const needed of registryDependencies) items.add(needed.replace("@bb/", ""));
  for (const { target, content } of files) {
    const path = join(folder, target);
    mkdirSync(dirname(path), { recursive: true });
    // The published icon asks the running app for its drawing. The pages have their own.
    writeFileSync(path, name === "icon" ? 'export * from "../../../src/icon";\n' : content);
  }
}
