// Derives what the board shows from a Task: one state per bay, the holding-pattern counter, trace links.
import type { Attempt, StatusLine, StepDef, Task } from "./types"

export type StageState = "na" | "idle" | "running" | "passed" | "failed" | "awaiting" | "escalated" | "cancelled"

export interface StageDef {
  key: "pdm" | "architect" | "techlead" | "coder" | "testing"
  label: string
  step: string
}

export const STAGES: StageDef[] = [
  { key: "pdm", label: "PDM", step: "spec" },
  { key: "architect", label: "Architect", step: "design" },
  { key: "techlead", label: "Tech lead", step: "plan" },
  { key: "coder", label: "Coder", step: "implement" },
  { key: "testing", label: "Testing", step: "verify" },
]

export interface Stage extends StageDef {
  state: StageState
  attempts: Attempt[]
  last: Attempt | null
  itemLabel: string | null
  traceUrl: string | null
}

// Fallback when /config has not answered yet (matches orchestrator/config/pipeline.yaml).
const DEFAULT_PIPELINES: Record<string, StepDef[]> = {
  feature: [
    { step: "spec", agent: "pdm", gate: "spec_schema", max_loops: 2, approval: true, per_work_item: false, artifact_kind: "spec" },
    { step: "design", agent: "architect", gate: "adr_schema", max_loops: 2, approval: true, per_work_item: false, artifact_kind: "adr" },
    { step: "plan", agent: "techlead", gate: "plan_schema", max_loops: 2, approval: true, per_work_item: false, artifact_kind: "plan" },
    { step: "implement", agent: "coder", gate: "coder_scope", max_loops: 3, approval: true, per_work_item: true, artifact_kind: null },
    { step: "verify", agent: "testing", gate: "testing_verdict", max_loops: 3, approval: true, per_work_item: true, artifact_kind: null },
  ],
  code: [
    { step: "implement", agent: "coder", gate: "coder_evidence", max_loops: 3, approval: false, per_work_item: false, artifact_kind: null },
    { step: "verify", agent: "testing", gate: "testing_verdict", max_loops: 3, approval: false, per_work_item: false, artifact_kind: null },
  ],
}

export function stepsFor(task: Task, pipelines?: Record<string, StepDef[]>): StepDef[] {
  return (pipelines ?? DEFAULT_PIPELINES)[task.cursor.pipeline] ?? DEFAULT_PIPELINES[task.cursor.pipeline] ?? []
}

export function currentStep(task: Task, pipelines?: Record<string, StepDef[]>): string | null {
  const steps = stepsFor(task, pipelines)
  return steps[task.cursor.step_index]?.step ?? task.attempts.at(-1)?.step ?? null
}

export function traceUrlOf(a: Attempt | null, task: Task | null, publicUrl?: string, project = "asdlc"): string | null {
  if (a?.trace_url) return a.trace_url
  const id = a?.trace_id ?? task?.trace_id
  if (!id || !publicUrl) return null
  return `${publicUrl.replace(/\/$/, "")}/project/${project}/traces/${id}`
}

function gateState(a: Attempt): StageState {
  if (a.error) return "failed"
  if (a.gate) return a.gate.passed ? "passed" : "failed"
  return a.state === "running" ? "running" : "passed"
}

export function deriveStages(task: Task | null, pipelines?: Record<string, StepDef[]>, publicUrl?: string, project?: string): Stage[] {
  return STAGES.map((s) => {
    if (!task) return { ...s, state: "idle", attempts: [], last: null, itemLabel: null, traceUrl: null }
    const steps = stepsFor(task, pipelines)
    const inPipeline = steps.some((d) => d.step === s.step) || task.spec.agent === s.key
    const attempts = task.attempts.filter((a) => a.step === s.step || (a.agent === s.key && !STAGES.some((x) => x.step === a.step)))
    const last = attempts.at(-1) ?? null
    const lastOfTask = task.attempts.at(-1) ?? null
    const cur = currentStep(task, pipelines)
    let state: StageState = inPipeline ? "idle" : "na"
    switch (task.state) {
      case "queued":
      case "running":
        if (cur === s.step || (task.spec.agent === s.key && lastOfTask?.state === "running")) state = "running"
        else if (last) state = gateState(last)
        break
      case "awaiting_approval":
        if (task.pending?.step === s.step) state = "awaiting"
        else if (last) state = gateState(last)
        break
      case "escalated":
        if (last && lastOfTask && attempts.includes(lastOfTask)) state = "escalated"
        else if (last) state = gateState(last)
        break
      case "failed":
        if (last && lastOfTask && attempts.includes(lastOfTask)) state = "failed"
        else if (last) state = gateState(last)
        break
      case "completed":
        if (last) state = "passed"
        break
      case "cancelled":
        if (last) state = last.gate?.passed ? "passed" : "cancelled"
        break
    }
    const def = steps.find((d) => d.step === s.step)
    const total = task.artifacts.plan?.tasks?.length ?? 0
    const itemLabel =
      def?.per_work_item && total > 0 && last?.work_item != null && (state === "running" || state === "awaiting" || state === "failed" || state === "escalated")
        ? `item ${last.work_item + 1}/${total}`
        : null
    return { ...s, state, attempts, last, itemLabel, traceUrl: traceUrlOf(last, task, publicUrl, project) }
  })
}

