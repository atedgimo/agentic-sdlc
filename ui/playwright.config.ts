import { defineConfig } from "@playwright/test"

// End-to-end tests run against the orchestrator's deterministic demo backend (real engine, canned agents)
// and the production build served by `vite preview` (which proxies /api → :8080 like nginx does in the cluster).
export default defineConfig({
  testDir: "./e2e",
  timeout: 90_000,
  globalTimeout: 8 * 60_000,
  expect: { timeout: 20_000 },
  fullyParallel: false,
  workers: 1,
  retries: 0,
  reporter: [["list"]],
  use: {
    baseURL: "http://127.0.0.1:4173",
    viewport: { width: 1440, height: 900 },
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  webServer: [
    {
      command: "uv run python -m asdlc_orchestrator.demo",
      cwd: "../orchestrator",
      env: { DEMO_DELAY: "0.25", DEMO_TESTING_FAIL_FIRST: "1", SSE_DROP_EVERY: "12", SSE_KEEPALIVE_SECONDS: "5", PORT: "8080", HOST: "127.0.0.1" },
      url: "http://127.0.0.1:8080/healthz",
      reuseExistingServer: false,
      timeout: 60_000,
    },
    {
      command: "npm run build && npm run preview -- --host 127.0.0.1 --port 4173 --strictPort",
      url: "http://127.0.0.1:4173",
      reuseExistingServer: false,
      timeout: 180_000,
    },
  ],
  projects: [{ name: "chromium", use: { browserName: "chromium" } }],
})
