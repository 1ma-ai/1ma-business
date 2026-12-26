import { describe, expect, it } from "vitest";
import type { Checked } from "./contract.js";
import { day, folderOf, placeFrom, size } from "./format.js";
import { CHECKED_AT_ONCE, CHECKED_BYTES } from "./limits.js";
import { upload, type Picked, type UploadSteps } from "./upload.js";

const picked = (...paths: string[]): Picked[] =>
  paths.map((path) => ({ path, file: new File(["x"], path) }));
const there = (version: string): Checked => ({
  code: "exists",
  version,
  size: 1,
  time: "2026-12-20T10:00:00Z",
  who: "Boris",
});

/** Answers by file, one after another; everything not named here is fine. */
function person(answers: {
  check?: Record<string, Checked>;
  send?: Record<string, Checked[]>;
  replace?: boolean[];
}) {
  const log: string[] = [];
  const steps: UploadSteps = {
    check: async (files) => files.map(({ path }) => answers.check?.[path] ?? {}),
    send: async ({ path }, from) => {
      log.push(from ? `${path} over ${from}` : path);
      return answers.send?.[path]?.shift() ?? {};
    },
    replace: async (files) => {
      log.push(`? ${files.map(({ path, saved }) => `${path} ${saved.version}`).join(", ")}`);
      return answers.replace?.shift() ?? false;
    },
    progress: () => {},
  };
  return { log, steps };
}

describe("upload", () => {
  it("asks once about all that exists, before anything is sent", async () => {
    const { log, steps } = person({ check: { a: there("1"), c: there("5") }, replace: [true] });
    expect(await upload(picked("a", "b", "c"), steps)).toEqual({ saved: 3, notAdded: [] });
    expect(log).toEqual(["? a 1, c 5", "b", "a over 1", "c over 5"]);
  });

  it("checks a large choice in pieces and still asks once", async () => {
    const paths = Array.from({ length: 2 * CHECKED_AT_ONCE + 1 }, (_, index) => `${index}`);
    const last = paths.at(-1)!;
    const { log, steps } = person({ check: { 0: there("1"), [last]: there("5") } });
    const pieces: number[] = [];
    const check = steps.check;
    steps.check = (files) => {
      pieces.push(files.length);
      return check(files);
    };
    expect((await upload(picked(...paths), steps)).saved).toBe(paths.length - 2);
    expect(pieces).toEqual([CHECKED_AT_ONCE, CHECKED_AT_ONCE, 1]);
    expect(log.filter((line) => line.startsWith("?"))).toEqual([`? 0 1, ${last} 5`]);
  });

  it("never sends a list the service refuses, however long the paths", async () => {
    // Fewer files than one check takes, more bytes.
    const long = Array.from({ length: 90 }, (_, index) => `${index}${'"Ж'.repeat(2000)}`);
    const name: Checked = { code: "name" };
    const { log, steps } = person({
      check: {
        a: there("1"),
        z: there("5"),
        ...Object.fromEntries(long.map((one) => [one, name])),
      },
    });
    const sizes: number[] = [];
    const check = steps.check;
    steps.check = (files) => {
      sizes.push(Buffer.byteLength(JSON.stringify(files)));
      return check(files);
    };
    const { saved, notAdded } = await upload(picked("a", ...long, "short.txt", "z"), steps);
    expect(sizes.length).toBeGreaterThan(1);
    expect(Math.max(...sizes)).toBeLessThanOrEqual(CHECKED_BYTES);
    expect([saved, log]).toEqual([1, ["? a 1, z 5", "short.txt"]]);
    expect(notAdded).toEqual(long.map((path) => ({ path, code: "name" })));
  });

  it("leaves what exists alone after Cancel and saves the rest", async () => {
    const { log, steps } = person({ check: { a: there("1") }, replace: [false] });
    expect(await upload(picked("a", "b"), steps)).toEqual({ saved: 1, notAdded: [] });
    expect(log).toEqual(["? a 1", "b"]);
  });

  it("asks again when someone saved in between", async () => {
    const { log, steps } = person({
      check: { a: there("1") },
      send: { a: [there("2")] },
      replace: [true, false],
    });
    expect(await upload(picked("a"), steps)).toEqual({ saved: 0, notAdded: [] });
    expect(log).toEqual(["? a 1", "a over 1", "? a 2"]);
  });

  it("names what stayed out, and is silent about system files", async () => {
    const { log, steps } = person({
      check: { "x.exe": { code: "type" }, ".DS_Store": { code: "skipped" } },
      send: { b: [{ code: "full" }] },
    });
    expect(await upload(picked("x.exe", ".DS_Store", "b", "c"), steps)).toEqual({
      saved: 1,
      notAdded: [
        { path: "x.exe", code: "type" },
        { path: "b", code: "full" },
      ],
    });
    expect(log).toEqual(["b", "c"]);
  });

  it("tries no more files once there is no answer", async () => {
    const { log, steps } = person({ send: { a: [{ code: "unavailable" }] } });
    expect((await upload(picked("a", "b"), steps)).notAdded).toEqual([
      { path: "a", code: "unavailable" },
      { path: "b", code: "unavailable" },
    ]);
    expect(log).toEqual(["a"]);
  });
});

describe("what a row shows", () => {
  it("writes days and sizes", () => {
    const now = new Date(2026, 11, 22);
    expect(day(new Date(2026, 11, 20, 12).toISOString(), now)).toBe("Dec 20");
    expect(day(new Date(2025, 2, 1, 12).toISOString(), now)).toBe("Mar 1, 2025");
    expect([0, 1, 290 * 1024, 2.14 * 1024 ** 2, 3 * 1024 ** 2, 48 * 1024 ** 2].map(size)).toEqual([
      "0 KB",
      "1 KB",
      "290 KB",
      "2.1 MB",
      "3 MB",
      "48 MB",
    ]);
  });

  it("writes a file's place from the open folder", () => {
    expect(placeFrom("", "a.txt")).toBe("a.txt");
    expect(placeFrom("Photos", "Photos/a.txt")).toBe("a.txt");
    expect(placeFrom("", "Photos/2026/a.txt")).toBe("Photos / 2026 / a.txt");
    // The person has gone to another folder meanwhile.
    expect(placeFrom("Pho", "Photos/a.txt")).toBe("Photos / a.txt");
  });

  it("reads the folder from the address", () => {
    expect(folderOf("Client%20docs/100%25")).toBe("Client docs/100%");
    expect(folderOf("")).toBe("");
  });
});
