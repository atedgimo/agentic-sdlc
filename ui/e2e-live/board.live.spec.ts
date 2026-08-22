// One live smoke against the cluster, on the v2 screens: file requests/add-power-and-sqrt.md from the form, watch the
// PDM's status lines arrive over SSE (through nginx), open the approval gate, approve the spec, check the trace link
// and that the cost pages read Langfuse. Leaves the strip on hold after the Architect; `make cancel ID=<id>` cleans up.
import { expect, test } from "@playwright/test"
import { readFileSync } from "node:fs"

const REQUEST = readFileSync(new URL("../../requests/add-power-and-sqrt.md", import.meta.url), "utf8")
const escapeRegExp = (v: string) => v.replace(/[.*+?^${}()|[\]\\/]/g, "\\$&")

function parseFrontMatter(md: string): { title: string; body: string; constraints: string[] } {
  const m = md.match(/^---\n([\s\S]*?)\n---\n([\s\S]*)$/)
  const head = m?.[1] ?? ""
  const title = head.match(/^title:\s*["']?(.+?)["']?\s*$/m)?.[1] ?? "Add power and sqrt"
  const constraints = [...head.matchAll(/^\s*-\s+(.+)$/gm)].map((x) => x[1]).slice(0, 2)
  return { title, body: (m?.[2] ?? md).trim(), constraints }
}

test("live: fleet → file a request → the PDM runs → approval gate → Architect; Langfuse cost + trace", async ({ page }) => {
  const { title, body, constraints } = parseFrontMatter(REQUEST)
  const stamp = new Date().toISOString().slice(11, 19)
  await page.goto("/")
  await expect(page.getByTestId("conn-badge")).toHaveAttribute("data-state", "live")
  await expect(page.getByTestId("stat-band")).toBeVisible()
  await expect(page.getByTestId("cost-ticker")).toHaveAttribute("data-source", "langfuse")
  const config = (await (await page.request.get("/api/config")).json()) as { langfuse_public_url: string; langfuse_project: string }

  await page.goto("/file")
  await expect(page.getByTestId("what-will-run")).toContainText("PDM → spec")
  await page.getByTestId("feature-title").fill(`${title} (smoke ${stamp})`)
  await page.getByTestId("feature-description").fill(body)
  for (const c of constraints) {
    await page.getByTestId("chips-constraints-add").click()
    await page.getByTestId("chips-constraints-input").fill(c)
    await page.getByTestId("chips-constraints-input").press("Enter")
  }
  await page.getByTestId("feature-submit").click()
  await expect(page).toHaveURL(/\/$/)

  const row = page.locator('[data-testid^="row-"]').filter({ hasText: `smoke ${stamp}` })
  await expect(row).toBeVisible()
  const id = (await row.getAttribute("data-testid"))!.replace("row-", "")
  await expect(row.getByTestId("pill-spec")).toHaveAttribute("data-state", "running")
  await expect(page.getByTestId("status-line")).toContainText(/pdm · (write_file|list_files|read_file)/)
  await page.screenshot({ path: "test-results-live/v2-01-pdm-working.png" })
  await expect(row.getByTestId("pill-spec")).toHaveAttribute("data-state", "awaiting")
  await expect(page.getByTestId(`rail-${id}`)).toHaveAttribute("data-mode", "approval")
  await page.screenshot({ path: "test-results-live/v2-02-fleet-on-hold.png" })

  await page.goto(`/clearance/${id}`)
  await expect(page.getByTestId("hold-pill")).toContainText("after spec")
  await expect(page.getByTestId("gate-checks")).toContainText("of 3 checks")
  const href = await page.getByTestId("trace-link").getAttribute("href")
  expect(href).toMatch(new RegExp("^" + escapeRegExp(config.langfuse_public_url) + "/project/" + config.langfuse_project + "/traces/[0-9a-f]{32}$"))
  await page.screenshot({ path: "test-results-live/v2-03-approval-gate.png" })
  await page.getByTestId("approve").click()
  await expect(page).toHaveURL(/\/$/)
  await expect(row.getByTestId("pill-design")).toHaveAttribute("data-state", /running|awaiting/)
  await expect(row.getByTestId("pill-design")).toHaveAttribute("data-state", "awaiting")
  await page.screenshot({ path: "test-results-live/v2-04-design-on-hold.png" })

  await page.goto("/cost")
  await expect(page.getByTestId("kpi-spend")).toContainText("$")
  await expect(page.getByTestId("by-agent")).toContainText("PDM")
  await page.screenshot({ path: "test-results-live/v2-05-cost.png" })
  await page.goto("/agents")
  await expect(page.getByTestId("tool-git_commit")).toContainText("requireApproval")
  await page.screenshot({ path: "test-results-live/v2-06-agents.png" })
  await page.goto("/audit")
  await expect(page.locator('[data-testid="audit-row"]').first()).toContainText(id.slice(0, 6))
  await page.screenshot({ path: "test-results-live/v2-07-audit.png" })
  console.log(`live smoke: strip ${id} is on hold after design — approve or reject it from the board`)
})
