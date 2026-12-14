import { defineConfig } from "@playwright/test";

// End-to-end tests against a running ReelFarm (make ui → localhost:3001).
//   pnpm exec playwright test            # smoke: submit a small job, see it finish
//   ../scripts/record-demo.sh            # the recorded demo (e2e/demo.spec.ts)
export default defineConfig({
  testDir: "e2e",
  outputDir: "e2e/.out",
  workers: 1,
  reporter: "list",
  timeout: 5 * 60_000,
  use: {
    baseURL: process.env.UI_URL ?? "http://localhost:3001",
    viewport: { width: 1280, height: 800 },
    colorScheme: "dark",
  },
});
