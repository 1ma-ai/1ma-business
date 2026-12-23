import { randomBytes } from "node:crypto";

// Values and names come from the app's theme and components
// (core/docs/design-system.md, core/desktop/registry), which cannot be imported here.
const style = `
:root{color-scheme:light dark;
--canvas:light-dark(oklch(1 0 0),oklch(.195 0 0));
--ink:light-dark(oklch(.3211 0 0),oklch(.81 0 0));
--foreground:light-dark(oklch(.21 .006 285.885),oklch(.97 0 0));
--muted:light-dark(oklch(.552 .016 285.938),oklch(.708 0 0));
--ring:light-dark(oklch(.27 0 0),oklch(.82 0 0));
--destructive:light-dark(oklch(.45 .19 25.8625),oklch(.56 .19 22.1703));
--destructive-text:light-dark(oklch(.45 .19 25.8625),oklch(.65 .16 22));
--border:light-dark(color-mix(in oklch,var(--ink) 14%,var(--canvas)),color-mix(in oklch,var(--ink) 19.4%,var(--canvas)));
--input:light-dark(color-mix(in oklch,var(--ink) 29.5%,var(--canvas)),color-mix(in oklch,var(--ink) 32.6%,var(--canvas)));
--hover:light-dark(color-mix(in oklab,var(--ink) 5.9%,transparent),color-mix(in oklab,var(--ink) 13.8%,transparent));
--line-down:light-dark(rgb(0 0 0/4%),transparent);--line-up:light-dark(transparent,rgb(255 255 255/6%));
--radius-md:8px;--radius-lg:12px;--radius-xl:16px;
--xs:12px/16px;--sm:13px/1.42857;--base:15px/22px;--field:36px;--pad:16px;
--sans:"Inter Variable",Inter,system-ui,sans-serif;--mono:ui-monospace,SFMono-Regular,Menlo,monospace}
@media (pointer:coarse) and (max-width:767px){:root{--xs:14px/20px;--sm:15px/22px;--base:16px/24px;--field:40px;--pad:32px}}
*{box-sizing:border-box}
[hidden]{display:none!important}
body{margin:0;font:var(--sm) var(--sans);color:var(--foreground);background:var(--canvas);-webkit-text-size-adjust:100%}
h1,h2,p{margin:0;overflow-wrap:anywhere}
.brand{display:flex;align-items:center;gap:8px;min-width:0;font-weight:500;overflow-wrap:anywhere}
.brand svg{flex:none;width:18px;height:18px}
button{position:relative;display:inline-flex;align-items:center;justify-content:center;gap:8px;height:36px;padding:0 16px;
border:0;border-radius:var(--radius-md);font:500 var(--sm) var(--sans);white-space:nowrap;cursor:pointer;
color:var(--canvas);background:var(--fill);--fill:var(--foreground);--focus:0 0 transparent;
box-shadow:var(--focus),0 1px 2px 0 color-mix(in oklab,var(--fill) 24%,transparent),inset 0 1px rgb(255 255 255/16%);
transition:background-color .15s,color .15s}
button.destructive{--fill:var(--destructive);color:#fff}
button.outline{color:inherit;background:transparent;border:1px solid var(--input);box-shadow:var(--focus),0 1px 2px 0 rgb(0 0 0/5%)}
button.outline::before{content:"";position:absolute;inset:0;border-radius:inherit;pointer-events:none;box-shadow:0 1px var(--line-down),0 -1px var(--line-up)}
button.small{height:32px;padding:0 12px;font-size:12px}
button:active{box-shadow:var(--focus),inset 0 1px rgb(0 0 0/8%)}
button.outline:active{box-shadow:var(--focus)}
button.outline:active::before{box-shadow:0 -1px light-dark(transparent,rgb(255 255 255/2%))}
button:disabled{opacity:.5;pointer-events:none}
button:disabled,button.outline:disabled::before{box-shadow:none}
button:focus-visible{outline:none;--focus:0 0 0 1px var(--ring)}
.spin{flex:none;width:16px;height:16px;animation:spin 1s linear infinite}
@media (hover:hover){button:hover{background:color-mix(in oklab,var(--fill) 90%,transparent);transition-duration:0s}button.outline:hover{background:var(--hover)}}
@media (pointer:coarse) and (max-width:767px){button.small{font-size:14px}}
input{flex:1;min-width:0;width:100%;height:var(--field);padding:4px 12px;border:1px solid var(--input);border-radius:var(--radius-md);
font:var(--sm) var(--sans);color:inherit;background:transparent;transition:background-color .15s,color .15s;
box-shadow:0 1px 2px 0 rgb(0 0 0/5%),inset 0 -1px var(--line-down),inset 0 1px var(--line-up)}
@media (pointer:coarse) and (max-width:767px){input{font-size:16px}}
input::placeholder{color:var(--muted);opacity:1}
input:focus-visible{outline:none;border-color:var(--ring);box-shadow:inset 0 0 0 1px var(--ring)}
input:disabled{opacity:.5;cursor:not-allowed;box-shadow:none}
.error{font:var(--xs) var(--sans);line-height:1.375;color:var(--destructive-text)}
.card{min-height:100vh;min-height:100dvh;display:flex;flex-direction:column;align-items:center;justify-content:center;
width:100%;max-width:352px;margin:auto;padding:24px 16px;text-align:center}
.card h1{margin-top:12px;font:600 var(--base) var(--sans)}
.card p{margin-top:4px;color:var(--muted)}
.card button{width:100%;height:40px;margin-top:16px;padding:0 32px}
.card .error{margin-top:12px;color:var(--destructive-text)}
.card small{display:block;margin-top:14px;font:var(--xs) var(--sans);color:var(--muted)}
.team{max-width:672px;margin:auto;padding:24px}
@media (max-width:767px){.team{padding:16px}}
.top{display:flex;align-items:center;justify-content:space-between;gap:12px}
.top button{flex:none}
.team>h1{margin:20px 0 12px;font:600 20px/26px var(--sans)}
.team>h2{margin:32px 0 12px;font:600 var(--sm) var(--sans)}
.list{padding:14px 16px;border:1px solid var(--border);border-radius:var(--radius-lg)}
.row{display:flex;flex-wrap:wrap;align-items:center;gap:10px 12px;min-height:32px;padding:10px 0}
.row:first-child{padding-top:0}.row:last-child{padding-bottom:0}
.row+.row{border-top:1px solid var(--border)}
.row>div{flex:1 1 100px;min-width:0;overflow-wrap:anywhere}
.row b{display:block;font-weight:500}
.row p{margin-top:2px;font:var(--xs) var(--sans);line-height:1.375;color:var(--muted)}
.row p.error{color:var(--destructive-text)}
.row.removed b{color:var(--muted)}
.row span{display:flex;gap:8px}
form,.link{display:flex;gap:8px}
form button,.link button{height:var(--field);padding:0 var(--pad)}
form button.outline{padding:0 16px}
#invite{margin-top:12px}
.slot{margin-top:8px}.slot:empty{display:none}
dialog .slot{margin:0}#open-error{text-align:right}
dialog{width:calc(100% - 32px);max-width:512px;padding:24px;border:1px solid var(--border);border-radius:var(--radius-xl);
color:inherit;background:var(--canvas);
box-shadow:0 24px 64px -24px rgb(0 0 0/65%)}
@media (prefers-color-scheme:dark){dialog{box-shadow:inset 0 1px rgb(255 255 255/4%),0 24px 72px -20px rgb(0 0 0/90%)}}
dialog::backdrop{background:rgb(0 0 0/40%)}
dialog[open]{display:grid;gap:16px;animation:zoom .2s}
dialog[open]::backdrop{animation:fade .2s}
dialog h2{font:600 var(--base) var(--sans);line-height:1;letter-spacing:-.025em}
dialog h2+p{margin-top:6px;color:var(--muted)}
.link input{font-family:var(--mono)}
.end{display:flex;justify-content:flex-end;gap:8px}
@media (max-width:639px){.end{flex-direction:column-reverse}}
@keyframes spin{to{transform:rotate(360deg)}}
@keyframes fade{from{opacity:0}}
@keyframes zoom{from{opacity:0;transform:scale(.95)}}
@keyframes rise{from{transform:translateY(100%)}}
@media (max-width:767px){
dialog{width:100%;max-width:none;margin:auto 0 0;padding:16px 16px calc(16px + env(safe-area-inset-bottom));border-radius:var(--radius-xl) var(--radius-xl) 0 0}
dialog[open]{animation-name:rise}}
@media (prefers-reduced-motion:reduce){dialog[open],dialog[open]::backdrop,.spin{animation:none}}
`;
const mark =
  '<svg viewBox="80 166 1112 1112" fill="currentColor" aria-hidden="true"><rect x="540" y="190" width="81" height="76"/><rect x="636" y="190" width="81" height="76"/><rect x="540" y="281" width="81" height="76"/><rect x="636" y="281" width="81" height="76"/><rect x="588" y="370" width="77" height="64"/><rect x="458" y="426" width="82" height="77"/><rect x="556" y="447" width="82" height="82"/><rect x="653" y="447" width="87" height="82"/><rect x="756" y="447" width="81" height="78"/><rect x="402" y="517" width="79" height="77"/><rect x="802" y="540" width="80" height="77"/><rect x="556" y="545" width="81" height="84"/><rect x="652" y="545" width="80" height="84"/><rect x="402" y="610" width="79" height="77"/><rect x="813" y="632" width="79" height="76"/><rect x="563" y="645" width="74" height="78"/><rect x="652" y="645" width="73" height="78"/><rect x="380" y="702" width="78" height="78"/><rect x="747" y="719" width="79" height="77"/><rect x="559" y="738" width="78" height="78"/><rect x="652" y="738" width="79" height="78"/><rect x="380" y="795" width="78" height="78"/><rect x="527" y="831" width="109" height="88"/><rect x="652" y="831" width="107" height="88"/><rect x="380" y="888" width="78" height="77"/><rect x="524" y="934" width="95" height="118"/><rect x="676" y="934" width="93" height="106"/><rect x="680" y="1056" width="89" height="91"/><rect x="525" y="1068" width="94" height="118"/><rect x="659" y="1163" width="87" height="90"/><rect x="525" y="1204" width="92" height="50"/></svg>';
