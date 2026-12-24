// What the Team page knows and does. It stands outside the drawing, because the ready
// dialog draws its content anew when the window becomes a phone's, and keeps the last
// content while it fades out.
import { failed, post, updating } from "./post";

export interface Person {
  slug: string;
  name: string;
  admin: boolean;
  standing: "invited" | "joined" | "removed";
  days?: number;
}
export interface List {
  people: Person[];
  key?: {
    provider: string;
    connected: boolean;
    lastRefused: boolean;
    limitReached: boolean;
  } | null;
}
interface Request {
  verb: string;
  slug?: string;
  name?: string;
  key?: string;
  standing?: string;
}
type Reply = Partial<List> & { error?: string; invite?: string; url?: string };
export interface Question {
  kind: "question";
  n: number;
  title: string;
  note: string;
  text: string;
  destructive: boolean;
  run: () => Promise<Reply>;
}
export interface Link {
  kind: "link";
  n: number;
  title: string;
}
interface View {
  list?: List;
  // Instead of the list.
  card?: "signed out" | "updating" | "failed";
  busy: boolean;
  // One message at a time, beside what it is about: a person's row, or "open", "add",
  // "key" and "dialog". The same words tell whose button turns.
  working?: string;
  error?: { where: string; text: string };
  replacing: boolean;
  dialog?: Question | Link;
}

let view: View = { busy: true, replacing: false };
const listeners = new Set<() => void>();
export const read = () => view;
export function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => void listeners.delete(listener);
}
function set(patch: Partial<View>) {
  view = { ...view, ...patch };
  for (const listener of listeners) listener();
}
const field = (id: string) => document.getElementById(id) as HTMLInputElement;

const say = (error: string) =>
  ({
    Full: "Team is full.",
    "Key refused": "Key not accepted.",
    "Limit reached": "Monthly limit reached",
  })[error] ?? failed;

// Nothing starts while the list is read: it is drawn anew, or taken off the page.
async function load() {
  const reply = await post<Reply>({ verb: "list" });
  if (!reply.error) {
    set({ list: reply as List });
    return true;
  }
  // What was read earlier may no longer be so.
  shut();
  const card =
    reply.error === "Denied" ? "signed out" : reply.error === updating ? "updating" : "failed";
  set({ list: undefined, card });
  return false;
}
export async function reload() {
  set({ busy: true });
  if (await load()) set({ busy: false });
}
async function act(where: string, body: Request, done?: () => Partial<View>) {
  set({ busy: true, working: where, error: undefined });
  const reply: Reply = await post<Reply>(body);
  const after = reply.error
    ? {
        error: {
          where: reply.error === "Changed" ? body.slug! : where,
          text: say(reply.error),
        },
      }
    : done?.();
  // The list also shows what a failed operation has already done. After a new
  // link for themselves the administrator is signed out, but sees the link first.
  if (reply.invite || reply.url || (await load()))
    set({ busy: false, working: undefined, ...after });
  return reply;
}
async function make(where: string, name: string, body: Request) {
  const known = view.list!.people.length;
  const reply = await act(where, body);
  if (body.verb === "add" && (reply.invite || (view.list?.people.length ?? 0) > known))
    field("name").value = "";
  if (reply.invite) {
    link = reply.invite;
    show({ kind: "link", title: `Link for ${name}` });
  }
  return reply;
}
// The request says which row it is about. If the person is no longer as listed, the
// helper refuses, and the list is new: ask before signing out, else show the row.
async function renew(where: string, { slug, name, standing }: Person) {
  const reply = await make(where, name, { verb: "link", slug, standing });
  if (reply.error !== "Changed" || !view.list) return reply;
  const now = view.list.people.find((other) => other.slug === slug);
  if (now?.standing === "joined") askToRenew(now);
  else shut();
  return reply;
}
function askToRenew(person: Person) {
  ask({
    title: `New link for ${person.name}?`,
    note: `${person.name} will be signed out on every device.`,
    text: "New link",
    destructive: false,
    run: () => renew("dialog", person),
  });
}
export function newLink(person: Person) {
  if (person.admin || person.standing === "joined") askToRenew(person);
  else void renew(person.slug, person);
}
export const remove = ({ slug, name }: Person) =>
  ask({
    title: `Remove ${name}?`,
    note: `Access ends now. Chats and files are erased in 30 days. Files in the company folder stay. In Telegram, remove ${name} with /people.`,
    text: "Remove",
    destructive: true,
    run: () => act("dialog", { verb: "remove", slug }),
  });
export async function enter() {
  const { url } = await act("open", { verb: "open" });
  if (url) location.assign(url);
}
export function invite() {
  const name = field("name").value.trim();
  if (name && !view.busy) void make("add", name, { verb: "add", name });
}
// A key stands only in its field.
function forgetKey() {
  field("key").value = "";
  return { replacing: false };
}
export function saveKey() {
  const key = field("key").value.trim();
  if (key && !view.busy) void act("key", { verb: "key", key }, forgetKey);
}
export const replaceKey = () => set({ replacing: true });
export const keepKey = () => set({ ...forgetKey(), error: undefined });

// The dialogs. Whether one is open is told here alone, and from the moment it is closed
// no press in what is still seen of it does anything. The one-time link is never part of
// what a dialog is given, so nothing of it stays in the page after that moment.
let count = 0;
let link = "";
let watcher: CloseWatcher | undefined;
function show(next: Omit<Question, "n"> | Omit<Link, "n">) {
  watch();
  set({ dialog: { ...next, n: ++count } as Question | Link });
}
const ask = (question: Omit<Question, "n" | "kind">) => {
  set({ error: undefined });
  show({ kind: "question", ...question });
};
function shut() {
  watcher?.destroy();
  if (view.dialog?.kind === "link") {
    link = "";
    const input = document.querySelector<HTMLInputElement>("[data-link]");
    if (input) input.value = "";
  }
  if (view.dialog) set({ dialog: undefined });
}
export const isOpen = (dialog: Question | Link) => view.dialog === dialog;
export const linkOf = (dialog: Link) => (isOpen(dialog) ? link : "");
export function cancel(dialog: Question) {
  if (isOpen(dialog)) shut();
}
export function done(dialog: Link) {
  if (!isOpen(dialog)) return;
  shut();
  void reload();
}
export async function confirm(dialog: Question) {
  if (!isOpen(dialog)) return;
  const reply = await dialog.run();
  if (!reply.error && !reply.invite) shut();
}

// A request to close, by Escape or by what a phone has for it. While an operation runs
// the first one is refused; the second one with no press in between is not.
let refused = false;
for (const type of ["pointerdown", "keydown"])
  addEventListener(
    type,
    (event) => {
      if (!(event instanceof KeyboardEvent && event.key === "Escape")) refused = false;
    },
    true,
  );
function refuse() {
  if (!view.busy || refused) return false;
  refused = true;
  return true;
}
function finish() {
  if (view.dialog?.kind === "link") done(view.dialog);
  else shut();
}
export function requestClose() {
  if (view.dialog && !refuse()) finish();
}
// Android's Back does not come as a key. Without this it would leave the page.
function watch() {
  watcher?.destroy();
  if (!("CloseWatcher" in window)) return;
  watcher = new CloseWatcher();
  watcher.oncancel = (event) => {
    if (event.cancelable && refuse()) event.preventDefault();
  };
  watcher.onclose = finish;
}
