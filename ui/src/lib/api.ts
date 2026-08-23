import type { AgentsView, AuditEvent, Config, CostStrips, CostSummary, DecisionKind, ProjectNote, Stats, Task } from "./types"

// Everything goes through /api — Vite proxies it in development, nginx in the cluster.
const BASE = "/api"

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(`${BASE}${path}`, { headers: { "content-type": "application/json", ...(init?.headers ?? {}) }, ...init })
  if (!r.ok) {
    let detail = r.statusText
    try {
      const body = (await r.json()) as { detail?: unknown }
      if (body.detail) detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail)
    } catch {
      /* not JSON */
    }
    throw new Error(`${r.status}: ${detail}`)
  }
  return (await r.json()) as T
}

export const getConfig = () => request<Config>("/config")
export const getTasks = () => request<Task[]>("/tasks")
export const getCost = (sinceIso: string) =>
  request<{ usd: number | null; since: string; source: "langfuse" | "demo" | "unavailable" }>(`/cost?since=${encodeURIComponent(sinceIso)}`)

export const decide = (taskId: string, decision: DecisionKind, comment?: string, fromStep?: string) =>
  request<Task>(`/tasks/${taskId}/decision`, {
    method: "POST",
    body: JSON.stringify({ decision, comment: comment || null, from_step: fromStep || null }),
  })

export const getStats = () => request<Stats>("/stats")
export const getCostStrips = (range = "30d") => request<CostStrips>(`/cost/strips?range=${range}`)
export const getCostSummary = (range: "today" | "7d" | "30d", sinceIso?: string) =>
  request<CostSummary>(`/cost/summary?range=${range}${sinceIso ? `&since=${encodeURIComponent(sinceIso)}` : ""}`)
export const getAgents = () => request<AgentsView>("/agents")

export interface AuditQuery {
  kinds?: string[]
  q?: string
  before?: number | null
  since?: string
  limit?: number
}

export function auditParams(p: AuditQuery): string {
  const u = new URLSearchParams()
  if (p.kinds?.length) u.set("kinds", p.kinds.join(","))
  if (p.q) u.set("q", p.q)
  if (p.before) u.set("before", String(p.before))
  if (p.since) u.set("since", p.since)
  if (p.limit) u.set("limit", String(p.limit))
  const s = u.toString()
  return s ? `?${s}` : ""
}

export const getAudit = (p: AuditQuery) => request<{ events: AuditEvent[]; next_before: number | null }>(`/audit${auditParams(p)}`)
export const auditExportUrl = (p: AuditQuery) => `${BASE}/audit/export${auditParams({ kinds: p.kinds, q: p.q, since: p.since })}`

export const submitTask = (goal: string, project: string) =>
  request<{ id: string; state: string; pipeline: string }>("/tasks", { method: "POST", body: JSON.stringify({ goal, project, pipeline: "code" }) })

export interface NewFeature {
  title: string
  description: string
  constraints?: string[]
  out_of_scope?: string[]
  acceptance_hints?: string[]
  project?: string
}

export const submitFeature = (f: NewFeature) =>
  request<{ id: string; state: string; pipeline: string }>("/features", { method: "POST", body: JSON.stringify({ ...f, source: "ui" }) })

// step 11: project memory
export const getMemory = (project: string) => request<{ project: string | null; notes: ProjectNote[]; kinds: string[] }>(`/memory?project=${encodeURIComponent(project)}`)
export const addNote = (project: string, note: string, kind = "manual") =>
  request<ProjectNote>("/memory", { method: "POST", body: JSON.stringify({ project, note, kind }) })
export const deleteNote = (id: number) => request<{ id: number; active: boolean }>(`/memory/${id}`, { method: "DELETE" })

export function localMidnightIso(now = new Date()): string {
  const d = new Date(now)
  d.setHours(0, 0, 0, 0)
  return d.toISOString()
}
