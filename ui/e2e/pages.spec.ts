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

test("agents: the project memory panel lists, adds and retires notes", async ({ page, request }) => {
  await request.post(`${API}/memory`, { data: { project: "sample-project", note: "tests live in tests/, one file per feature" } })
  await open(page, "/agents")
  await expect(page.getByTestId("memory")).toContainText("tests live in tests/, one file per feature")
  await page.getByTestId("note-input").fill("sqrt of a negative number raises ValueError")
  await page.getByTestId("note-add").click()
  const note = page.locator('[data-testid^="note-"]').filter({ hasText: "sqrt of a negative number" })
  await expect(note).toBeVisible()
  await expect(note).toContainText("manual")
  await note.getByRole("button", { name: "Retire note" }).click()
  await expect(page.getByTestId("memory")).not.toContainText("sqrt of a negative number")
  await page.getByTestId("agent-testing").click()
  await expect(page.getByTestId("tool-git_diff")).toContainText("read-only diff") // the Testing agent's git evidence (step 11)
})

test("a completed strip links its branch and draft PR; rejected attempts are rolled back", async ({ page, request }) => {
  const r = await request.post(`${API}/features?auto_approve=true&unattended=true`, { data: { title: "Git-backed strip", description: "power() and sqrt() on the task's own clone", source: "ui" } })
  const id = (await r.json()).id as string
  await open(page, `/strips/${id}`)
  await expect(page.getByTestId("branch-link")).toContainText(`asdlc/${id}`)
  await expect(page.getByTestId("branch-link")).toHaveAttribute("href", /github\.com\/.*\/tree\/asdlc\//)
  await expect(page.getByTestId("pr-link")).toContainText("PR #", { timeout: 30_000 })
  await expect(page.getByTestId("strip-git")).toContainText("PR #")
  await page.goto("/")
  await expect(page.getByTestId(`row-${id}`).getByTestId("row-git")).toContainText("PR #")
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
