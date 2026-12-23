import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { checkPluginsDesign, plainRedText } from "../../core/desktop/scripts/design-inventory.mjs";
import { stalePluginCopies } from "../../core/desktop/scripts/registry.mjs";
import { testCommands, withoutOwnTempDir } from "../../core/scripts/lib/test-commands.mjs";

// The checks core runs on its own plugins, on the plugins of this repository.
const root = fileURLToPath(new URL("../..", import.meta.url));

test("corners, shadows and quiet text match design/plugins.json", () => {
  checkPluginsDesign(root, { lockPath: path.join(root, "design/plugins.json") });
});

test("errors are written in the red meant for text", () => {
  const { own, wrong } = plainRedText(root);
  assert.ok(own.includes("1ma-superagent/app.tsx"));
  assert.deepEqual(wrong, []);
});

test("component copies equal the registry of core", () => {
  const { compared, stale } = stalePluginCopies(root);
  assert.ok(compared > 0);
  assert.deepEqual(stale, []);
});

test("the release rules the plugin reads with are those the release writes with", () => {
  for (const name of ["build-verdict.mjs", "gh-response.mjs", "install-record.mjs"])
    assert.equal(
      readFileSync(path.join(root, "plugins/1ma-superagent/src/release", name), "utf8"),
      readFileSync(path.join(root, "core/scripts/lib/release", name), "utf8"),
      name,
    );
});

test("every test command runs with its own temporary folder", async () => {
  const commands = testCommands(root);
  assert.deepEqual(commands.map(({ name }) => name).toSorted(), [
    "cloud/web/pages test",
    "plugins/1ma-cloud test",
    "plugins/1ma-superagent test",
    "plugins/1ma-team test",
    "test:scripts",
  ]);
  for (const item of commands) assert.equal(await withoutOwnTempDir(item), null, item.name);
});
