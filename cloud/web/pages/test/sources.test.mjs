// The pages take the app's ready parts as they are. This check reads the sources and
// refuses each way of changing the look of a ready part from outside.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import ts from "typescript";

// What the pages may set on a ready part: only where it stands and how wide it is.
const exceptions = [
  {
    where: "join.tsx: <Button className>",
    value: "w-full",
    reason: "the one button of the card is as wide as the card",
  },
];
const placing = /^(w|min-w|max-w|m|mx|my|mt|mr|mb|ml|self|justify-self|col-span)-/;
// What an element with more than text in it may carry. Buttons and fields inherit the
// font, its spacing and the colour, so nothing of that kind is here.
const layout =
  /^((min-|max-)?[wh]|size|[mp][trblxy]?|gap|flex|items|justify|shrink)-|^(flex|hidden)$|^text-(center|base)$/;
const statements = [
  '@import "../made/font.css";',
  '@import "tailwindcss" source(none);',
  '@import "../made/activity-motion.css";',
  '@import "tw-animate-css";',
  '@import "../made/theme.css";',
  '@import "../made/app.css";',
  '@import "../made/1ma.css";',
  '@source "../src";',
  '@source "../parts";',
  // A phone's sheet cannot be dragged away, and a one-time link with it.
  "[data-persistent-drawer-handle] { visibility: hidden; }",
];

const looks = /class|style/i;
const touches =
  /class|style|css|sheet|setAttribute|innerHTML|outerHTML|insertAdjacentHTML|createElement|cloneElement/i;
const isTag = (node) => ts.isJsxOpeningElement(node) || ts.isJsxSelfClosingElement(node);
const isJsx = (node) =>
  ts.isJsxElement(node) || ts.isJsxSelfClosingElement(node) || ts.isJsxFragment(node);
function some(node, match) {
  return Boolean(match(node) || ts.forEachChild(node, (child) => some(child, match)));
}
const literal = (node) => {
  const value = node && ts.isJsxExpression(node) ? node.expression : node;
  return value && ts.isStringLiteralLike(value) ? value.text : undefined;
};

