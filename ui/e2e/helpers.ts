import { expect, type APIRequestContext, type Page } from "@playwright/test"

export const API = "http://127.0.0.1:8080"

declare global {
  interface Window {
    __statuses: string[]
  }
}

/** Open a page and attach a second EventSource that records every status line (the header shows only the latest). */
export async function open(page: Page, path = "/") {
  await page.goto(path)
  await expect(page.getByTestId("conn-badge")).toHaveAttribute("data-state", "live")
  await page.evaluate(() => {
    window.__statuses = []
    const es = new EventSource("/api/events")
    es.addEventListener("status", (e) => window.__statuses.push((JSON.parse((e as MessageEvent<string>).data) as { text: string }).text))
  })
}

export const sawStatus = (page: Page, needle: string) => page.waitForFunction((n) => window.__statuses.some((s) => s.includes(n)), needle)

/** File a feature from the form screen; returns to the fleet. */
export async function fileFeature(page: Page, title: string, opts: { constraints?: string[] } = {}) {
  await page.goto("/file")
  await page.getByTestId("feature-title").fill(title)
  await page.getByTestId("feature-description").fill("The calculator lacks exponentiation and square roots. Add power(base, exponent) and sqrt(x).")
  for (const c of opts.constraints ?? []) {
    await page.getByTestId("chips-constraints-add").click()
    await page.getByTestId("chips-constraints-input").fill(c)
    await page.getByTestId("chips-constraints-input").press("Enter")
  }
  await page.getByTestId("feature-submit").click()
  await expect(page).toHaveURL(/\/$/)
}

/** Seed through the API: a feature that escalates at once (max_loops=0, commits auto-allowed), a code task paused on its commit. */
export async function seedEscalated(request: APIRequestContext, title: string): Promise<string> {
  const r = await request.post(`${API}/features?auto_approve=true&max_loops=0`, { data: { title, description: "save_history/load_history must round-trip entries.", source: "ui" } })
  const id = (await r.json()).id as string
  for (let i = 0; i < 60; i++) {
    const t = (await (await request.get(`${API}/tasks/${id}`)).json()) as { state: string; pending: { kind?: string } | null }
    if (t.state === "escalated") return id
    if (t.state === "awaiting_approval" && t.pending?.kind === "tool") await request.post(`${API}/tasks/${id}/decision`, { data: { decision: "approve" } })
    await new Promise((res) => setTimeout(res, 300))
  }
  throw new Error(`strip ${id} did not escalate`)
}

export async function taskState(request: APIRequestContext, id: string): Promise<{ state: string; pending: { kind?: string; step?: string } | null; cursor: { step_index: number }; decisions: unknown[] }> {
  return (await request.get(`${API}/tasks/${id}`)).json()
}

export async function rowOf(page: Page, title: string) {
  const row = page.locator('[data-testid^="row-"]').filter({ hasText: title })
  await expect(row).toBeVisible()
  const id = (await row.getAttribute("data-testid"))!.replace("row-", "")
  return { row, id }
}
