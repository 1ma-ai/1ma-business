// What a page of the company's address is made of on each request. The rest is built
// beforehand: cloud/web/pages.
import { randomBytes } from "node:crypto";
import { readFileSync } from "node:fs";

const types = {
  js: "text/javascript; charset=utf-8",
  css: "text/css; charset=utf-8",
  txt: "text/plain; charset=utf-8",
  woff2: "font/woff2",
  png: "image/png",
};

// Everything the build made, read once. Without a file of it there is no start.
export function load(folder) {
  const read = (name) => readFileSync(new URL(name, folder));
  const { files, script, style, ended } = JSON.parse(read("pages.json"));
  const served = new Map();
  for (const name of files) {
    const type = types[name.split(".").at(-1)];
    if (!type) throw new Error("no type for " + name);
    const small = type.endsWith("utf-8") ? read(name + ".br") : undefined;
    served.set("/_pages/" + name, { type, body: read(name), small });
  }
  if (!served.has(script) || !served.has(style) || ended.length !== 2)
    throw new Error("the pages are incomplete");
  return { files: served, script, style, ended };
}

const escape = (text) => text.replace(/[&<>"]/g, (c) => `&#${c.charCodeAt()};`);
// The app's own switch (useTheme.ts), before anything is drawn and while the page is open.
const theme = `{const dark=matchMedia("(prefers-color-scheme: dark)");
const show=()=>document.documentElement.classList.toggle("dark",dark.matches);
show();dark.addEventListener("change",show)}`;

export function page(name, company, { script, style, ended }) {
  const nonce = randomBytes(24).toString("base64");
  const body =
    name === "ended"
      ? ended.join(escape(company))
      : `<div id="root" data-page="${name}" data-company="${escape(company)}"></div>
<script nonce="${nonce}" defer src="${script}"></script>`;
  return {
    csp: `default-src 'none'; script-src 'nonce-${nonce}'; style-src 'nonce-${nonce}'; font-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'`,
    html: `<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover"><title>1ma</title>
<script nonce="${nonce}">${theme}</script>
<link nonce="${nonce}" rel="stylesheet" href="${style}">
${body}</html>`,
  };
}
