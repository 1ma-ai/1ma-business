// The finder's tests that need no model run with the repository's own; those with the models run in finder.yml.
import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { readdirSync } from "node:fs";
import path from "node:path";
import { describe, it } from "node:test";
import { fileURLToPath } from "node:url";
import { promisify } from "node:util";

const directory = fileURLToPath(new URL("../../cloud/finder/test/plain/", import.meta.url));
const files = readdirSync(directory).filter((name) => /^test_.*\.py$/.test(name));

describe("finder", { concurrency: 2 }, () => {
  it("has its tests", () => assert.equal(files.length, 7));
  for (const name of files)
    it(name, () => promisify(execFile)("python3", ["-B", path.join(directory, name)]));
});