// The app's "Spinner" icon.
const spinner =
  '<svg class="spin" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" aria-hidden="true"><path d="M12 3V6M12 18V21M21 12L18 12M6 12L3 12M18.3635 5.63672L16.2422 7.75804M7.75804 16.2422L5.63672 18.3635M18.3635 18.3635L16.2422 16.2422M7.75804 7.75804L5.63672 5.63672"/></svg>';

// The functions below run in the browser: page() sends their text.
function tools() {
  const $ = (id) => document.getElementById(id);
  const failed = "Couldn’t do that. Try again.";
  const updating = "Updating, try again in a few minutes";
  function el(tag, props, ...children) {
    const node = Object.assign(document.createElement(tag), props);
    node.append(...children);
    return node;
  }
  async function post(body) {
    try {
      const response = await fetch(location.pathname, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify(body),
        redirect: "error",
      });
      return await response.json();
    } catch {
      return { error: "Unavailable" };
    }
  }
  function only(...nodes) {
    $("team")?.remove();
    $("card").hidden = false;
    $("rest").replaceChildren(...nodes);
  }
  function card(title, note, ...rest) {
    only(el("h1", {}, title), el("p", {}, note), ...rest);
  }
  function update(...rest) {
    card("1ma is updating", "Try again in a few minutes.", ...rest);
  }
  function turn(button) {
    const mark = $("spinner").content.firstChild.cloneNode(true);
    button.prepend(mark);
    return mark;
  }
  return { $, el, post, only, card, update, turn, failed, updating };
}

