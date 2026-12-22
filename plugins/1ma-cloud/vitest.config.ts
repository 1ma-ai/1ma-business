import { defineConfig } from "vitest/config";

export default defineConfig({
  test: { maxWorkers: 2, globalSetup: ["../../core/scripts/lib/test-temp-dir.mjs"] },
});
