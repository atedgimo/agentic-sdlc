// Mirrors orchestrator/asdlc_orchestrator/models.py (JSON shape).
export type TaskState = "queued" | "running" | "awaiting_approval" | "completed" | "failed" | "escalated" | "cancelled"
export type DecisionKind = "approve" | "changes" | "cancel" | "retry"

export interface GateResult {
  name: string
  passed: boolean
  reasons: string[]
  feedback?: string | null
}

export interface Attempt {
  n: number
  step: string
  agent: string
  work_item: number | null
  started_at: string
  finished_at: string | null
  state: TaskState
  input_context: string | null
  retries: number
  summary: { llm_turns?: number; tool_calls?: number; tools?: string[]; usage?: { input: number; output: number; total: number }; writes?: string[]; commits?: string[] }
  report: string | null
  verdict: { verdict?: string; summary?: string; failures?: string[]; feedback_for_coder?: string } | null
  artifact: Record<string, unknown> | null
  gate: GateResult | null
  error: string | null
  trace_id: string | null
  trace_url: string | null
}

export interface FeatureRequest {
  title: string
  description: string
  constraints: string[]
  out_of_scope: string[]
  acceptance_hints: string[]
  project: string
  source: "ui" | "file" | "api"
  source_ref: string | null
}

export interface PlanTask {
  id: string
  title: string
  description?: string
  files_allowed?: string[]
  acceptance_criteria?: string[]
}

export interface Task {
  id: string
  spec: { goal: string | null; project: string; request: FeatureRequest | null; pipeline: string; agent: string | null; max_loops: number | null; auto_approve: boolean }
  state: TaskState
  created_at: string
  updated_at: string
  cursor: { pipeline: string; step_index: number; work_item: number | null }
  loops: number
  max_loops: number
  feedback: string | null
  attempts: Attempt[]
  artifacts: { spec: Record<string, unknown> | null; adr: Record<string, unknown> | null; plan: { tasks?: PlanTask[] } | null }
  pending: { step: string; attempt_n: number; artifact_kind: string | null; since: string } | null
  decisions: { at: string; step: string; attempt_n: number | null; decision: DecisionKind; comment: string | null }[]
  escalation: Record<string, unknown> | null
  trace_id: string | null
}

export interface StepDef {
  step: string
  agent: string
  gate: string | null
  max_loops: number
  approval: boolean
  per_work_item: boolean
  artifact_kind: string | null
}

export interface Config {
  langfuse_public_url: string
  langfuse_project: string
  version: string
  agents: string[]
  pipelines: Record<string, StepDef[]>
}

export interface StatusLine {
  id: number
  task_id: string
  text: string
  at: string
}
