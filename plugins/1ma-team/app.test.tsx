// @vitest-environment jsdom
import { loadPluginApp, renderSlot } from "@get-bb/plugin-sdk/testing/app";
import { act, cleanup, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { toast } from "sonner";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Checked, Row } from "./src/contract.js";
import { refusal, strings } from "./strings.js";

vi.mock("sonner", () => ({ toast: { error: vi.fn(), success: vi.fn() } }));
globalThis.ResizeObserver ??= class {
  observe() {}
  unobserve() {}
  disconnect() {}
};

const app = await loadPluginApp(() => import("./app.js"));
const panel = app.navPanels[0]!;
const time = `${new Date().getFullYear()}-12-02T12:00:00`;
const file = (name: string, more: Partial<Row> = {}) =>
  ({ name, folder: false, version: "1", size: 296_000, time, who: "Anna", ...more }) as Row;

let folders: Record<string, Row[]>;
let calls: Record<string, (input: never) => unknown>;

beforeEach(() => {
  folders = { "": [{ name: "Client docs", folder: true }, file("Price list.pdf")] };
  calls = {
    list: ({ path }: { path: string }) =>
      folders[path] ? { items: folders[path], next: null } : { code: "missing" },
    check: ({ files }: { files: unknown[] }) => ({ files: files.map(() => ({})) }),
    createFolder: () => ({}),
    remove: () => ({}),
  };
});
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
  vi.unstubAllGlobals();
});

/** The page or one of its two parts in bb's title bar. */
const show = (component = panel.component, subPath = "") =>
  renderSlot(
    { ...panel, component } as typeof panel,
    { subPath },
    { pluginId: "1ma-team", rpc: calls as never },
  );
const toolbar = (subPath = "") => show(panel.headerContent as typeof panel.component, subPath);
const pick = (...files: File[]) =>
  act(async () => {
    const input = document.querySelector<HTMLInputElement>("[data-picker=files]")!;
    fireEvent.change(input, { target: { files } });
  });
const menu = async (name: string) => {
  fireEvent.keyDown(await screen.findByLabelText(strings.more(name)), { key: "Enter" });
  return within(await screen.findByRole("menu"));
};

describe("the list", () => {
  it("shows name, size, who and when; a folder only its name", async () => {
    show();
    const [folder, row] = await screen.findAllByRole("listitem");
    expect(folder!.textContent).toBe("Client docs");
    expect(row!.textContent).toBe("Price list.pdf290 KBAnna, Dec 2");
    screen.getByText(strings.everyone);
  });

  it("follows every page of a long folder", async () => {
    calls.list = ({ after }: { after: string | null }) =>
      after ? { items: [file("b")], next: null } : { items: [file("a")], next: "a" };
    show();
    expect(await screen.findAllByRole("listitem")).toHaveLength(2);
  });

  it("filters by name and says when nothing is left", async () => {
    show();
    await screen.findByText("Price list.pdf");
    fireEvent.change(screen.getByPlaceholderText(strings.search), { target: { value: "PRICE" } });
    expect(screen.getAllByRole("listitem")).toHaveLength(1);
    fireEvent.change(screen.getByPlaceholderText(strings.search), { target: { value: "zzz" } });
    screen.getByText(strings.nothingFound);
  });

  it("says when it is empty and when there is no answer", async () => {
    folders[""] = [];
    show();
    await screen.findByText(strings.noFiles);
    cleanup();
    calls.list = () => ({ code: "unavailable" });
    show();
    expect((await screen.findByRole("alert")).textContent).toBe(refusal("unavailable"));
  });

  it("opens a folder, and leaves one that is gone", async () => {
    const page = show();
    fireEvent.click(await screen.findByText("Client docs"));
    expect(page.inspection.navigateCalls).toMatchObject([
      { path: "files", options: { subPath: "Client docs" } },
    ]);
    cleanup();
    const gone = show(panel.component, "Old%20folder");
    await waitFor(() =>
      expect(gone.inspection.navigateCalls).toMatchObject([
        { path: "files", options: { subPath: "", replace: true } },
      ]),
    );
  });

  it("deletes without a question and looks again", async () => {
    const page = show();
    const items = await menu("Price list.pdf");
    folders[""] = [];
    fireEvent.click(items.getByText(strings.delete));
    await screen.findByText(strings.noFiles);
    expect(toast.success).toHaveBeenCalledWith("Price list.pdf moved to Trash");
    expect(page.inspection.rpcCalls).toContainEqual(
      expect.objectContaining({ method: "remove", input: { path: "Price list.pdf" } }),
    );
  });

  it("offers no download of a folder", async () => {
    show();
    const items = await menu("Client docs");
    expect(items.getAllByRole("menuitem").map((item) => item.textContent)).toEqual([
      strings.delete,
    ]);
  });

  it("looks again when the person comes back", async () => {
    show();
    await screen.findByText("Price list.pdf");
    folders[""] = [file("New.pdf")];
    fireEvent.focus(window);
    await screen.findByText("New.pdf");
  });
});

