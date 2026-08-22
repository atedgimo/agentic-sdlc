import type { Config, DecisionKind, Task } from "./types"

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

export const decide = (taskId: string, decision: DecisionKind, comment?: string) =>
  request<Task>(`/tasks/${taskId}/decision`, { method: "POST", body: JSON.stringify({ decision, comment: comment || null }) })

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

export function localMidnightIso(now = new Date()): string {
  const d = new Date(now)
  d.setHours(0, 0, 0, 0)
  return d.toISOString()
}
