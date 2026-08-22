// 1e Agents, 1f Cost, 1g Audit, and the Strips page (the step-7 board inside the shell).
import { expect, test } from "@playwright/test"
import { API, open } from "./helpers"

test("agents: the declared graph, the cluster view, and the Coder's gated tool", async ({ page }) => {
  await open(page, "/agents")
  await expect(page.getByTestId("agents-summary")).toContainText("5 Agent CRDs")
  await expect(page.getByTestId("agent-coder")).toHaveAttribute("aria-pressed", "true")
  await expect(page.getByTestId("tools-table")).toContainText("git_commit")
  await expect(page.getByTestId("tool-git_commit")).toContainText("requireApproval")
  await expect(page.getByTestId("tool-write_file")).not.toContainText("requireApproval")
  await expect(page.getByTestId("ready-pill")).toContainText("Ready 1/1")
  await page.getByTestId("agent-testing").click()
  await expect(page.getByTestId("tools-table")).not.toContainText("git_commit")
  await expect(page.getByTestId("tools-table")).toContainText("run_pytest")
})

test("cost: KPIs, range switch, by-agent bars, top strips", async ({ page, request }) => {
  await request.post(`${API}/features?auto_approve=true`, { data: { title: "Cost probe", description: "a completed strip for the cost page", source: "ui" } })
  await open(page, "/cost")
  await expect(page.getByTestId("kpi-spend")).toContainText("$")
  await expect(page.getByTestId("by-agent")).toContainText("Coder")
  await expect(page.getByTestId("by-model")).toContainText("gemini")
  await page.getByTestId("range-today").click()
  await expect(page.getByTestId("range-today")).toHaveAttribute("aria-pressed", "true")
  await expect(page.getByTestId("kpi-spend")).toContainText("$")
  await expect(page.getByTestId("daily")).toBeVisible()
})

test("audit: rows, filters, search, export link", async ({ page }) => {
  await open(page, "/audit")
  await expect(page.locator('[data-testid="audit-row"]').first()).toBeVisible()
  const gates = page.locator('[data-testid="audit-row"][data-kind="gate"]')
  await expect(gates.first()).toBeVisible()
  await page.getByTestId("filter-gates").click() // off
  await expect(page.locator('[data-testid="audit-row"][data-kind="gate"]')).toHaveCount(0)
  await page.getByTestId("filter-gates").click() // on
  await page.getByTestId("audit-search").fill("filed")
  await expect(page.locator('[data-testid="audit-row"]').first()).toHaveAttribute("data-kind", "filed")
  await expect(page.getByTestId("export")).toHaveAttribute("href", /\/api\/audit\/export\?/)
})

test("strips: the single-strip board with the holding pattern and the old rail", async ({ page }) => {
  await open(page, "/strips")
  await expect(page.getByTestId("board")).toBeVisible()
  await expect(page.getByTestId("holding-pattern")).toBeVisible()
  await expect(page.getByTestId("strip-list")).toBeVisible()
})