// What is wrong in one source file, and the ready parts it draws.
function read(name, text) {
  const source = ts.createSourceFile(name, text, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
  const problems = [];
  const drawn = [];
  const wrong = (what) => problems.push(`${name}: ${what}`);
  const ready = new Set();
  // Names that can stand for elements, so that a look at them does not show what they hold.
  const opaque = new Set();
  for (const node of source.statements.filter(ts.isImportDeclaration)) {
    const from = node.moduleSpecifier.text;
    if (from.endsWith(".css")) wrong("a style of its own, " + from);
    const part = from.startsWith("../parts/") || from === "./icon";
    const names = node.importClause?.namedBindings;
    if (part && (!names || !ts.isNamedImports(names) || node.importClause.name))
      wrong("a ready part without its name");
    else
      for (const { name: own, propertyName } of names?.elements ?? []) {
        if (part && propertyName) wrong(`${propertyName.text} under another name`);
        if (part && /^[A-Z]/.test(own.text)) ready.add(own.text);
        if (/^[a-z]/.test(own.text) && !part && !/^(react|\.\/(post|operations)$)/.test(from))
          opaque.add(own.text);
      }
  }
  (function names(node) {
    if (ts.isVariableDeclaration(node) && ts.isIdentifier(node.name) && some(node, isJsx))
      opaque.add(node.name.text);
    ts.forEachChild(node, names);
  })(source);

  // Given from outside as something that can be an element.
  const given = (name, node) => {
    for (let at = node; at; at = at.parent)
      if (
        at.parameters?.some((one) =>
          some(
            one,
            (n) =>
              ts.isPropertySignature(n) &&
              n.name.getText() === name &&
              /React|JSX/.test(n.type?.getText() ?? "React"),
          ),
        )
      )
        return true;
    return false;
  };
  const plain = (node) => {
    if (ts.isJsxText(node)) return true;
    if (ts.isJsxExpression(node))
      return !some(
        node,
        (n) => isJsx(n) || (ts.isIdentifier(n) && (opaque.has(n.text) || given(n.text, n))),
      );
    if (ts.isJsxFragment(node)) return node.children.every(plain);
    const tag = ts.isJsxElement(node) ? node.openingElement : node;
    return (
      /^[a-z]/.test(tag.tagName.getText()) &&
      !tag.attributes.properties.some((one) => one.name?.getText() === "children") &&
      (node.children ?? []).every(plain)
    );
  };

  function classes(tag, value) {
    if (value === undefined) return wrong(`a class that cannot be read, <${tag.tagName.getText()}`);
    const element = ts.isJsxOpeningElement(tag) ? tag.parent : tag;
    for (const utility of value.split(/\s+/).filter(Boolean)) {
      const parts = utility.split(/:(?![^[(]*[\])])/);
      const base = parts.pop().replace(/^[-!]/, "");
      if (parts.some((variant) => /^(\*|\[)/.test(variant)) || /^(space|divide)-/.test(base))
        wrong(`${utility} styles other elements`);
      else if (!plain(element) && !layout.test(base))
        wrong(`${utility} on an element with more than text in it`);
    }
  }

  (function walk(node) {
    if (ts.isIdentifier(node) && ready.has(node.text)) {
      const { parent } = node;
      const tag = isTag(parent) || ts.isJsxClosingElement(parent);
      if (!tag && !ts.isImportSpecifier(parent)) wrong(`${node.text} is not used as a tag`);
    }
    if (ts.isPropertyAccessExpression(node) && touches.test(node.name.text))
      wrong(`.${node.name.text} from the script`);
    if (ts.isElementAccessExpression(node)) {
      const key = literal(node.argumentExpression);
      const { parent } = node;
      const set =
        ts.isBinaryExpression(parent) &&
        parent.left === node &&
        ts.isAssignmentOperator(parent.operatorToken.kind);
      if (key === undefined ? set : touches.test(key))
        wrong(`[${node.argumentExpression.getText()}] from the script`);
    }
    if (ts.isImportSpecifier(node) && touches.test(node.name.text)) wrong(node.name.text);
    if (ts.isObjectLiteralExpression(node.parent ?? node) && node.name) {
      const key = node.name.text;
      if (key === undefined) wrong("a name that cannot be read");
      else if (looks.test(key)) wrong(`the name ${key} in an object`);
    }
    if (isTag(node)) {
      const tag = node.tagName.getText();
      const isReady = ready.has(tag);
      if (tag === "style") wrong("a style of its own");
      if (isReady) drawn.push(...looksOf(node).map((look) => tag + look));
      for (const one of node.attributes.properties) {
        if (ts.isJsxSpreadAttribute(one)) {
          if (isReady && !readable(one.expression)) wrong(`<${tag} {...}> cannot be read`);
          continue;
        }
        const prop = one.name.getText();
        const value = literal(one.initializer);
        if (prop === "asChild") {
          const children = node.parent.children?.filter(
            (child) => !ts.isJsxText(child) || child.text.trim(),
          );
          const [child] = children ?? [];
          const inner = child && (ts.isJsxElement(child) ? child.openingElement : child);
          if (children?.length !== 1 || !isTag(inner) || !ready.has(inner.tagName.getText()))
            wrong(`<${tag} asChild> without one ready part in it`);
        }
        if (!looks.test(prop)) continue;
        if (prop === "className" && /^[a-z]/.test(tag)) classes(node, value);
        else wrong(`<${tag} ${prop}>${value === undefined ? "" : " " + value}`);
      }
    }
    ts.forEachChild(node, walk);
  })(source);
  return { problems, drawn };
}
// Spread props are fine when every name in them stands here.
function readable(node) {
  if (ts.isParenthesizedExpression(node)) return readable(node.expression);
  if (ts.isConditionalExpression(node)) return readable(node.whenTrue) && readable(node.whenFalse);
  return ts.isObjectLiteralExpression(node) && !node.properties.some(ts.isSpreadAssignment);
}
// The props that choose how a ready part looks. A choice of two gives both.
function looksOf(tag) {
  let all = [""];
  const props = tag.attributes.properties
    .filter((one) => /^(variant|size|motion|icon|hideCloseButton)$/.test(one.name?.getText()))
    .toSorted((a, b) => (a.name.getText() < b.name.getText() ? -1 : 1));
  for (const { name, initializer } of props) {
    const value = initializer?.expression ?? initializer;
    const choice = value && ts.isConditionalExpression(value);
    const values = choice ? [value.whenTrue, value.whenFalse] : [value];
    all = all.flatMap((look) =>
      values.map((one) => {
        const text = one ? (literal(one) ?? "{...}") : "true";
        return text === "default" ? look : `${look} ${name.getText()}=${text}`;
      }),
    );
  }
  return all;
}

function check(files, css, allowed) {
  const problems = Object.entries(files).flatMap(([name, text]) => read(name, text).problems);
  for (const { where, value, reason } of allowed) {
    const at = problems.indexOf(`${where} ${value}`);
    if (at < 0) problems.push(`${where} ${value} is allowed and not there`);
    else if (!reason || !value.split(" ").every((one) => placing.test(one)))
      problems.push(`${where} ${value} may not be allowed`);
    else problems.splice(at, 1);
  }
  const found = css
    .replace(/\/\*[^]*?\*\//g, "")
    .match(/[^;{}]+(\{[^}]*\}|;)|\S+$/g)
    .map((one) => one.trim().replace(/\s+/g, " "));
  for (const one of found) if (!statements.includes(one)) problems.push("style.css: " + one);
  for (const one of statements) if (!found.includes(one)) problems.push("style.css without " + one);
  return problems;
}

const folder = new URL("../src/", import.meta.url);
const sources = Object.fromEntries(
  readdirSync(folder)
    .filter((name) => /\.tsx?$/.test(name))
    .map((name) => [name, readFileSync(new URL(name, folder), "utf8")]),
);
const css = readFileSync(new URL("style.css", folder), "utf8");

test("the pages change nothing in the look of a ready part", () => {
  assert.ok(Object.values(sources).some((text) => text.includes("<Button")));
  assert.deepEqual(check(sources, css, exceptions), []);
});

test("every way of changing it is refused", () => {
  const wanted = (change, message) => {
    const { files = sources, style = css, allowed = exceptions } = change;
    const problems = check(files, style, allowed);
    assert.ok(
      problems.some((one) => one.includes(message)),
      `${message} is not among: ${problems.join("; ") || "nothing"}`,
    );
  };
  const edit = (name, from, to) => {
    assert.ok(sources[name].includes(from), from);
    return { files: { ...sources, [name]: sources[name].replace(from, to) } };
  };
  const imports =
    'import { Button } from "../parts/components/ui/button";\nimport { Card } from "../parts/components/ui/card";\n';
  const sample = (text) => ({ files: { ...sources, "sample.tsx": imports + text } });

  wanted(edit("team.tsx", '<Button type="submit"', '<Button className="p-8" type="submit"'), "p-8");
  wanted({ style: css + "\n#invite button { padding: 1rem; }" }, "#invite button");
  wanted(
    edit(
      "team.tsx",
      "        hideCloseButton\n",
      '        hideCloseButton\n        compactContentClassName="rounded-none"\n',
    ),
    "compactContentClassName",
  );
  wanted(
    edit("team.tsx", 'className="mt-3 flex', 'className="*:rounded-none mt-3 flex'),
    "*:rounded-none styles other elements",
  );

  for (const [text, message] of [
    ["<Button style={{ height: 9 }} />", "<Button style>"],
    ['<Button className={wide ? "w-full" : ""} />', "<Button className>"],
    ['<Card options={{ iconClassName: "p-1" }} />', "iconClassName in an object"],
    ["<Button {...props} />", "<Button {...}> cannot be read"],
    ['<Button {...(big ? { size: "lg" } : rest)} />', "<Button {...}> cannot be read"],
    ["<Button asChild><a>Go</a></Button>", "<Button asChild>"],
    ["const Part = Button;", "Button is not used as a tag"],
    ["createElement(Button);", "Button is not used as a tag"],
    ["<div className={wide} />", "a class that cannot be read"],
    ["<div className={`p-${n}`} />", "a class that cannot be read"],
    ['<div style="x" />', "<div style>"],
    ["<style>{rule}</style>", "a style of its own"],
    ['node.className = "p-1";', ".className from the script"],
    ['node["style"].padding = "1px";', '["style"] from the script'],
    ['node[name] = "p-1";', "[name] from the script"],
    ['node.classList.add("p-1");', ".classList from the script"],
    ['node.setAttribute("class", "p-1");', ".setAttribute from the script"],
    ['Object.assign(node, { className: "p-1" });', "className in an object"],
    ['<div className="**:p-1">text</div>', "styles other elements"],
    ['<div className="hover:[&>button]:p-1">text</div>', "styles other elements"],
    ['<div className="space-y-2">text</div>', "styles other elements"],
    ['<div className="md:divide-x">text</div>', "styles other elements"],
    ['<div className="font-mono"><Button /></div>', "font-mono on an element"],
    ['<div className="tracking-wide"><p><Button /></p></div>', "tracking-wide on an element"],
    ['<div className="hover:text-destructive"><Row /></div>', "text-destructive on an element"],
    ['<div className="opacity-50">{list.map(() => <Button />)}</div>', "opacity-50 on an element"],
    ['<div className="[--radius:0px]"><Button /></div>', "[--radius:0px] on an element"],
    ['<div className="group"><Button /></div>', "group on an element"],
    [
      'const Box = ({ children }: { children: ReactNode }) => <div className="opacity-50">{children}</div>;',
      "opacity-50 on an element",
    ],
    [
      'const row = <Button />;\nconst box = <div className="opacity-50">{row}</div>;',
      "opacity-50 on an element",
    ],
    ['import { Input as Field } from "../parts/components/ui/input";', "Input under another name"],
    ['import * as all from "../parts/components/ui/input";', "a ready part without its name"],
    ['import "./more.css";', "a style of its own"],
  ])
    wanted(sample(text), message);
  const [entry] = exceptions;
  wanted({ allowed: [] }, "<Button className> w-full");
  wanted({ allowed: [entry, { ...entry, value: "mt-1" }] }, "mt-1 is allowed and not there");
  wanted(
    { ...edit("join.tsx", '"w-full"\n', '"h-12"\n'), allowed: [{ ...entry, value: "h-12" }] },
    "h-12 may not be allowed",
  );
  wanted({ style: css.replace('@source "../src";', "") }, "style.css without");
});

// compare.mjs in cloud/people/test holds these beside the running app.
test("every ready part of the pages is among the samples, in the same variants", () => {
  const drawnBy = (files) =>
    Object.entries(files).flatMap(([name, text]) => read(name, text).drawn);
  const samples = readFileSync(new URL("samples.tsx", import.meta.url), "utf8");
  const missing = (files, text) => {
    const there = drawnBy({ "samples.tsx": text });
    return [...new Set(drawnBy(files))].filter((one) => !there.includes(one));
  };
  assert.ok(drawnBy(sources).includes("Button variant=destructive"));
  assert.deepEqual(missing(sources, samples), []);
  const without = (from, to) => {
    assert.ok(samples.includes(from), from);
    return missing(sources, samples.replaceAll(from, to));
  };
  assert.deepEqual(without('size="lg"', ""), ["Button size=lg"]);
  assert.deepEqual(without("<CardTitle>Text</CardTitle>", "null"), ["CardTitle"]);
  const more = { ...sources, "more.tsx": sources["team.tsx"].replace('"sm"', "{size}") };
  assert.deepEqual(missing(more, samples), ["Button size={...} variant=outline"]);
});
