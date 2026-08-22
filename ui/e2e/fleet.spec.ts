// 1a Fleet + 1b File a request: a filed feature appears as a row over SSE, moves through the bays, and the rail decides.
import { expect, test } from "@playwright/test"
import { fileFeature, open, rowOf, sawStatus } from "./helpers"

test.describe.configure({ mode: "serial" })

test("a feature filed from the form moves across the fleet; the rail approves and rejects", async ({ page }) => {
  let loads = 0
  page.on("load", () => loads++) // full document loads only — route changes and SSE updates must not reload
  await open(page, "/")
  await expect(page.getByTestId("stat-band")).toBeVisible()
  await expect(page.getByTestId("cost-ticker")).toHaveAttribute("data-source", "demo")

  // the inlet: what-will-run is built from /config, constraints are chips
  await page.goto("/file")
  await expect(page.getByTestId("what-will-run")).toContainText("PDM → spec")
  await expect(page.getByTestId("what-will-run")).toContainText("Coder ⟲ Testing")
  await expect(page.getByTestId("what-will-run")).toContainText("up to 4 attempts")
  await page.getByTestId("pipeline-code").click()
  await expect(page.getByTestId("what-will-run")).not.toContainText("PDM → spec")
  await page.getByTestId("pipeline-feature").click()
  await fileFeature(page, "Add power and sqrt", { constraints: ["no new dependencies"] })
  await page.evaluate(() => {
    window.__statuses = []
    const es = new EventSource("/api/events")
    es.addEventListener("status", (e) => window.__statuses.push((JSON.parse((e as MessageEvent<string>).data) as { text: string }).text))
  })

  const { row, id } = await rowOf(page, "Add power and sqrt")
  await expect(row).toHaveAttribute("data-state", /running|awaiting_approval/)
  await expect(row.getByTestId("pill-spec")).toHaveAttribute("data-state", /running|awaiting/)
  await sawStatus(page, "pdm · write_file")
  await expect(row.getByTestId("pill-spec")).toHaveAttribute("data-state", "awaiting")
  await expect(row.getByTestId("pill-spec")).toHaveText("spec · hold")
  await expect.poll(async () => Number((await page.getByTestId("stat-awaiting").textContent())!.replace(/\D/g, ""))).toBeGreaterThanOrEqual(1)

  // the rail: the PDM's card, Approve → Architect runs → design hold
  const card = page.getByTestId(`rail-${id}`)
  await expect(card).toHaveAttribute("data-mode", "approval")
  await expect(card).toContainText("PDM drafted the spec")
  await expect(card).toContainText("spec_schema passed")
  await page.getByTestId(`approve-${id}`).click()
  await expect(row.getByTestId("pill-spec")).toHaveText("spec ✓")
  await expect(row.getByTestId("pill-design")).toHaveAttribute("data-state", "awaiting")
  await expect(card).toContainText("Architect decided")
  await expect(page.getByTestId("status-stream")).toContainText("architect")

  // Reject from the rail ends the strip
  await page.getByTestId(`reject-${id}`).click()
  await expect(row).toHaveAttribute("data-state", "cancelled")
  await expect(row).toContainText("stopped")
  await expect(page.getByTestId(`rail-${id}`)).toHaveCount(0)
  expect(loads).toBe(3) // "/", "/file" (the what-will-run check) and "/file" again — the submit routed client-side; everything else arrived over SSE
})

test("the stream survives the server dropping it; a reload keeps the state", async ({ page, request }) => {
  await open(page, "/")
  const badge = page.getByTestId("conn-badge")
  await fileFeature(page, "Reconnect probe")
  const { row, id } = await rowOf(page, "Reconnect probe")
  await expect(row.getByTestId("pill-spec")).toHaveAttribute("data-state", "awaiting")
  await page.getByTestId(`approve-${id}`).click()
  await expect(row.getByTestId("pill-design")).toHaveAttribute("data-state", "awaiting")
  await expect(badge).toHaveAttribute("data-reconnects", /^[1-9]\d*$/)
  await expect(badge).toHaveAttribute("data-state", "live")
  await page.reload()
  await expect(page.getByTestId("conn-badge")).toHaveAttribute("data-state", "live")
  await expect(page.locator(`[data-testid="row-${id}"]`).getByTestId("pill-design")).toHaveAttribute("data-state", "awaiting")
  const server = (await (await request.get(`http://127.0.0.1:8080/tasks/${id}`)).json()) as { pending: { step: string } }
  expect(server.pending.step).toBe("design")
})