export interface LoopInfo {
  inLoop: boolean // the task is on implement/verify
  orbiting: boolean // something is circling right now
  n: number
  max: number
}

export function loopInfo(task: Task | null, pipelines?: Record<string, StepDef[]>): LoopInfo {
  if (!task) return { inLoop: false, orbiting: false, n: 0, max: 0 }
  const steps = stepsFor(task, pipelines)
  const cur = currentStep(task, pipelines)
  const inLoop = cur === "implement" || cur === "verify" || task.spec.agent === "coder" || task.spec.agent === "testing"
  const limit = task.spec.max_loops ?? steps.find((d) => d.step === "verify")?.max_loops ?? task.max_loops
  const orbiting = inLoop && (task.state === "running" || task.state === "queued")
  return { inLoop, orbiting, n: task.loops + 1, max: limit + 1 }
}

export const STATE_WORD: Record<Task["state"], string> = {
  queued: "queued",
  running: "working",
  awaiting_approval: "hold",
  completed: "done",
  failed: "failed",
  escalated: "escalated",
  cancelled: "stopped",
}

/** Human verb for a gated tool call ("commit", "write calc.py", …). */
export function toolVerb(tool: { name: string; args: Record<string, unknown> } | null | undefined): string {
  if (!tool) return "act"
  const path = typeof tool.args.path === "string" ? tool.args.path : ""
  switch (tool.name) {
    case "git_commit":
      return "commit"
    case "write_file":
      return `write ${path || "a file"}`
    case "run_pytest":
      return "run the tests"
    default:
      return `run ${tool.name}`
  }
}

export function isToolPause(t: Task): boolean {
  return t.state === "awaiting_approval" && t.pending?.kind === "tool"
}

export function taskTitle(t: Task): string {
  return t.spec.request?.title ?? t.spec.goal ?? t.id
}

export function isActive(t: Task): boolean {
  return t.state === "running" || t.state === "queued" || t.state === "awaiting_approval" || t.state === "escalated"
}

export function seconds(a: Attempt): number | null {
  if (!a.finished_at) return null
  return Math.max(0, Math.round((new Date(a.finished_at).getTime() - new Date(a.started_at).getTime()) / 1000))
}

export function failedAttempts(t: Task): Attempt[] {
  return t.attempts.filter((a) => a.error || (a.gate && !a.gate.passed))
}

export function shortId(id: string): string {
  return id.slice(0, 6)
}

/** What the header says about a strip before its first live status line arrives. */
export function fallbackStatus(task: Task, pipelines?: Record<string, StepDef[]>): string {
  const step = currentStep(task, pipelines)
  const last = task.attempts.at(-1)
  switch (task.state) {
    case "awaiting_approval":
      if (isToolPause(task)) return `on hold — ${last?.agent ?? "the agent"} asks to ${toolVerb(task.pending?.tool)}`
      return `on hold — waiting for your decision after ${task.pending?.step ?? step ?? "the last step"}`
    case "running":
    case "queued":
      return `${last?.agent ?? step ?? "agent"} · working on ${step ?? "the next step"}`
    case "escalated":
      return `escalated after ${last?.step ?? step ?? "the last step"} — your turn`
    case "completed":
      return "completed"
    case "failed":
      return `failed: ${(last?.error ?? "").slice(0, 80) || "see the attempts"}`
    case "cancelled":
      return "rejected — task cancelled"
  }
}

// ---- fleet rows: one pill per pipeline step ---------------------------------------------------
export type PillState = "passed" | "running" | "loop" | "awaiting" | "failed" | "queued" | "na"
export interface Pill {
  key: string
  label: string
  state: PillState
}

