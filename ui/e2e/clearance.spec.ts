// 1c Approval gate: the artifact, the gate's checks, history, note-required changes, approve → the next hand-off; tool asks.
import { expect, test } from "@playwright/test"
import { API, fileFeature, open, rowOf, sawStatus, taskState } from "./helpers"

test.describe.configure({ mode: "serial" })

test("approval gate: tabs, checks, request changes with a note, approve through to the plan's scope drift", async ({ page, request }) => {
  await open(page, "/")
  await fileFeature(page, "Reject negative inputs on divide")
  const { row, id } = await rowOf(page, "Reject negative inputs on divide")
  await expect(row.getByTestId("pill-spec")).toHaveAttribute("data-state", "awaiting")
  await page.getByTestId(`changes-${id}`).click()
  await expect(page).toHaveURL(new RegExp(`/clearance/${id}$`))
  await expect(page.getByTestId("hold-pill")).toContainText("on hold · after spec")
  await expect(page.getByTestId("tab-spec")).toHaveAttribute("aria-selected", "true")
  await expect(page.getByTestId("artifact-body")).toContainText("Add power and sqrt")
  await expect(page.getByTestId("gate-checks")).toContainText("3 of 3 checks")
  await expect(page.getByTestId("gate-checks")).toContainText("✓ written to docs/spec.json")
  await expect(page.getByTestId("history")).toContainText("spec · awaiting you")
  await expect(page.getByTestId("trace-link")).toHaveAttribute("href", /\/project\/asdlc\/traces\//)

  // request changes needs a note; the stage re-runs and the page stays on the strip's new pause
  await expect(page.getByTestId("request-changes")).toBeDisabled()
  await page.getByTestId("changes-note").fill("name the exception type in AC-2")
  await page.getByTestId("request-changes").click()
  await expect(page).toHaveURL(/\/$/) // running → back to the fleet
  const pill = (step: string) => page.locator(`[data-testid="row-${id}"]`).getByTestId(`pill-${step}`)
  await expect(pill("spec")).toHaveAttribute("data-state", "awaiting")
  await page.goto(`/clearance/${id}`)
  await expect(page.getByTestId("history")).toContainText("changes requested by you")
  await page.getByTestId("approve").click() // → design
  await expect(page).toHaveURL(/\/$/)
  await expect(pill("design")).toHaveAttribute("data-state", "awaiting")
  await page.goto(`/clearance/${id}`)
  await expect(page.getByTestId("hold-pill")).toContainText("after design")
  await expect(page.getByTestId("tab-adr")).toHaveAttribute("aria-selected", "true")
  await page.getByTestId("approve").click() // → plan
  await expect(page).toHaveURL(/\/$/)
  await expect(pill("plan")).toHaveAttribute("data-state", "awaiting")
  await page.goto(`/clearance/${id}`)
  await expect(page.getByTestId("tab-plan")).toContainText("plan · 2 tasks")
  await expect(page.getByTestId("gate-checks")).toContainText("every task has files_allowed")
  await expect(page.getByTestId("plan-task-T1")).toHaveAttribute("data-drift", "false") // calc.py + tests/test_power.py are in the ADR
  await expect(page.getByTestId("approve")).toContainText("start the Coder on T1")
  const s = await taskState(request, id)
  expect(s.pending?.step).toBe("plan")
})

test("a tool ask on the clearance page: Reject with a reason, then Allow from the fleet rail", async ({ page, request }) => {
  const r = await request.post(`${API}/tasks`, { data: { goal: "Round to two decimals in the CLI output", pipeline: "code" } })
  const id = (await r.json()).id as string
  await open(page, "/")
  await expect(page.getByTestId(`rail-${id}`)).toHaveAttribute("data-mode", "tool")
  await expect(page.getByTestId(`rail-${id}`)).toContainText("asks to commit")
  await page.getByTestId(`changes-${id}`).click()
  await expect(page).toHaveURL(new RegExp(`/clearance/${id}$`))
  await expect(page.getByTestId("clearance-title")).toHaveText(/coder asks to commit/i)
  await expect(page.getByTestId("tab-evidence")).toHaveAttribute("aria-selected", "true")
  await expect(page.getByTestId("artifact-body")).toContainText(`tasks/${id}/calc.py`) // step 11: the task's own clone
  await page.getByTestId("request-changes").click()
  await page.getByTestId("changes-note").fill("not yet — squash first")
  await page.getByTestId("request-changes").click()
  await sawStatus(page, "git_commit rejected by the reviewer")
  await expect(page).toHaveURL(/\/$/)
  const s = await taskState(request, id)
  expect(["running", "completed"]).toContain(s.state)
})
