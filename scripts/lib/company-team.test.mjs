import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { test } from "node:test";

for (const name of ["names", "store", "copies", "clean", "team"])
  test(`the company folder's service: ${name}`, () => {
    const file = `cloud/team/test/test_${name}.py`;
    const result = spawnSync("python3", ["-I", "-B", file], { encoding: "utf8" });
    assert.equal(result.status, 0, result.stdout + result.stderr);
  });
