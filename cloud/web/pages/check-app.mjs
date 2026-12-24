// Compares the pages with the app they borrow from: node check-app.mjs <the app's tree>
// The same versions of the same packages, and the same drawing under each icon's name.
import { build } from "esbuild";
import assert from "node:assert/strict";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { join, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { parseAllDocuments } from "yaml";

const here = fileURLToPath(new URL(".", import.meta.url));
const tree = resolve(process.argv[2]);

// Every version of each package that these parts of a workspace bring along. What a tool
// itself brings counts only where it is asked for: none of it ends up in the pages.
function versions(folder, parts, { ofTools }) {
  const { importers, snapshots } = parseAllDocuments(
    readFileSync(join(folder, "pnpm-lock.yaml"), "utf8"),
  )
    .map((one) => one.toJS())
    .findLast((one) => one.snapshots);
  const seen = new Set();
  const found = new Map();
  function take(name, version, deep = true) {
    const id = `${name}@${version}`;
    if (version.startsWith("link:") || seen.has(id)) return;
    seen.add(id);
    found.set(name, (found.get(name) ?? new Set()).add(version.replace(/\(.*/, "")));
    if (!deep) return;
    for (const one of Object.entries(snapshots[id].dependencies ?? {})) take(...one);
  }
  for (const [part, tools] of Object.entries(parts)) {
    const { dependencies, devDependencies } = importers[part];
    for (const [name, { version }] of Object.entries(dependencies)) take(name, version);
    for (const name of tools) take(name, devDependencies[name].version, ofTools);
  }
  return found;
}
const theirs = versions(
  tree,
  { "apps/app": ["tailwindcss", "@tailwindcss/vite"], "packages/shared-ui": [] },
  { ofTools: true },
);
const ours = versions(
  join(here, "../../.."),
  { "cloud/web/pages": ["tailwindcss", "@tailwindcss/node", "@tailwindcss/oxide"] },
  { ofTools: false },
);
// The one difference: 2.3.9 is 2.3.8 with the text of its licence.
assert.deepEqual([...theirs.get("react-remove-scroll-bar")], ["2.3.8"]);
assert.deepEqual([...ours.get("react-remove-scroll-bar")], ["2.3.9"]);
ours.delete("react-remove-scroll-bar");
const other = [...ours].flatMap(([name, list]) =>
  [...list]
    .filter((version) => !theirs.get(name)?.has(version))
    .map((v) => `${name} ${v}, the app has ${[...(theirs.get(name) ?? ["none"])].join(", ")}`),
);
assert.deepEqual(other, [], "not the versions of the app");
console.log(`${ours.size} packages have the versions of the app`);

const app = join(tree, "packages/shared-ui/src/components/ui/icon.tsx");
const { outputFiles } = await build({
  stdin: {
    contents: `
      import { createElement } from "react";
      import { renderToStaticMarkup } from "react-dom/server";
      import { Icon as App, preloadExtendedIcons } from ${JSON.stringify(app)};
      import { Icon, icons } from "./src/icon";
      // The app fetches its rarer drawings later.
      await preloadExtendedIcons();
      const props = { className: "size-4", style: { opacity: 1 }, "aria-label": "Example" };
      export const drawn = Object.keys(icons).map((name) => [name, ...[Icon, App].map((part) =>
        renderToStaticMarkup(createElement(part, { name, ...props })))]);`,
    resolveDir: here,
  },
  bundle: true,
  write: false,
  platform: "node",
  format: "esm",
  jsx: "automatic",
  banner: {
    js: 'import { createRequire } from "node:module"; const require = createRequire("/");',
  },
  // The app's drawings are those of its own packages; the renderer is one for both.
  alias: {
    react: join(here, "node_modules/react"),
    "@bb/domain/machine-icon": join(tree, "packages/domain/src/machine-icon.ts"),
  },
  nodePaths: [join(here, "node_modules")],
});
mkdirSync(join(here, "made"), { recursive: true });
const file = join(here, "made/icons.mjs");
writeFileSync(file, outputFiles[0].text);
const { drawn } = await import(pathToFileURL(file));
assert.ok(drawn.length);
for (const [name, page, app] of drawn) {
  assert.match(app, /<(path|circle)/, `the app has no icon ${name}`);
  assert.equal(page, app, `the icon ${name} is not the app's`);
}
console.log(`${drawn.length} icons are the app's`);
