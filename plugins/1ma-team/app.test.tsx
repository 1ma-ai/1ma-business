// @vitest-environment jsdom
import { loadPluginApp, renderSlot } from "@get-bb/plugin-sdk/testing/app";
import { act, cleanup, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { toast } from "sonner";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { COARSE_POINTER_COMPACT_ROW_HEIGHT_CLASS } from "./components/ui/coarse-pointer-sizing.js";
import type { Checked, Row } from "./src/contract.js";
import { refusal, strings } from "./strings.js";

vi.mock("sonner", () => ({ toast: { error: vi.fn(), success: vi.fn() } }));
const saveFile = vi.hoisted(() => vi.fn(async () => "started"));
vi.mock("@get-bb/plugin-sdk/app", async (original) => ({
  ...(await original<object>()),
  experimental_saveFile: saveFile,
}));
globalThis.ResizeObserver ??= class {
  observe() {}
  unobserve() {}
  disconnect() {}
};

const app = await loadPluginApp(() => import("./app.js"));
const panel = app.navPanels[0]!;
const time = `${new Date().getFullYear()}-12-02T12:00:00`;
const file = (name: string, more: Partial<Row> = {}) =>
  ({
    name,
    folder: false,
    version: "1",
    size: 296_000,
    time,
    who: "Anna",
    text: null,
    ...more,
  }) as Row;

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
const rows = () => Array.from(document.querySelectorAll<HTMLElement>("[data-resource-row]"));
const menu = async (name: string) => {
  fireEvent.keyDown(await screen.findByLabelText(strings.more(name)), { key: "Enter" });
  return within(await screen.findByRole("menu"));
};

describe("the list", () => {
  it("shows name, size, who and when; a folder only its name", async () => {
    show();
    await screen.findByText("Price list.pdf");
    expect(rows().map((row) => row.textContent)).toEqual([
      "Client docs",
      "Price list.pdf290 KB·Anna, Dec 2",
    ]);
    screen.getByText(strings.everyone);
  });

  it("says which document has no readable text, and nothing about the others", async () => {
    folders[""] = [
      file("a.txt"),
      file("b.pdf", { text: "waiting" }),
      file("c.pdf", { text: "unreadable" }),
    ];
    show();
    await screen.findByText("c.pdf");
    expect(rows().map((row) => row.textContent)).toEqual([
      "a.txt290 KB·Anna, Dec 2",
      "b.pdf290 KB·Anna, Dec 2",
      "c.pdf290 KB·Anna, Dec 2·Text not readable",
    ]);
  });

  it("looks again by itself only while a document is being read", async () => {
    vi.useFakeTimers();
    try {
      folders[""] = [file("b.pdf", { text: "waiting" })];
      const page = show();
      const after = async (time: number) => {
        await act(() => vi.advanceTimersByTimeAsync(time));
        return page.inspection.rpcCalls.length;
      };
      expect(await after(0)).toBe(1);
      expect(await after(4999)).toBe(1);
      expect(await after(1)).toBe(2);
      folders[""] = [file("b.pdf", { text: "unreadable" })];
      expect(await after(5000)).toBe(3);
      screen.getByText(strings.notReadable);
      expect(await after(60_000)).toBe(3);
    } finally {
      vi.useRealTimers();
    }
  });

  it("follows every page of a long folder", async () => {
    calls.list = ({ after }: { after: string | null }) =>
      after ? { items: [file("b")], next: null } : { items: [file("a")], next: "a" };
    show();
    await screen.findByText("b");
    expect(rows()).toHaveLength(2);
  });

  it("filters by name and says when nothing is left", async () => {
    show();
    await screen.findByText("Price list.pdf");
    fireEvent.change(screen.getByPlaceholderText(strings.search), { target: { value: "PRICE" } });
    expect(rows()).toHaveLength(1);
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
    within(await screen.findByRole("alert")).getByText(refusal("unavailable"));
    calls.list = () => ({ items: [file("a")], next: null });
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    await screen.findByText("a");
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("shows that a slow folder is on its way", async () => {
    calls.list = () => new Promise(() => {});
    show();
    expect(screen.queryByRole("status")).toBeNull();
    expect((await screen.findByRole("status")).textContent).toBe(strings.loading);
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

  it("downloads a file on a click, on its name, beside it or from its menu", async () => {
    folders[""] = [file("A&B.pdf")];
    show(panel.component);
    const name = await screen.findByRole("button", { name: "Download: A&B.pdf" });
    const once = () => {
      expect(saveFile.mock.calls).toEqual([
        [{ fileName: "A&B.pdf", url: "/api/v1/plugins/1ma-team/http/file?path=A%26B.pdf" }],
      ]);
      saveFile.mockClear();
    };
    fireEvent.click(name);
    once();
    fireEvent.click(rows()[0]!);
    once();
    fireEvent.click((await menu("A&B.pdf")).getByText(strings.download));
    once();
    fireEvent.click((await menu("A&B.pdf")).getByText(strings.delete));
    await waitFor(() => expect(toast.success).toHaveBeenCalled());
    expect(saveFile).not.toHaveBeenCalled();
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

  it("gives a finger what the app's own rows give it", () => {
    show(panel.experimental_headerTitle as typeof panel.component, "A");
    expect(screen.getByText(strings.title).className).toContain(
      COARSE_POINTER_COMPACT_ROW_HEIGHT_CLASS,
    );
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

  it("makes a folder in the open one, and says why not", async () => {
    calls.createFolder = () => ({ code: "taken" });
    const bar = toolbar("Client%20docs");
    fireEvent.click(screen.getByText(strings.newFolder));
    const name = await screen.findByPlaceholderText(strings.name);
    fireEvent.change(name, { target: { value: "A/B" } });
    fireEvent.click(screen.getByText(strings.create));
    await screen.findByText(refusal("name"));
    fireEvent.change(name, { target: { value: " Drafts " } });
    fireEvent.click(screen.getByText(strings.create));
    await screen.findByText(refusal("taken"));
    expect(bar.inspection.rpcCalls).toMatchObject([
      { method: "createFolder", input: { path: "Client docs/Drafts" } },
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

  it("offers files or a whole folder", async () => {
    toolbar();
    const opened: string[] = [];
    for (const input of document.querySelectorAll<HTMLInputElement>("[data-picker]"))
      input.click = () => void opened.push(input.dataset.picker!);
    for (const item of [strings.uploadFiles, strings.uploadFolder]) {
      fireEvent.keyDown(screen.getByText(strings.upload), { key: "Enter" });
      fireEvent.click(within(await screen.findByRole("menu")).getByText(item));
    }
    expect(opened).toEqual(["files", "folder"]);
  });

  it("gives all files of one choice one operation, the next choice another", async () => {
    toolbar();
    await pick(new File(["x"], "a.txt"), new File(["x"], "b.txt"));
    await waitFor(() => expect(toast.success).toHaveBeenCalledTimes(1));
    await pick(new File(["x"], "c.txt"));
    await waitFor(() => expect(toast.success).toHaveBeenCalledTimes(2));
    const [a, b, c] = sent.map(({ url }) => url.searchParams.get("op"));
    expect(a).toMatch(/^[0-9a-f]{32}$/);
    expect(b).toBe(a);
    expect(c).toMatch(/^[0-9a-f]{32}$/);
    expect(c).not.toBe(a);
  });

  it("names a file with its place in the open folder", async () => {
    const inFolder = (path: string) => {
      const chosen = new File(["x"], path.split("/").at(-1)!);
      Object.defineProperty(chosen, "webkitRelativePath", { value: path });
      return chosen;
    };
    calls.check = () => ({ files: [there, there, { code: "type" }, { code: "type" }] });
    toolbar("Client%20docs");
    await pick(...["Photos/a.txt", "b.txt", "Photos/2026/c.exe", "d.exe"].map(inFolder));
    await screen.findByRole("heading", { name: strings.replaceMany(2) });
    expect(screen.getByRole("dialog").getAttribute("aria-describedby")).toBeNull();
    expect(screen.getAllByText(strings.replaceMany(2))).toHaveLength(1);
    expect(screen.getAllByRole("listitem").map((row) => row.textContent)).toEqual([
      "Photos / a.txtLast saved by Boris, Dec 2",
      "b.txtLast saved by Boris, Dec 2",
    ]);
    fireEvent.click(screen.getByText(strings.cancel));
    await screen.findByText(strings.notAdded);
    expect(screen.getAllByRole("listitem").map((row) => row.textContent)).toEqual([
      `Photos / 2026 / c.exe${refusal("type")}`,
      `d.exe${refusal("type")}`,
    ]);
    fireEvent.click(screen.getAllByText(strings.close)[0]!);
    calls.check = () => ({ files: [there] });
    await pick(inFolder("Photos/a.txt"));
    await screen.findByText("Replace “Photos / a.txt”?");
    screen.getByText("Last saved by Boris, Dec 2");
  });

  it("cuts nothing of a long path in either dialog", async () => {
    // jsdom has no layout: cloud/team/test/page.mjs measures the lines.
    const whole = () => {
      for (const row of screen.getAllByRole("listitem")) {
        expect(within(row).getByText(/^long/).parentElement!.className).toContain("break-words");
        for (const part of [row, ...row.querySelectorAll("*")]) {
          expect(part.className).not.toMatch(/truncate|ellipsis|overflow|line-clamp|whitespace/);
          expect(part.hasAttribute("title")).toBe(false);
        }
      }
    };
    calls.check = () => ({ files: [there, there, { code: "type" }] });
    toolbar();
    await pick(...["a", "b", "c"].map((end) => new File(["x"], `${"long ".repeat(23)}${end}`)));
    await screen.findByText(strings.replaceMany(2));
    whole();
    fireEvent.click(screen.getByText(strings.cancel));
    await screen.findByText(strings.notAdded);
    whole();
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
