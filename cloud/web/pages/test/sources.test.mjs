// The pages take the app's ready parts as they are. This check reads the sources and
// refuses each way of changing the look of a ready part from outside, and every form of
// source that it cannot read.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readdirSync, readFileSync, statSync } from "node:fs";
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
  "[data-persistent-drawer-handle] { visibility: hidden; height: 0.5rem; }",
];

const looks = /class|style/i;
// Names that reach the look of an element, or make one, from the script.
const touches =
  /class|style|css|sheet|attribute|[a-z]HTML|createElement|cloneElement|animat|keyframe|^Reflect$/i;
const isTag = (node) => ts.isJsxOpeningElement(node) || ts.isJsxSelfClosingElement(node);
// An element of HTML has one plain name with a small letter; every other tag is a part.
const isHtml = ({ tagName }) => ts.isIdentifier(tagName) && /^[a-z]/.test(tagName.text);
const isJsx = (node) =>
  ts.isJsxElement(node) || ts.isJsxSelfClosingElement(node) || ts.isJsxFragment(node);
const literal = (node) => {
  const value = node && ts.isJsxExpression(node) ? node.expression : node;
  return value && ts.isStringLiteralLike(value) ? value.text : undefined;
};

// What is wrong in one source file, and the ready parts it draws.
function read(name, text) {
  if (!/^[\w.-]+\.tsx?$/.test(name))
    return { problems: [`${name}: not a source beside the others`], drawn: [] };
  const source = ts.createSourceFile(name, text, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
  const problems = [];
  const drawn = [];
  const wrong = (what) => problems.push(`${name}: ${what}`);
  const ready = new Set();
  // Sentences of ./post, and the objects of this file that a name may be looked up in.
  const words = new Set();
  const tables = new Set();
  const declared = new Set();
  for (const node of source.statements.filter(ts.isImportDeclaration)) {
    const from = node.moduleSpecifier.text;
    if (/^\.|\.css$/.test(from) && !/^\.\/[\w-]+$|^\.\.\/parts\/|\.svg$/.test(from))
      wrong("a source from elsewhere, " + from);
    const part = from.startsWith("../parts/") || from === "./icon";
    const names = node.importClause?.namedBindings;
    if (part && (!names || !ts.isNamedImports(names) || node.importClause.name))
      wrong("a ready part without its name");
    else
      for (const { name: own, propertyName } of names?.elements ?? []) {
        if (part && propertyName) wrong(`${propertyName.text} under another name`);
        if (part && /^[A-Z]/.test(own.text)) ready.add(own.text);
        if (from === "./post") words.add(own.text);
      }
  }
  (function names(node) {
    if (ts.isVariableDeclaration(node) && ts.isIdentifier(node.name)) {
      declared.add(node.name.text);
      if (node.initializer && ts.isObjectLiteralExpression(node.initializer))
        tables.add(node.name.text);
    }
    if (ts.isBindingElement(node) && !ts.isParameter(node.parent.parent))
      declared.add(node.name.getText());
    ts.forEachChild(node, names);
  })(source);

  // Text for sure: a literal, a sentence of ./post, or what the function itself is given
  // as a string.
  const isText = (node) => {
    if (literal(node) !== undefined) return true;
    if (!ts.isIdentifier(node) || declared.has(node.text)) return false;
    for (let at = node; at; at = at.parent)
      for (const { name: given, type } of at.parameters ?? []) {
        const names = ts.isObjectBindingPattern(given) ? given.elements : [{ name: given }];
        const one = names.find((n) => n.name.getText() === node.text);
        if (!one) continue;
        const member = type?.members?.find((m) => m.name?.getText() === node.text);
        return !one.propertyName && member?.type?.kind === ts.SyntaxKind.StringKeyword;
      }
    return words.has(node.text);
  };
  const plain = (node) => {
    if (ts.isJsxText(node)) return true;
    if (ts.isJsxExpression(node)) return !node.expression || isText(node.expression);
    if (ts.isJsxFragment(node)) return node.children.every(plain);
    const tag = ts.isJsxElement(node) ? node.openingElement : node;
    return (
      isHtml(tag) &&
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
    if (ts.isIdentifier(node) && touches.test(node.text) && !ts.isJsxAttribute(node.parent))
      wrong(`${node.text} in the script`);
    if (ts.isStringLiteralLike(node) && touches.test(node.text) && !inClass(node))
      wrong(`"${node.text}" in the script`);
    if (ts.isElementAccessExpression(node) && literal(node.argumentExpression) === undefined) {
      const from = node.expression;
      const table = ts.isParenthesizedExpression(from) ? from.expression : from;
      if (!ts.isObjectLiteralExpression(table) && !tables.has(table.text))
        wrong(`[${node.argumentExpression.getText()}] cannot be read`);
    }
    if (ts.isComputedPropertyName(node)) wrong("a name that cannot be read");
    if (node.kind === ts.SyntaxKind.ImportKeyword) wrong("an import inside the script");
    if (ts.isExportDeclaration(node)) wrong("an export of something from elsewhere");
    if (ts.isObjectLiteralExpression(node.parent ?? node) && node.name) {
      const key = node.name.text;
      if (key !== undefined && looks.test(key)) wrong(`the name ${key} in an object`);
    }
    if (isTag(node)) {
      const tag = node.tagName.getText();
      const isReady = ready.has(tag);
      if (!ts.isIdentifier(node.tagName)) wrong(`<${tag}> is not one plain name`);
      if (tag === "style") wrong("a style of its own");
      if (isReady) drawn.push(looksOf(node).map((look) => tag + look));
      for (const one of node.attributes.properties) {
        if (ts.isJsxSpreadAttribute(one)) {
          if (isReady || isHtml(node)) wrong(`<${tag} {...}> cannot be read`);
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
        // The mark of the brand is the one piece of ready markup.
        if (prop.endsWith("HTML") && one.initializer.getText() !== "{{ __html: mark }}")
          wrong(`<${tag} ${prop}>`);
        if (!looks.test(prop)) continue;
        if (prop === "className" && isHtml(node)) classes(node, value);
        else wrong(`<${tag} ${prop}>${value === undefined ? "" : " " + value}`);
      }
    }
    ts.forEachChild(node, walk);
  })(source);
  return { problems, drawn };
}
// A literal of a class attribute; those are read by themselves.
function inClass(node) {
  const { parent } = node;
  return ts.isJsxAttribute(ts.isJsxExpression(parent) ? parent.parent : parent);
}
// The props that cannot choose a look, each read in the source of its part. Every other
// prop is a part of the look, so one that nobody has read yet is a look without a sample.
const silent = new Set(
  [
    {
      reason: "a text: it stands in the part, and no rule asks what it says",
      props: ["Input.placeholder", "Input.defaultValue", "SettingsListItem.title"],
    },
    {
      reason: "what a press or a key does",
      props: ["Button.onClick", "Input.onFocus"],
    },
    {
      reason: "what closes a dialog",
      props: ["DialogContent.onEscapeKeyDown", "DialogContent.onInteractOutside"],
    },
    {
      reason: "how the script finds the element: no rule of the style names one of these",
      props: ["Button.id", "Button.ref", "Input.id", "Input.ref", "Input.data-link"],
    },
    {
      reason: "what a screen reader says: no rule of the style names one of these",
      props: ["Input.aria-label", "CardTitle.aria-level", "DialogContent.aria-busy"],
    },
    {
      reason: "how a form takes it: the rules are the same for every type of a button",
      props: ["Button.type", "Input.maxLength", "Input.autoCapitalize", "Input.spellCheck"],
    },
    {
      reason: "a dialog that is not open draws nothing, so every one that is drawn is open",
      props: ["Dialog.open"],
    },
  ].flatMap(({ props }) => props),
);
// What a part has or has not: it counts that it is there, not what it is.
const states = /^(disabled|readOnly|description|error|control)$/;
// Every look a tag of a ready part can have. A choice of two gives both; so does a state
// that comes and goes. A value that cannot be read, and so any spread, is a look that no
// sample can have.
const unread = "{...}";
function looksOf(tag) {
  const props = tag.attributes.properties
    .filter(ts.isJsxAttribute)
    .map((one) => [one.name.getText(), one.initializer?.expression ?? one.initializer])
    .filter(([name]) => !silent.has(`${tag.tagName.getText()}.${name}`))
    .toSorted(([a], [b]) => (a < b ? -1 : 1));
  let all = [tag.attributes.properties.some(ts.isJsxSpreadAttribute) ? ` ${unread}` : ""];
  const also = (choices) =>
    (all = all.flatMap((look) => choices.map((one) => (one ? `${look} ${one}` : look))));
  const there = (value) =>
    !value || literal(value) !== undefined || isJsx(value) || value.getText() === "true";
  const textOf = (value) => {
    const text = value ? value.getText() : "true";
    return /^(true|false)$/.test(text) ? text : (literal(value) ?? unread);
  };
  for (const [name, value] of props)
    if (states.test(name)) also(there(value) ? [name] : ["", name]);
    else {
      const both = value && ts.isConditionalExpression(value);
      const texts = (both ? [value.whenTrue, value.whenFalse] : [value]).map(textOf);
      const usual = (text) => /^(variant|size)$/.test(name) && text === "default";
      also(texts.map((text) => (usual(text) ? "" : `${name}=${text}`)));
    }
  const children = ts.isJsxOpeningElement(tag) ? tag.parent.children : [];
  const turning = children.filter((one) => /<Working /.test(one.getText()));
  if (tag.tagName.getText() !== "Button" || !turning.length) return all;
  // A button that works is always disabled.
  const working = all.filter((look) => / disabled/.test(look)).map((look) => look + " working");
  return turning.some(ts.isJsxExpression) ? [...all, ...working] : working;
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
  readdirSync(folder, { recursive: true })
    .filter((name) => name !== "style.css" && !statSync(new URL(name, folder)).isDirectory())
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
    ['<Button {...{ size: "lg" }} />', "<Button {...}> cannot be read"],
    [
      '<Button {...{ asChild: true }}><a className="opacity-50">Go</a></Button>',
      "<Button {...}> cannot be read",
    ],
    ["<div {...props}>text</div>", "<div {...}> cannot be read"],
    ["<Button asChild><a>Go</a></Button>", "<Button asChild>"],
    ["const Part = Button;", "Button is not used as a tag"],
    ["createElement(Button);", "Button is not used as a tag"],
    ["<div className={wide} />", "a class that cannot be read"],
    ["<div className={`p-${n}`} />", "a class that cannot be read"],
    ['<div style="x" />', "<div style>"],
    ["<style>{rule}</style>", "a style of its own"],
    ['node.className = "p-1";', "className in the script"],
    ['node["style"].padding = "1px";', '"style" in the script'],
    ['node[name] = "p-1";', "[name] cannot be read"],
    ['node["class" + "List"].add("p-1");', '["class" + "List"] cannot be read'],
    ['node.classList.add("p-1");', "classList in the script"],
    ['const { classList } = document.body;\nclassList.add("p-1");', "classList in the script"],
    ['const { classList: list } = node;\nlist.add("p-1");', "classList in the script"],
    ['const { [name]: list } = node;\nlist.add("p-1");', "a name that cannot be read"],
    ['node.setAttribute("class", "p-1");', "setAttribute in the script"],
    ["node.setAttributeNode(other);", "setAttributeNode in the script"],
    ['Reflect.set(node, name, "p-1");', "Reflect in the script"],
    ["node.animate({ opacity: 0 });", "animate in the script"],
    ["<div dangerouslySetInnerHTML={{ __html: text }} />", "<div dangerouslySetInnerHTML>"],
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
    [
      'function action() { return <Button />; }\nconst box = <div className="opacity-50">{action()}</div>;',
      "opacity-50 on an element",
    ],
    [
      'type Props = { children: ReactNode };\nfunction Box({ children }: Props) { return <div className="opacity-50">{children}</div>; }',
      "opacity-50 on an element",
    ],
    [
      'function Box({ a: title }: { a: ReactNode; title: string }) { return <div className="opacity-50">{title}</div>; }',
      "opacity-50 on an element",
    ],
    [
      'function Box({ title }: { title: string }) { { const title = <Button />; return <div className="opacity-50">{title}</div>; } }',
      "opacity-50 on an element",
    ],
    [
      'const icons = { Working };\nconst busy = <span className="opacity-50"><icons.Working /></span>;',
      "opacity-50 on an element",
    ],
    [
      'import * as frame from "./frame";\nconst busy = <span className="opacity-50"><frame.Working /></span>;',
      "opacity-50 on an element",
    ],
    ["<frame.Working />", "<frame.Working> is not one plain name"],
    ['<frame.Working className="p-1" />', "<frame.Working className> p-1"],
    ["<this.part>text</this.part>", "<this.part> is not one plain name"],
    ["<svg:g>text</svg:g>", "<svg:g> is not one plain name"],
    ['import { Form } from "./more/form";', "a source from elsewhere"],
    ['import { Form } from "../test/form";', "a source from elsewhere"],
    ['const all = await import("../parts/components/ui/button");', "an import inside the script"],
    ['export { Button as Part } from "../parts/components/ui/button";', "an export of something"],
    ['import { Input as Field } from "../parts/components/ui/input";', "Input under another name"],
    ['import * as all from "../parts/components/ui/input";', "a ready part without its name"],
    ['import "./more.css";', "a source from elsewhere"],
  ])
    wanted(sample(text), message);
  for (const name of ["more/form.tsx", "more.jsx", "more.css"])
    wanted({ files: { ...sources, [name]: "" } }, name + ": not a source beside the others");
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
test("every ready part of the pages is among the samples, in the same variants and states", () => {
  const samples = readFileSync(new URL("samples.tsx", import.meta.url), "utf8");
  const missing = (files, text) => {
    const there = read("samples.tsx", text).drawn;
    const unclear = there.filter((looks) => looks.length > 1 || looks[0].includes(unread)).flat();
    assert.deepEqual(unclear, [], "a sample shows one look");
    const all = Object.entries(files).flatMap(([name, text]) => read(name, text).drawn.flat());
    return [...new Set(all)].filter((one) => !there.flat().includes(one));
  };
  assert.deepEqual(missing(sources, samples), []);
  const without = (from) => {
    assert.ok(samples.includes(from), from);
    return missing(sources, samples.replaceAll(from, "null"));
  };
  for (const [sample, looks] of [
    ['<Input type="password" defaultValue="Text" disabled />', ["Input disabled type=password"]],
    ['<Input readOnly defaultValue="Text" />', ["Input readOnly"]],
    ['<CardTitle role="heading">Text</CardTitle>', ["CardTitle role=heading"]],
    [
      '<SettingsListItem title="Title" error="Error" control={<Small />} />',
      ["SettingsListItem control error"],
    ],
  ])
    assert.deepEqual(without(sample), looks);
  const more = (from, to) =>
    missing({ ...sources, "more.tsx": sources["team.tsx"].replace(from, to) }, samples);
  assert.deepEqual(more('size="sm"', "size={size}"), [
    "Button size={...} variant=outline",
    "Button disabled size={...} variant=outline",
    "Button disabled size={...} variant=outline working",
  ]);
  // A prop that the check has no reason to leave out is a look of its own.
  assert.deepEqual(more("<SettingsList>", "<SettingsList dividers={false}>"), [
    "SettingsList dividers=false",
  ]);
  assert.deepEqual(
    more('type="password"\n', 'type="password"\n              aria-invalid="true"\n'),
    ["Input aria-invalid=true type=password", "Input aria-invalid=true disabled type=password"],
  );
  assert.deepEqual(more("readOnly\n", "readOnly\n          disabled\n"), [
    "Input disabled readOnly",
  ]);
  // Nobody can read what a spread brings, so a sample has none on a ready part.
  for (const [from, to] of [
    ["<SettingsList>", "<SettingsList {...options}>"],
    ['className="w-full" disabled>', 'className="w-full" disabled {...extra}>'],
  ]) {
    assert.ok(samples.includes(from), from);
    assert.throws(() => missing(sources, samples.replaceAll(from, to)), /a sample shows one look/);
  }
});