function join({ $, post, card, update, turn, failed, updating }) {
  // The token stays in the address, so the page can be opened again until it is used.
  const invite = location.hash.slice(1);
  // Another link pasted into the same tab changes nothing else.
  addEventListener("hashchange", () => location.reload());
  const dead = () => card("This link doesn’t work", "Ask your administrator for a new link.");
  if (!/^[a-f0-9]{64}$/.test(invite)) return dead();
  $("card").hidden = false;
  $("open").onclick = async () => {
    $("open").disabled = true;
    $("error").hidden = true;
    $("card").ariaBusy = true;
    const mark = turn($("open"));
    const reply = await post({ invite });
    if (reply.url) return location.replace(reply.url);
    $("card").ariaBusy = false;
    if (reply.error === "Denied") return dead();
    $("open").disabled = false;
    mark.remove();
    // The button stays, so another try needs no reload.
    if (reply.error === updating) return update($("open"), $("error"));
    if (reply.error === "Try again in a minute")
      return card("Your 1ma is starting", "Try again in a minute.", $("open"), $("error"));
    $("error").textContent = failed;
    $("error").hidden = false;
  };
}

function team({ $, el, post, only, card, update, turn, failed, updating }) {
  let data;
  let busy = false;
  let pressed;
  let replacing = false;
  // One message at a time, beside what it is about.
  let error = {};
  const dialog = $("dialog");
  const say = (reply) =>
    ({
      Full: "Team is full.",
      "Key refused": "Key not accepted.",
      "Limit reached": "Monthly limit reached",
    })[reply.error] ?? failed;
  const problem = (where) =>
    error.where === where ? [el("p", { className: "error", role: "alert" }, error.text)] : [];
  const button = (text, onclick, className) =>
    el("button", { type: "button", textContent: text, disabled: busy, onclick, className });

  // Nothing starts while the list is read: it is drawn anew, or taken off the page.
  async function load() {
    wait(true);
    const reply = await post({ verb: "list" });
    if (!reply.error) {
      data = reply;
      wait(false);
      return true;
    }
    // What was read earlier may no longer be so.
    dialog.close();
    if (reply.error === "Denied") card("You’re signed out", "Ask 1ma for a new link.");
    else if (reply.error === updating) update();
    else only(el("p", { className: "error", role: "alert" }, failed));
    return false;
  }
  function wait(now) {
    busy = now;
    $("team").ariaBusy = now;
    for (const node of document.querySelectorAll("button, input")) node.disabled = now;
  }
  async function act(where, body, done) {
    for (const line of document.querySelectorAll("#team [role=alert]")) line.remove();
    wait(true);
    const mark = turn(pressed);
    const reply = await post(body);
    if (!reply.error) done?.();
    // The list also shows what a failed operation has already done. After a new
    // link for themselves the administrator is signed out, but sees the link first.
    const there = reply.invite || reply.url || (await load());
    error = reply.error ? { where, text: say(reply) } : {};
    if (reply.error === "Changed") error.where = body.slug;
    if (there) {
      wait(false);
      mark.remove();
      draw();
    }
    return reply;
  }
  async function make(where, name, body) {
    const known = data.people.length;
    const reply = await act(where, body);
    if (body.verb === "add" && (reply.invite || data.people.length > known)) $("name").value = "";
    if (reply.invite) shown(name, reply.invite);
    return reply;
  }
  function row(name, notes, className, ...buttons) {
    return el(
      "div",
      { className: "row " + className },
      el("div", {}, el("b", {}, name), ...notes),
      el("span", {}, ...buttons),
    );
  }
  // The request says which row it is about. If the person is no longer as listed, the
  // helper refuses, and the list is new: ask before signing out, else show the row.
  async function link(where, { slug, name, standing }) {
    const reply = await make(where, name, { verb: "link", slug, standing });
    if (reply.error !== "Changed" || !$("team")) return reply;
    const now = data.people.find((other) => other.slug === slug);
    if (now?.standing === "joined") question(now);
    else dialog.close();
    return reply;
  }
  function question(someone) {
    ask(
      `New link for ${someone.name}?`,
      `${someone.name} will be signed out on every device.`,
      "New link",
      "",
      (where) => link(where, someone),
    );
  }
  function person(someone) {
    const { slug, name, admin, standing, days } = someone;
    const removed = standing === "removed";
    const note = admin
      ? "Administrator"
      : removed
        ? `Removed. Erased in ${days} ${days === 1 ? "day" : "days"}`
        : standing === "invited" && "Invited";
    return row(
      name,
      [...(note ? [el("p", {}, note)] : []), ...problem(slug)],
      removed ? "removed" : "",
      button(
        "New link",
        () => (admin || standing === "joined" ? question(someone) : link(slug, someone)),
        "outline small",
      ),
      ...(admin || removed
        ? []
        : [
            button(
              "Remove",
              () =>
                ask(
                  `Remove ${name}?`,
                  `Access ends now. Chats and files are erased in 30 days. In Telegram, remove ${name} with /people.`,
                  "Remove",
                  "destructive",
                  (where) => act(where, { verb: "remove", slug }),
                ),
              "outline small",
            ),
          ]),
    );
  }
  function draw() {
    $("people").replaceChildren(...data.people.map(person));
    const { key } = data;
    $("model").hidden = !key || (key.connected && !replacing);
    $("saved").hidden = !key?.connected || replacing;
    $("cancel").hidden = !key?.connected;
    if (key) {
      const red = key.lastRefused
        ? "Key not accepted."
        : key.limitReached
          ? "Monthly limit reached"
          : "";
      $("saved").replaceChildren(
        row(
          key.provider,
          [red ? el("p", { className: "error" }, red) : el("p", {}, "Connected")],
          "",
          button(
            "Replace",
            () => {
              replacing = true;
              draw();
              $("key").focus();
            },
            "outline small",
          ),
        ),
      );
      $("key").placeholder = key.provider + " API key";
      $("key").ariaLabel = key.provider + " API key";
    }
    $("open-error").replaceChildren(...problem("open"));
    $("invite-error").replaceChildren(...problem("add"));
    $("dialog-error")?.replaceChildren(...problem("dialog"));
    $("key-error").replaceChildren(
      ...(key ? problem("key") : [el("p", { className: "error" }, failed)]),
    );
    $("team").hidden = false;
  }
  function show(title, note, ...rest) {
    dialog.replaceChildren(
      el("div", {}, el("h2", { id: "title" }, title), el("p", {}, note)),
      ...rest,
    );
    if (!dialog.open) dialog.showModal();
  }
  function ask(title, note, text, className, action) {
    error = {};
    draw();
    show(
      title,
      note,
      el("div", { id: "dialog-error", className: "slot" }),
      el(
        "div",
        { className: "end" },
        button("Cancel", () => dialog.close(), "outline"),
        button(
          text,
          async () => {
            const reply = await action("dialog");
            if (!reply.error && !reply.invite) dialog.close();
          },
          className,
        ),
      ),
    );
  }
  function shown(name, url) {
    const field = el("input", { readOnly: true, value: url, ariaLabel: "Link" });
    field.onfocus = () => field.select();
    const copy = button("Copy", async () => {
      try {
        await navigator.clipboard.writeText(url);
      } catch {
        return field.focus();
      }
      copy.textContent = "Copied";
      setTimeout(() => (copy.textContent = "Copy"), 2000);
    });
    // Otherwise the dialog starts in the field, scrolled to the end of the link.
    copy.autofocus = true;
    const done = async () => {
      dialog.close();
      if (await load()) draw();
    };
    show(
      `Link for ${name}`,
      "Works once, for 7 days.",
      el("div", { className: "link" }, field, copy),
      el("div", { className: "end" }, button("Done", done, "outline")),
    );
    dialog.oncancel = (event) => {
      event.preventDefault();
      done();
    };
  }
  // A handler that returns false would cancel the event too.
  const stay = (event) => {
    if (busy) event.preventDefault();
  };
  dialog.addEventListener("close", () => {
    // The event comes after the closing. By then the dialog may be open again.
    if (dialog.open) return;
    dialog.replaceChildren();
    dialog.oncancel = stay;
  });
  dialog.oncancel = stay;
  $("team").addEventListener("click", ({ target }) => (pressed = target), true);
  $("enter").onclick = async () => {
    const reply = await act("open", { verb: "open" });
    if (reply.url) location.assign(reply.url);
  };
  $("invite").onsubmit = (event) => {
    event.preventDefault();
    const name = $("name").value.trim();
    if (name && !busy) make("add", name, { verb: "add", name });
  };
  const close = () => {
    $("key").value = "";
    replacing = false;
  };
  $("cancel").onclick = () => {
    close();
    error = {};
    draw();
    $("saved").querySelector("button").focus();
  };
  $("model").onsubmit = (event) => {
    event.preventDefault();
    const key = $("key").value.trim();
    if (!key || busy) return;
    act("key", { verb: "key", key }, close);
  };
  load().then((there) => there && draw());
}

