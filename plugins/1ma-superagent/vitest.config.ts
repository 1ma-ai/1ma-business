import { defineConfig } from "vitest/config";

export default defineConfig({
  test: { globalSetup: ["../../core/scripts/lib/test-temp-dir.mjs"] },
});