export function pills(task: Task, pipelines?: Record<string, StepDef[]>): Pill[] {
  const steps = stepsFor(task, pipelines)
  const cur = currentStep(task, pipelines)
  const loop = loopInfo(task, pipelines)
  const out: Pill[] = []
  const escalatedAt = task.state === "escalated" ? (task.escalation?.step ?? task.attempts.at(-1)?.step) : null
  for (const d of steps) {
    const attempts = task.attempts.filter((a) => a.step === d.step)
    const last = attempts.at(-1)
    let state: PillState = "queued"
    let label = d.step
    if (task.state === "completed") {
      state = attempts.length ? "passed" : "na"
      label = attempts.length ? `${d.step} ✓` : d.step
    } else if (escalatedAt === d.step) {
      state = "failed"
      label = `${d.step} ✗ ${loop.n}/${loop.max}`
    } else if (task.state === "awaiting_approval" && task.pending?.step === d.step) {
      state = "awaiting"
      label = task.pending?.kind === "tool" ? `${toolVerb(task.pending.tool)} · hold` : `${d.step} · hold`
    } else if ((task.state === "running" || task.state === "queued") && cur === d.step) {
      state = "running"
    } else if (last && last.gate?.passed) {
      state = "passed"
      label = `${d.step} ✓`
    } else if (last && last.gate && !last.gate.passed && task.state === "failed") {
      state = "failed"
      label = `${d.step} ✗`
    } else if (last && last.gate && !last.gate.passed) {
      state = "queued" // looped back — the loop pill tells the story
    }
    out.push({ key: d.step, label, state })
    if (d.step === "implement" && loop.inLoop && task.loops > 0 && task.state !== "completed" && task.state !== "escalated") {
      out.push({ key: "loop", label: `⟲ ${loop.n}/${loop.max}`, state: "loop" })
    }
  }
  return out
}

export function liveDetail(task: Task, status?: StatusLine | null): string {
  const item = task.cursor.work_item
  const total = task.artifacts.plan?.tasks?.length ?? 0
  switch (task.state) {
    case "running":
    case "queued":
      if (item != null && total) return `item ${item + 1}/${total}`
      return status ? status.text.slice(0, 60) : task.state
    case "awaiting_approval":
      return `on hold ${ago(task.pending?.since ?? task.updated_at)}`
    case "escalated":
      return `${failedAttempts(task).length} failed attempts`
    case "completed":
      return duration(task)
    case "failed":
      return "failed"
    case "cancelled":
      return "stopped"
  }
}

export function ago(iso: string | null | undefined, now = Date.now()): string {
  if (!iso) return ""
  const s = Math.max(0, Math.round((now - new Date(iso).getTime()) / 1000))
  if (s < 60) return `${s}s`
  if (s < 3600) return `${Math.round(s / 60)}m`
  if (s < 86400) return `${Math.round(s / 3600)}h`
  return `${Math.round(s / 86400)}d`
}

export function duration(task: Task): string {
  const s = Math.max(0, Math.round((new Date(task.updated_at).getTime() - new Date(task.created_at).getTime()) / 1000))
  return fmtSeconds(s)
}

export function fmtSeconds(s: number | null | undefined): string {
  if (s == null) return "—"
  const m = Math.floor(s / 60)
  const r = Math.round(s % 60)
  return m ? `${m}m ${String(r).padStart(2, "0")}s` : `${r}s`
}

export function money(usd: number | null | undefined, digits = 3): string {
  if (usd == null || Number.isNaN(usd)) return "—"
  return `$${usd.toFixed(digits)}`
}

export function fmtTokens(n: number | null | undefined): string {
  if (n == null) return "—"
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(2)}M`
  if (n >= 1000) return `${(n / 1000).toFixed(1)}k`
  return String(n)
}

export function clock(iso: string): string {
  const d = new Date(iso)
  return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}:${String(d.getSeconds()).padStart(2, "0")}`
}

export function clockShort(iso: string): string {
  return clock(iso).slice(0, 5)
}

/** Attempts of the loop group (implement ⟲ verify) for the task's current work item, oldest first. */
export function loopAttempts(task: Task): Attempt[] {
  const item = task.cursor.work_item
  return task.attempts.filter((a) => (a.step === "implement" || a.step === "verify") && (item == null || a.work_item === item))
}

/** Split a strip's cost across its attempts by token share (the same rule the backend uses). */
export function attemptCost(task: Task, a: Attempt, stripUsd: number | undefined): number | null {
  if (stripUsd == null) return null
  const totals = task.attempts.map((x) => x.summary?.usage?.total ?? 0)
  const grand = totals.reduce((s, v) => s + v, 0)
  if (!grand) return stripUsd / Math.max(1, task.attempts.length)
  return (stripUsd * (a.summary?.usage?.total ?? 0)) / grand
}

export const AGENT_LABEL: Record<string, string> = { pdm: "PDM", architect: "Architect", techlead: "Tech lead", coder: "Coder", testing: "Testing" }
export const agentLabel = (a: string) => AGENT_LABEL[a] ?? a