const bodies = {
  join: `<h1>Your 1ma is ready</h1><button id="open" type="button">Open</button>
<p class="error" id="error" role="alert" hidden></p><small>Your company can request a copy of your chats.</small>`,
  team: "",
  ended: "<h1>Your access has ended</h1>",
};
const escape = (text) => text.replace(/[&<>"]/g, (c) => `&#${c.charCodeAt()};`);

export function page(name, company) {
  const nonce = randomBytes(24).toString("base64");
  const brand = `<div class="brand">${mark}${escape(company)}</div>`;
  const card = `<main class="card" id="card"${name === "ended" ? "" : " hidden"}>${brand}
<div id="rest">${bodies[name]}</div></main>`;
  const list = `<main class="team" id="team" hidden>
<div class="top">${brand}<button class="outline small" id="enter" type="button">Open 1ma</button></div><div class="slot" id="open-error"></div>
<h1>Team</h1><div class="list" id="people"></div>
<form id="invite"><input id="name" placeholder="Name" aria-label="Name" maxlength="60" autocomplete="off"><button>Invite</button></form><div class="slot" id="invite-error"></div>
<h2>AI key</h2><div class="list" id="saved" hidden></div>
<form id="model" hidden><input id="key" type="password" maxlength="512" autocomplete="off" autocapitalize="off" spellcheck="false"><button class="outline" id="cancel" type="button">Cancel</button><button>Save</button></form><div class="slot" id="key-error"></div>
<dialog id="dialog" aria-labelledby="title"></dialog></main>`;
  const run = { join, team }[name];
  return {
    csp: `default-src 'none'; script-src 'nonce-${nonce}'; style-src 'nonce-${nonce}'; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'`,
    html: `<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover"><title>1ma</title>
<style nonce="${nonce}">${style}</style>
${card}${name === "team" ? list : ""}
${
  run
    ? `<template id="spinner">${spinner}</template>
<script nonce="${nonce}">(${run})((${tools})())</script>`
    : ""
}</html>`,
  };
}
