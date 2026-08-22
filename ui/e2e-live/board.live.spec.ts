// One live smoke against the cluster: file requests/add-power-and-sqrt.md from the board, watch the PDM's
// tool-level status lines arrive over SSE (through nginx), approve the spec from the Clearance rail, and
// check the trace link points at this Langfuse and the cost ticker reads from it. Leaves the task on hold
// after the Architect so the board has something to look at; `make cancel ID=<id>` cleans it up.
import { expect, test } from "@playwright/test"
import { readFileSync } from "node:fs"

const REQUEST = readFileSync(new URL("../../requests/add-power-and-sqrt.md", import.meta.url), "utf8")

const escapeRegExp = (v: string) => v.replace(/[.*+?^${}()|[\]\\/]/g, "\\$&")

function parseFrontMatter(md: string): { title: string; body: string; constraints: string[] } {
  const m = md.match(/^---\n([\s\S]*?)\n---\n([\s\S]*)$/)
  const head = m?.[1] ?? ""
  const title = head.match(/^title:\s*["']?(.+?)["']?\s*$/m)?.[1] ?? "Add power and sqrt"
  const constraints = [...head.matchAll(/^\s*-\s+(.+)$/gm)].map((x) => x[1]).slice(0, 5)
  return { title, body: (m?.[2] ?? md).trim(), constraints }
}

test("live: a feature request from the board reaches the PDM, pauses for clearance, and is traced in Langfuse", async ({ page }) => {
  const { title, body, constraints } = parseFrontMatter(REQUEST)
  const stamp = new Date().toISOString().slice(11, 19)
  await page.goto("/")
  await expect(page.getByTestId("conn-badge")).toHaveAttribute("data-state", "live")

  const config = (await (await page.request.get("/api/config")).json()) as { langfuse_public_url: string; langfuse_project: string }
  expect(config.langfuse_public_url).toMatch(/^https?:\/\//)

  // the cost ticker reads Langfuse's own cost data (not a custom ledger)
  await expect(page.getByTestId("cost-ticker")).toHaveAttribute("data-source", "langfuse")
  await expect(page.getByTestId("cost-ticker")).toHaveText(/^<?\$\d+\.\d\d today$/)

  await page.getByTestId("new-strip").click()
  await page.getByTestId("feature-title").fill(`${title} (smoke ${stamp})`)
  await page.getByTestId("feature-description").fill(body)
  await page.getByTestId("feature-constraints").fill(constraints.join("\n"))
  await page.getByTestId("feature-submit").click()

  const strip = page.locator('[data-testid^="strip-"][data-state]').filter({ hasText: `smoke ${stamp}` })
  await expect(strip).toHaveAttribute("aria-pressed", "true")
  await expect(page.getByTestId("bay-pdm")).toHaveAttribute("data-state", "running")
  await expect(page.getByTestId("status-line")).toContainText("pdm ·")
  await page.screenshot({ path: "test-results-live/01-pdm-working.png" })

  // the real PDM writes docs/spec.json through the ToolServer → a tool-level status line shows up live
  await expect(page.getByTestId("status-line")).toContainText(/pdm · (write_file|list_files|read_file)/)
  await expect(page.getByTestId("bay-pdm")).toHaveAttribute("data-state", "awaiting")
  await expect(page.getByTestId("clearance-rail")).toHaveAttribute("data-mode", "approval")
  await expect(page.getByTestId("clearance-title")).toHaveText(/waiting after spec/i)
  await page.screenshot({ path: "test-results-live/02-spec-on-hold.png" })

  // trace link: this Langfuse, this project, a real trace id
  const href = await page.getByTestId("trace-link-pdm").getAttribute("href")
  expect(href).toMatch(new RegExp("^" + escapeRegExp(config.langfuse_public_url) + "/project/" + config.langfuse_project + "/traces/[0-9a-f]{32}$"))
  const langfuse = await page.request.get(href!, { maxRedirects: 5 })
  expect(langfuse.status()).toBe(200) // the Langfuse UI answers (sign-in page or the trace)

  await page.getByTestId("approve").click()
  await expect(page.getByTestId("bay-pdm")).toHaveAttribute("data-state", "passed")
  await expect(page.getByTestId("bay-architect")).toHaveAttribute("data-state", "running")
  await page.screenshot({ path: "test-results-live/03-architect-working.png" })
  await expect(page.getByTestId("bay-architect")).toHaveAttribute("data-state", "awaiting")
  await page.screenshot({ path: "test-results-live/04-design-on-hold.png" })
  console.log(`live smoke: strip ${await strip.getAttribute("data-testid")} is on hold after design — approve or reject it from the board`)
})
