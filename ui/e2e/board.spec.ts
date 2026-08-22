// Browser verification of the strip board against the demo backend (real orchestrator engine, canned agents).
// What is checked: live updates arrive over SSE only (no reload), tool-level status lines, the Clearance rail
// (Approve / Request changes / Reject task), the holding pattern's attempt counter, the cost ticker, trace links,
// and that the stream survives the server closing it (SSE_DROP_EVERY) without losing events.
import { expect, test, type Page } from "@playwright/test"

const API = "http://127.0.0.1:8080"

declare global {
  interface Window {
    __statuses: string[]
    __navs: number
  }
}

async function openBoard(page: Page) {
  await page.goto("/")
  await expect(page.getByTestId("conn-badge")).toHaveAttribute("data-state", "live")
  // Collect every status line at the data level with a second EventSource (the header shows only the latest,
  // and a burst of replayed events renders as one frame). This stream is dropped and replayed like the app's.
  await page.evaluate(() => {
    window.__statuses = []
    const es = new EventSource("/api/events")
    es.addEventListener("status", (e) => window.__statuses.push((JSON.parse((e as MessageEvent<string>).data) as { text: string }).text))
  })
}

async function fileFeature(page: Page, title: string) {
  await page.getByTestId("new-strip").click()
  await page.getByTestId("feature-title").fill(title)
  await page.getByTestId("feature-description").fill("The calculator lacks exponentiation and square roots. Add power(base, exponent) and sqrt(x).")
  await page.getByTestId("feature-constraints").fill("no new dependencies")
  await page.getByTestId("feature-submit").click()
}

const sawStatus = (page: Page, needle: string) => page.waitForFunction((n) => window.__statuses.some((s) => s.includes(n)), needle)

test.describe.configure({ mode: "serial" })