describe("the title bar", () => {
  it("leads back from a folder", async () => {
    const line = show(panel.experimental_headerTitle as typeof panel.component, "A%26B/C");
    expect(screen.getByRole("heading").textContent).toBe("C");
    fireEvent.click(screen.getByText("A&B"));
    fireEvent.click(screen.getByText(strings.title));
    expect(line.inspection.navigateCalls).toMatchObject([
      { options: { subPath: "A&B" } },
      { options: { subPath: "" } },
    ]);
  });

  it("leaves its buttons to the page on a narrow screen", async () => {
    vi.stubGlobal("matchMedia", (query: string) => ({
      matches: query.includes("max-width"),
      addEventListener() {},
      removeEventListener() {},
    }));
    toolbar();
    expect(screen.queryByText(strings.upload)).toBeNull();
    cleanup();
    show();
    screen.getByText(strings.newFolder);
    screen.getByText(strings.upload);
    await screen.findByText("Price list.pdf");
  });

  it("makes folders only at the top, and says why not", async () => {
    toolbar("Client%20docs");
    expect(screen.queryByText(strings.newFolder)).toBeNull();
    cleanup();
    calls.createFolder = () => ({ code: "taken" });
    const bar = toolbar();
    fireEvent.click(screen.getByText(strings.newFolder));
    const name = await screen.findByPlaceholderText(strings.name);
    fireEvent.change(name, { target: { value: "A/B" } });
    fireEvent.click(screen.getByText(strings.create));
    await screen.findByText(refusal("name"));
    fireEvent.change(name, { target: { value: " Client docs " } });
    fireEvent.click(screen.getByText(strings.create));
    await screen.findByText(refusal("taken"));
    expect(bar.inspection.rpcCalls).toMatchObject([
      { method: "createFolder", input: { path: "Client docs" } },
    ]);
  });
});

describe("Upload", () => {
  const sent: { url: URL; init: RequestInit }[] = [];
  let reply: Checked[];
  beforeEach(() => {
    sent.length = 0;
    reply = [];
    vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
      sent.push({ url: new URL(url, "http://x"), init });
      const answer = reply.shift() ?? { version: "2" };
      return Response.json(answer, { status: "code" in answer ? 409 : 200 });
    });
  });
  const there = { code: "exists", version: "7", size: 1, time, who: "Boris" } as const;

  it("saves into the open folder and says so", async () => {
    toolbar("Client%20docs");
    await pick(new File(["x"], "a.txt"));
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith(strings.uploaded));
    expect(sent[0]!.url.searchParams.get("path")).toBe("Client docs/a.txt");
    expect(sent[0]!.url.searchParams.has("from")).toBe(false);
    expect(sent[0]!.init).toMatchObject({
      method: "PUT",
      headers: { "content-type": "application/json" },
    });
  });

  it("replaces only after the question, and only the version it named", async () => {
    calls.check = () => ({ files: [there] });
    toolbar();
    await pick(new File(["x"], "a.txt"));
    await screen.findByText("Replace “a.txt”?");
    screen.getByText("Last saved by Boris, Dec 2");
    expect(sent).toHaveLength(0);
    fireEvent.click(screen.getByText(strings.replace));
    await waitFor(() => expect(toast.success).toHaveBeenCalled());
    expect(sent[0]!.url.searchParams.get("from")).toBe("7");
  });

  it("changes nothing after Cancel", async () => {
    calls.check = () => ({ files: [there] });
    toolbar();
    await pick(new File(["x"], "a.txt"));
    fireEvent.click(await screen.findByText(strings.cancel));
    await screen.findByText(strings.upload);
    expect(sent).toHaveLength(0);
    expect(toast.success).not.toHaveBeenCalled();
  });

  it("asks one question about several files", async () => {
    calls.check = () => ({ files: [there, there] });
    toolbar();
    await pick(new File(["x"], "a.txt"), new File(["x"], "b.txt"));
    await screen.findByRole("heading", { name: strings.replaceMany(2) });
    expect(screen.getAllByRole("listitem").map((row) => row.textContent)).toEqual([
      "a.txtLast saved by Boris, Dec 2",
      "b.txtLast saved by Boris, Dec 2",
    ]);
  });

  it("names every file that stayed out, with the reason", async () => {
    calls.check = () => ({ files: [{ code: "type" }, { code: "archive" }, {}] });
    reply = [{ code: "full" }];
    toolbar();
    await pick(new File(["x"], "a.exe"), new File(["x"], "b.zip"), new File(["x"], "c.txt"));
    await screen.findByText(strings.notAdded);
    expect(screen.getAllByRole("listitem").map((row) => row.textContent)).toEqual([
      `a.exe${refusal("type")}`,
      `b.zip${refusal("archive")}`,
      `c.txt${refusal("full")}`,
    ]);
    expect(toast.success).not.toHaveBeenCalled();
  });

  it("replaces nothing for a person who has left the page", async () => {
    let go: (answer: unknown) => void = () => {};
    calls.check = () => new Promise((done) => (go = done));
    const bar = toolbar();
    await pick(new File(["x"], "a.txt"));
    bar.lifecycle.unmount();
    await act(async () => go({ files: [there] }));
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith(strings.notAdded));
    expect(sent).toHaveLength(0);
  });
});
