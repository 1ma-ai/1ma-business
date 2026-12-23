import { defineConfig } from "vitest/config";

export default defineConfig({
  resolve: { dedupe: ["react", "react-dom"] },
  test: { maxWorkers: 2, globalSetup: ["../../core/scripts/lib/test-temp-dir.mjs"] },
});
