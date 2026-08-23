// Mirrors orchestrator/asdlc_orchestrator/models.py (JSON shape).
export type TaskState = "queued" | "running" | "awaiting_approval" | "completed" | "failed" | "escalated" | "cancelled"
export type DecisionKind = "approve" | "changes" | "cancel" | "retry"

export interface ToolRequest {
  confirmation_id: string | null
  call_id: string | null
  name: string
  args: Record<string, unknown>
  hint: string | null
}

export interface ToolDecision {
  at: string
  tool: string
  args_digest: string
  decision: "approve" | "reject"
  auto: boolean
  reason: string | null
}

/** What a strip waits for: a step hand-off (kind=step) or a gated tool call mid-attempt (kind=tool). */
export interface Pending {
  kind?: "step" | "tool"
  step: string
  attempt_n: number
  artifact_kind: string | null
  since: string
  tool?: ToolRequest | null
  a2a_task_id?: string | null
  context_id?: string | null
  writes_so_far?: string[]
  resolution?: "approve" | "reject" | null
  resolution_reason?: string | null
}

export interface GateCheck {
  name: string
  passed: boolean
  detail?: string | null
}

export interface GateResult {
  name: string
  passed: boolean
  reasons: string[]
  feedback?: string | null
  checks?: GateCheck[]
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
  summary: {
    llm_turns?: number
    tool_calls?: number
    tools?: string[]
    usage?: { input: number; output: number; total: number }
    writes?: string[]
    commits?: string[]
    diffstat?: Record<string, [number, number]>
    seconds?: number
  }
  evidence?: { pytest?: { passed: boolean; summary: string; output_tail: string } }
  report: string | null
  verdict: { verdict?: string; summary?: string; failures?: string[]; feedback_for_coder?: string } | null
  artifact: Record<string, unknown> | null
  gate: GateResult | null
  error: string | null
  trace_id: string | null
  trace_url: string | null
  approvals?: ToolDecision[]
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

/** Step 11: a gate-rejected attempt whose writes/commits were discarded (the clone was reset to `to`). */
export interface Rollback {
  attempt_n: number
  step: string
  to: string | null
  from?: string | null
  writes?: string[]
  commits?: string[]
  at?: string
}

export interface Task {
  id: string
  spec: { goal: string | null; project: string; request: FeatureRequest | null; pipeline: string; agent: string | null; max_loops: number | null; auto_approve: boolean; git?: "remote" | "local"; memory?: boolean }
  state: TaskState
  created_at: string
  updated_at: string
  cursor: { pipeline: string; step_index: number; work_item: number | null }
  loops: number
  max_loops: number
  feedback: string | null
  attempts: Attempt[]
  artifacts: { spec: Spec | null; adr: Adr | null; plan: Plan | null }
  escalation: { reason?: string; step?: string; attempts?: number; feedback?: string } | null
  pending: Pending | null
  decisions: { at: string; step: string; attempt_n: number | null; decision: DecisionKind; comment: string | null; kind?: "step" | "tool"; tool?: string | null; from_step?: string | null }[]
  trace_id: string | null
  // step 11: the task's own clone of the target repository
  workspace?: string | null
  repo?: string | null
  branch?: string | null
  workspace_head?: string | null
  branch_url?: string | null
  pr_url?: string | null
  pr_number?: number | null
  rollbacks?: Rollback[]
  workspace_removed?: boolean
}

/** Step 11: one project-memory note (orchestrator/asdlc_orchestrator/memory.py). */
export interface ProjectNote {
  id: number
  project: string
  kind: "reviewer" | "pitfall" | "convention" | "history" | "manual"
  note: string
  source_task: string | null
  source_step: string | null
  at: string
  active: boolean
}

export interface Spec {
  title?: string
  problem?: string
  user_stories?: { as_a: string; i_want: string; so_that: string }[]
  acceptance_criteria?: { id: string; given: string; when: string; then: string }[]
  constraints?: string[]
  out_of_scope?: string[]
  open_questions?: string[]
}

export interface Adr {
  title?: string
  status?: string
  context?: string
  options?: { name: string; pros?: string[]; cons?: string[] }[]
  decision?: string
  consequences?: string[]
  risks?: string[]
  interfaces?: { name: string; signature: string; description?: string }[]
  files_touched?: string[]
}

export interface Plan {
  tasks?: PlanTask[]
  standards?: Record<string, unknown>
}

export interface Stats {
  in_flight: number
  awaiting_you: number
  tool_asks: number
  escalated: number
  done_today: number
  gate_pass_rate: number | null
  gated_attempts: number
  typical_duration_s: number | null
  strips: number
  since: string
}

export interface CostSummary {
  range: "today" | "7d" | "30d"
  since: string
  until: string
  source: "langfuse" | "demo" | "unavailable"
  total?: number
  attributed?: number
  per_completed_strip?: number | null
  retries_share?: number
  tokens?: { in: number; out: number }
  by_agent?: { agent: string; first_pass: number; retries: number; total: number }[]
  daily?: { day: string; usd: number }[]
  by_model?: { model: string; usd: number; tokens: number }[]
  top_strips?: { task_id: string; goal: string; state: string; attempts: number; tokens: number; usd: number }[]
}

export interface CostStrips {
  range: string
  source: string
  strips: Record<string, { usd: number; tokens: number }>
}

export interface AuditEvent {
  id: number | null
  at: string
  kind: string
  task_id: string | null
  actor: string
  text: string
  data: Record<string, unknown>
  trace_url: string | null
}

export interface ClusterAgent {
  name: string
  namespace: string
  description?: string | null
  ready: boolean | null
  accepted?: boolean | null
  replicas: { ready: number; wanted: number }
  model_config: { name: string; model: string | null; provider: string | null } | null
  tools: { name: string; server: string | null; require_approval: boolean }[]
  harness: string
}

export interface AgentsView {
  agents: { name: string; a2a_url: string; card?: Record<string, unknown>; error?: string }[]
  pipelines: Record<string, StepDef[]>
  cluster: {
    namespace: string
    agents: ClusterAgent[]
    model_configs: { name: string; model: string | null; provider: string | null }[]
    mcp_servers: { name: string; ready: boolean | null; transport?: string | null; image?: string | null }[]
  } | null
  tool_calls_today: { tool: string; count: number }[]
  harness: string
}

export interface StepDef {
  step: string
  agent: string
  gate: string | null
  on_fail?: string | null
  max_loops: number
  approval: boolean
  per_work_item: boolean
  artifact_kind: string | null
  tool_policy?: Record<string, string>
}

export interface Config {
  langfuse_public_url: string
  langfuse_project: string
  version: string
  agents: string[]
  git?: { enabled: boolean; repo: string | null; base: string }
  pipelines: Record<string, StepDef[]>
}

export interface StatusLine {
  id: number
  task_id: string
  text: string
  at: string
}
