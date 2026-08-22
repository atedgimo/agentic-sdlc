import { defineConfig } from "@playwright/test"

// The live smoke: the deployed board (BOARD_URL, e.g. http://<vm-ip>:30086) against the real cluster.
// Costs real model calls (PDM + Architect ≈ $0.02). Run with `make board-smoke`.
export default defineConfig({
  testDir: "./e2e-live",
  timeout: 10 * 60_000,
  expect: { timeout: 5 * 60_000 },
  workers: 1,
  retries: 0,
  reporter: [["list"]],
  outputDir: "test-results-live",
  use: {
    baseURL: process.env.BOARD_URL || "http://127.0.0.1:30086",
    viewport: { width: 1440, height: 900 },
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  projects: [{ name: "chromium", use: { browserName: "chromium" } }],
})