test("a feature moves across the board over SSE and the Clearance rail drives it", async ({ page }) => {
  let navigations = 0
  page.on("framenavigated", (f) => f === page.mainFrame() && navigations++)
  await openBoard(page)

  // header: cost ticker comes from /cost (Langfuse in the cluster, a fixed value in the demo)
  await expect(page.getByTestId("cost-ticker")).toHaveAttribute("data-source", "demo")
  await expect(page.getByTestId("cost-ticker")).toHaveText("$0.04 today")

  await fileFeature(page, "Add power and sqrt")
  const strip = page.locator('[data-testid^="strip-"][data-state]').first()
  await expect(strip).toBeVisible()
  await expect(strip).toHaveAttribute("aria-pressed", "true")

  // PDM: working (amber) → hold (clearance blue), with tool-level status lines in between
  await expect(page.getByTestId("bay-pdm")).toHaveAttribute("data-state", "running")
  await sawStatus(page, "pdm · drafting the spec")
  await sawStatus(page, "pdm · write_file")
  await expect(page.getByTestId("bay-pdm")).toHaveAttribute("data-state", "awaiting")
  await expect(page.getByTestId("status-line")).toContainText("waiting for your decision after spec")
  await expect(page.getByTestId("gate-pdm")).toHaveText("spec_schema ✔")
  await expect(page.getByTestId("clearance-rail")).toHaveAttribute("data-mode", "approval")
  await expect(page.getByTestId("clearance-title")).toHaveText(/waiting after spec/i)
  await expect(page.getByTestId("clearance-what")).toContainText("passed the spec_schema gate")
  await expect(page.getByTestId("clearance-why")).toContainText("hands the spec to the Architect")
  await expect(page.getByTestId("trace-link-pdm")).toHaveAttribute("href", /\/project\/asdlc\/traces\/[0-9a-f]+$/)
  await expect(page.getByTestId("clearance-trace")).toHaveAttribute("href", /\/project\/asdlc\/traces\//)

  // Request changes needs a note; the stage re-runs with that feedback
  await page.getByTestId("request-changes").click()
  await expect(page.getByTestId("changes-note")).toBeVisible()
  await expect(page.getByTestId("request-changes")).toBeDisabled()
  await page.getByTestId("changes-note").fill("say explicitly that sqrt of a negative raises ValueError")
  await page.getByTestId("request-changes").click()
  await expect(page.getByTestId("bay-pdm")).toHaveAttribute("data-state", "running")
  await sawStatus(page, "changes requested after spec")
  await sawStatus(page, "with feedback from the last attempt")
  await expect(page.getByTestId("bay-pdm")).toHaveAttribute("data-state", "awaiting")
  await expect(page.getByTestId("bay-pdm")).toContainText("2 att.")

  // Approve spec → Architect → approve → Tech lead → approve → Coder (item 1/2)
  await page.getByTestId("approve").click()
  await expect(page.getByTestId("bay-pdm")).toHaveAttribute("data-state", "passed")
  await expect(page.getByTestId("bay-architect")).toHaveAttribute("data-state", "running")
  await expect(page.getByTestId("bay-architect")).toHaveAttribute("data-state", "awaiting")
  await expect(page.getByTestId("clearance-title")).toHaveText(/waiting after design/i)
  await page.getByTestId("approve").click()
  await expect(page.getByTestId("bay-techlead")).toHaveAttribute("data-state", "awaiting")
  await expect(page.getByTestId("clearance-rail")).toContainText("plan with 2 work items: T1 Implement power · T2 Implement sqrt")
  await page.getByTestId("approve").click()

  // the holding pattern: marker orbits while the Coder works, counter reads attempt 1/4
  await expect(page.getByTestId("bay-coder")).toHaveAttribute("data-state", "running")
  await expect(page.getByTestId("holding-pattern")).toHaveAttribute("data-orbiting", "true")
  await expect(page.getByTestId("holding-pattern")).toContainText("attempt 1/4")

  // step 8: kagent pauses the Coder before git_commit → the rail's tool mode; Allow resumes the same run
  await expect(page.getByTestId("clearance-rail")).toHaveAttribute("data-mode", "tool")
  await expect(page.getByTestId("clearance-title")).toHaveText(/coder asks to commit/i)
  await expect(page.getByTestId("clearance-call")).toContainText("fix")
  await expect(page.getByTestId("clearance-sofar")).toContainText("wrote: sample-project/calc.py")
  await expect(strip).toContainText("hold · commit")
  await expect(page.getByTestId("bay-coder")).toHaveAttribute("data-state", "awaiting")
  await page.getByTestId("approve").click()
  await sawStatus(page, "git_commit allowed by the reviewer")
  await sawStatus(page, "coder · git_commit fix → abc1234")
  await expect(page.getByTestId("clearance-rail")).toHaveAttribute("data-mode", "approval")
  await expect(page.getByTestId("clearance-title")).toHaveText(/waiting after implement/i)
  await expect(page.getByTestId("approvals-5")).toContainText("git_commit ✔")
  await expect(page.getByTestId("bay-coder")).toContainText("item 1/2")
  await page.getByTestId("approve").click()

  // Testing fails once → back to the Coder with feedback → attempt 2/4 → it asks to commit again → reject with a reason
  await expect(page.getByTestId("bay-testing")).toHaveAttribute("data-state", "running")
  await expect(page.getByTestId("bay-testing")).toHaveAttribute("data-state", "failed")
  await expect(page.getByTestId("bay-coder")).toHaveAttribute("data-state", "running")
  await expect(page.getByTestId("holding-pattern")).toContainText("attempt 2/4")
  await sawStatus(page, "sending back to implement (attempt 2/4)")
  await expect(page.getByTestId("clearance-rail")).toHaveAttribute("data-mode", "tool")
  await page.getByTestId("request-changes").click()
  await expect(page.getByTestId("changes-note")).toBeVisible()
  await expect(page.getByTestId("request-changes")).toBeDisabled()
  await page.getByTestId("changes-note").fill("do not commit yet — make the failing test pass first")
  await page.getByTestId("request-changes").click()
  await sawStatus(page, "git_commit rejected by the reviewer: do not commit yet")
  await expect(page.getByTestId("clearance-rail")).toHaveAttribute("data-mode", "approval") // the Coder adapted: no commit, implement hold
  await expect(page.getByTestId("clearance-failed")).toContainText("verify · testing · item 1")
  await expect(page.getByTestId("approvals-7")).toContainText("git_commit ✖")
  await expect(page.getByTestId("clearance-rail")).toContainText("wrote: sample-project/calc.py")

  // Reject task ends it; the rail goes quiet; the strip reads "stopped"
  await page.getByTestId("reject").click()
  await expect(strip).toHaveAttribute("data-state", "cancelled")
  await expect(page.getByTestId("clearance-rail")).toHaveAttribute("data-mode", "idle")
  await sawStatus(page, "rejected — task cancelled")

  // everything above arrived over SSE: the page navigated exactly once (the initial goto)
  expect(navigations).toBe(1)
  const tasks = (await (await page.request.get(`${API}/tasks`)).json()) as { id: string; state: string; attempts: unknown[] }[]
  expect(tasks.find((t) => t.state === "cancelled")).toBeTruthy()
  await expect(page.getByTestId("strip-detail")).toContainText(`${tasks[0].attempts.length} attempts`)
})

test("the stream survives the server dropping it (reconnect + Last-Event-ID replay)", async ({ page }) => {
  await openBoard(page)
  const badge = page.getByTestId("conn-badge")
  await expect(badge).toHaveAttribute("data-reconnects", "0")

  // two stages emit far more than SSE_DROP_EVERY events → the server closes the stream at least once
  await fileFeature(page, "Reconnect probe")
  const probe = page.locator('[data-testid^="strip-"][data-state]').filter({ hasText: "Reconnect probe" })
  await expect(probe).toHaveAttribute("data-state", "awaiting_approval")
  await page.getByTestId("approve").click()
  await expect(page.getByTestId("bay-architect")).toHaveAttribute("data-state", "awaiting")
  await expect(badge).toHaveAttribute("data-reconnects", /^[1-9]\d*$/)
  await expect(badge).toHaveAttribute("data-state", "live")

  // nothing was lost across the gaps: the board reaches the same state the server holds
  await expect(probe).toHaveAttribute("data-state", "awaiting_approval")
  const tasks = (await (await page.request.get(`${API}/tasks`)).json()) as { spec: { request: { title: string } }; state: string; attempts: unknown[]; pending: { step: string } }[]
  const server = tasks.find((t) => t.spec.request.title === "Reconnect probe")!
  expect(server.state).toBe("awaiting_approval")
  expect(server.pending.step).toBe("design")
  await expect(page.getByTestId("strip-detail")).toContainText(`${server.attempts.length} attempts`)
  await expect(page.getByTestId("clearance-title")).toHaveText(/waiting after design/i)

  // deciding still works after the reconnects; a tool pause survives a full page reload (it is persisted)
  await page.getByTestId("approve").click()
  await expect(page.getByTestId("bay-techlead")).toHaveAttribute("data-state", "running")
  await expect(page.getByTestId("bay-techlead")).toHaveAttribute("data-state", "awaiting")
  await page.getByTestId("approve").click()
  await expect(page.getByTestId("clearance-rail")).toHaveAttribute("data-mode", "tool")
  await page.reload()
  await expect(page.getByTestId("conn-badge")).toHaveAttribute("data-state", "live")
  await expect(page.getByTestId("clearance-rail")).toHaveAttribute("data-mode", "tool")
  await expect(page.getByTestId("clearance-title")).toHaveText(/coder asks to commit/i)
  await expect(page.getByTestId("status-line")).toContainText("asks to commit")
  await page.getByTestId("approve").click()
  await expect(page.getByTestId("clearance-title")).toHaveText(/waiting after implement/i)
})
