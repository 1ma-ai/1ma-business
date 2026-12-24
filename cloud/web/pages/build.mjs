// Builds the sign-in pages: node build.mjs <the app's tree, made by core/desktop/scripts/prepare.mjs>
import { compile, optimize } from "@tailwindcss/node";
import { Scanner } from "@tailwindcss/oxide";
import { build } from "esbuild";
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { existsSync, mkdirSync, readFileSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { basename, dirname, extname, join, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { brotliCompressSync } from "node:zlib";
import "./parts.mjs";

const here = fileURLToPath(new URL(".", import.meta.url));
const tree = process.argv[2] && resolve(process.argv[2]);
if (!tree || !existsSync(join(tree, "apps/app/src/components/ui/theme.css"))) {
  console.error("1ma: name the prepared tree of the app: node build.mjs <tree>");
  process.exit(1);
}
const prefix = "/_pages/";
const dist = join(here, "dist");
const made = join(here, "made");
for (const folder of [dist, made]) {
  rmSync(folder, { recursive: true, force: true });
  mkdirSync(folder);
}

// The name carries the hash of the content, so a browser may keep the file.
const files = new Set();
function serve(name, content) {
  const hash = createHash("sha256").update(content).digest("hex").slice(0, 16);
  const file = `${basename(name, extname(name))}-${hash}${extname(name)}`;
  writeFileSync(join(dist, file), content);
  files.add(file);
  if ([".js", ".css", ".txt"].includes(extname(name)))
    writeFileSync(join(dist, file + ".br"), brotliCompressSync(content));
  return prefix + file;
}

// Takes a style file as it is, without what it pulls in: style.css does that for the
// pages. A statement this build does not know stops it.
const replaced = [
  '@import "tailwindcss"',
  '@import "@bb/shared-ui/activity-motion.css"',
  '@import "tw-animate-css"',
];
function sheet(name, path, pick = (css) => css) {
  const css = pick(readFileSync(path, "utf8").replace(/\/\*[^]*?\*\//g, ""))
    .replace(/^@[\w-]+[^{};]*;/gm, (statement) => {
      if (statement.startsWith("@custom-variant ")) return statement;
      assert(
        statement.startsWith("@source ") || replaced.includes(statement.slice(0, -1)),
        `${name} has a new statement: ${statement}`,
      );
      return "";
    })
    .replace(/url\(["']?(\.[^)"']+)["']?\)/g, (_, file) => {
      const source = join(dirname(path), file);
      return `url("${serve(basename(source), readFileSync(source))}")`;
    });
  writeFileSync(join(made, name), css);
  return css;
}
// The blocks of a style file that start so, with everything in them.
function blocks(css, start) {
  const [indent] = /^ */.exec(start);
  const end = `\n${indent}}`;
  return `\n${css}`
    .split(`\n${start} {`)
    .slice(1)
    .map((rest) => `\n${start} {${rest.slice(0, rest.indexOf(end))}${end}\n`);
}
const own = (name) => fileURLToPath(import.meta.resolve(name));
sheet("font.css", own("@fontsource-variable/inter"));
sheet("activity-motion.css", join(tree, "packages/shared-ui/src/styles/activity-motion.css"));
// The focus outline and the scrollbars; the rest is about the app's own page.
sheet("app.css", join(tree, "apps/app/src/app.css"), (css) => {
  const base = blocks(css, "@layer base").join("");
  const taken = [
    ["  *", "scrollbar-width"],
    ["  @media (hover: hover) and (pointer: fine)", "*::-webkit-scrollbar {"],
    ["  :focus-visible", "outline"],
  ].map(([start, part]) => {
    const found = blocks(base, start).filter((block) => block.includes(part));
    assert.equal(found.length, 1, `the app's style has not one ${part} in "${start.trim()}"`);
    return found[0];
  });
  return `@layer base {${taken.join("")}}\n`;
});
const theme = sheet("theme.css", join(tree, "apps/app/src/components/ui/theme.css"));
const palette = sheet("1ma.css", join(here, "../../../core/plugins/1ma-theme/themes/1ma.css"));
// The pages switch to dark as the app does, by a class on the root.
assert(theme.includes("@custom-variant dark (&:is(.dark *));"), "the app switches to dark anew");
for (const css of [theme, palette]) assert(css.includes("\n.dark {"), "a theme has no dark part");

// What both kinds of page are built with, and the packages that end up in them.
const packages = new Map();
async function bundle(entry, options) {
  const { outputFiles, metafile } = await build({
    entryPoints: [join(here, entry)],
    bundle: true,
    write: false,
    metafile: true,
    jsx: "automatic",
    loader: { ".svg": "text" },
    define: { "process.env.NODE_ENV": '"production"' },
    ...options,
  });
  for (const input of Object.keys(metafile.inputs)) {
    const [, folder] = /^(.*\/node_modules\/(?:@[^/]+\/)?[^/]+)\//.exec(resolve(input)) ?? [];
    if (folder) packages.set(folder, true);
  }
  return outputFiles[0].text;
}
const script = await bundle("src/pages.tsx", {
  minify: true,
  target: "es2022",
  legalComments: "none",
});
// The one page without a script is made here, with a place for the company's name.
// Its packages stay outside: all that is in its markup comes from the sources and parts.
writeFileSync(
  join(made, "ended.mjs"),
  await bundle("src/ended.tsx", { platform: "node", format: "esm", packages: "external" }),
);
const { ended } = await import(pathToFileURL(join(made, "ended.mjs")));
const place = "{company}";
const markup = ended(place);
assert.equal(markup.split(place).length, 2, "the company's name has not one place");
assert.doesNotMatch(markup, / style=|<script|<style/);
// Whoever gets a page gets the licences of what is in it.
const allowed = ["MIT", "ISC", "BSD-2-Clause", "BSD-3-Clause", "0BSD", "Apache-2.0", "OFL-1.1"];
for (const name of ["tailwindcss/package.json", "tw-animate-css/package.json"])
  packages.set(dirname(join(here, "node_modules", name)), true);
packages.set(dirname(own("@fontsource-variable/inter")), true);
const licences = [...packages.keys()].map((folder) => {
  const { name, version, license } = JSON.parse(readFileSync(join(folder, "package.json"), "utf8"));
  assert(allowed.includes(license), `${name} has the licence ${license}`);
  const text = readdirSync(folder).find((file) => /^licen[cs]e/i.test(file));
  assert(text, `${name} has no licence text`);
  return `${name} ${version}\n\n${readFileSync(join(folder, text), "utf8").trim()}\n`;
});
licences.push(`bb\n\n${readFileSync(join(tree, "LICENSE"), "utf8").trim()}\n`);
const notices = serve("licences.txt", licences.toSorted().join(`\n${"-".repeat(72)}\n\n`));

const compiler = await compile(readFileSync(join(here, "src/style.css"), "utf8"), {
  base: join(here, "src"),
  onDependency() {},
});
const words = new Scanner({ sources: compiler.sources }).scan();
const css = optimize(compiler.build(words), { minify: true }).code;
for (const [, address] of css.matchAll(/url\(["']?([^)"']*)/g))
  assert(files.has(address.replace(prefix, "")), `the style asks for ${address}`);

const built = {
  script: serve("pages.js", `/*! Licences: ${notices} */\n${script}`),
  style: serve("pages.css", `/*! Licences: ${notices} */\n${css}`),
  files: [...files],
  ended: markup.split(place),
};
writeFileSync(join(dist, "pages.json"), JSON.stringify(built, null, 2) + "\n");
// For the comparison with the app; no part of the pages.
writeFileSync(join(made, "samples.js"), await bundle("test/samples.tsx", { minify: true }));
for (const file of files) {
  const [plain, small] = [file, file + ".br"].map((name) =>
    existsSync(join(dist, name)) ? readFileSync(join(dist, name)).length : undefined,
  );
  console.log(`${file}: ${plain} bytes${small ? `, ${small} compressed` : ""}`);
}
