// Derives what the board shows from a Task: one state per bay, the holding-pattern counter, trace links.
import type { Attempt, StepDef, Task } from "./types"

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
