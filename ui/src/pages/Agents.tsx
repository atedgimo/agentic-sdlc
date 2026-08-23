// Agents & tool permissions: the five Agent CRDs, their models, exactly what the Coder's tools reach and which stop for a human —
// and, since step 11, the project memory the prompts carry (notes the orchestrator learned on the target repository).
import { useEffect, useState, type FormEvent } from "react"
import { useStats } from "@/components/fleet/StatBand"
import { Btn, Card, Empty, Stat, Tag } from "@/components/shell/Primitives"
import { TopBar } from "@/components/shell/TopBar"
import { addNote, deleteNote, getAgents, getMemory } from "@/lib/api"
import { agentLabel, shortId } from "@/lib/model"
import { useApp } from "@/lib/store"
import type { AgentsView, ClusterAgent, ProjectNote, StepDef } from "@/lib/types"
import { cn } from "@/lib/utils"

const REACH: Record<string, string> = {
  list_files: "/workspace/tasks/<task-id> (the task's clone) · names only",
  read_file: "/workspace/tasks/<task-id> · any file",
  write_file: "/workspace/tasks/<task-id> · judged against files_allowed after the attempt; a rejected attempt is rolled back",
  run_pytest: "/workspace/tasks/<task-id> · pytest, 120s timeout",
  git_commit: "the task's clone · stage + commit (local — the orchestrator pushes accepted work)",
  git_diff: "the task's clone · read-only diff against the accepted commit",
  git_log: "the task's clone · read-only commit list",
}
const REPO = "https://github.com/atedgimo/agentic-sdlc/tree/main/agents"
const PROJECT = "sample-project"
const KIND_WORD: Record<ProjectNote["kind"], string> = { reviewer: "reviewer", pitfall: "pitfall", convention: "convention", history: "landed", manual: "manual" }

function stepOf(agent: string, pipelines: Record<string, StepDef[]> | undefined): StepDef | undefined {
  for (const steps of Object.values(pipelines ?? {})) {
    const s = steps.find((x) => x.agent === agent)
    if (s) return s
  }
  return undefined
}

function ProjectMemory({ repo }: { repo: string | null | undefined }) {
  const [notes, setNotes] = useState<ProjectNote[] | null>(null)
  const [text, setText] = useState("")
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const load = () => getMemory(PROJECT).then((m) => setNotes(m.notes)).catch((e) => setError(e instanceof Error ? e.message : String(e)))
  useEffect(() => {
    load()
  }, [])
  const add = async (e: FormEvent) => {
    e.preventDefault()
    if (!text.trim()) return
    setBusy(true)
    try {
      await addNote(PROJECT, text.trim())
      setText("")
      await load()
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      setBusy(false)
    }
  }
  const forget = async (id: number) => {
    try {
      await deleteNote(id)
      await load()
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    }
  }
  return (
    <section data-testid="memory" className="flex flex-col gap-[8.4px]">
      <span className="label">Project memory · {repo ?? PROJECT} · {notes ? `${notes.length} active note${notes.length === 1 ? "" : "s"}` : "…"}</span>
      <p className="max-w-[640px] text-[12px] leading-[1.55] text-neutral-300">
        What the orchestrator learned on this repository: a reviewer's request, a gate failure the next attempt fixed, an accepted ADR's decision, what a finished strip added. The newest ten go into every agent prompt as <code className="font-mono">Project notes</code>; evaluation runs neither read nor write them. kagent's Memory CRD only speaks Pinecone, so these live in the orchestrator's own table.
      </p>
      {error && <Empty>Memory unavailable: {error}</Empty>}
      {notes && notes.length === 0 && <Empty>No notes yet — they appear as strips complete, reviewers comment and gates teach.</Empty>}
      {notes?.map((n) => (
        <div key={n.id} data-testid={`note-${n.id}`} className="flex items-start gap-[8.4px] rounded-[8px] border border-neutral-800 bg-surface px-[11.2px] py-[6px]">
          <Tag kind={n.kind === "pitfall" ? "fail" : n.kind === "manual" ? "outline" : "accent"}>{KIND_WORD[n.kind] ?? n.kind}</Tag>
          <span className="min-w-0 flex-1 text-[12.5px] leading-[1.5]">{n.note}</span>
          <span className="shrink-0 font-mono text-[11px] text-neutral-500" title={n.at}>
            {n.source_task ? `${shortId(n.source_task)}${n.source_step ? ` · ${n.source_step}` : ""}` : "you"}
          </span>
          <button type="button" aria-label="Retire note" title="Retire this note (it stops reaching the prompts)" onClick={() => forget(n.id)} className="shrink-0 rounded-[6px] px-[6px] font-mono text-[12px] text-neutral-500 hover:bg-neutral-900 hover:text-neutral-200">
            ×
          </button>
        </div>
      ))}
      <form onSubmit={add} className="flex items-center gap-[8.4px]">
        <input
          data-testid="note-input"
          value={text}
          onChange={(e) => setText(e.target.value)}
          maxLength={300}
          placeholder="A note every agent should know about this repository…"
          className="min-w-0 flex-1 rounded-[8px] border border-neutral-700 bg-surface px-[10px] py-[6px] text-[12.5px] text-neutral-100 outline-none placeholder:text-neutral-600 focus:border-accent-600"
        />
        <Btn type="submit" data-testid="note-add" disabled={busy || !text.trim()}>
          Add note
        </Btn>
      </form>
    </section>
  )
}

export function Agents() {
  const { config, tasks } = useApp()
  const [view, setView] = useState<AgentsView | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [selected, setSelected] = useState<string>("coder")
  const stats = useStats()
  useEffect(() => {
    getAgents().then(setView).catch((e) => setError(e instanceof Error ? e.message : String(e)))
  }, [])
  const declared = (config?.agents ?? view?.agents.map((a) => a.name) ?? []).filter((a) => a !== "hello")
  const cluster = view?.cluster ?? null
  const byName = new Map<string, ClusterAgent>((cluster?.agents ?? []).map((a) => [a.name, a]))
  const agent = byName.get(selected)
  const step = stepOf(selected, config?.pipelines)
  const calls = new Map((view?.tool_calls_today ?? []).map((t) => [t.tool, t.count]))
  const gateRate = stats?.gate_pass_rate == null ? "—" : `${Math.round(stats.gate_pass_rate * 100)}`
  const rollbacks = tasks.reduce((n, t) => n + (t.rollbacks?.length ?? 0), 0)
  const summary = `${declared.length} Agent CRDs · ${cluster?.mcp_servers.length ?? "?"} MCPServer${cluster && cluster.mcp_servers.length !== 1 ? "s" : ""} · ${cluster?.model_configs.length ?? "?"} ModelConfigs`
  return (
    <>
      <TopBar title="Agents" right={<><span className="font-mono text-[11.5px] text-neutral-500">read-only — GitOps owns infra/</span><a href={REPO} target="_blank" rel="noreferrer" className="rounded-[8px] border border-neutral-700 px-[10px] py-[5px] text-[12px] text-neutral-200 hover:bg-neutral-900">Open in repo ↗</a></>}>
        <span data-testid="agents-summary" className="font-mono text-[11.5px] text-neutral-500">{summary}</span>
      </TopBar>
      <div className="flex min-h-0 flex-1">
        <aside className="flex w-[300px] shrink-0 flex-col gap-[5.6px] overflow-y-auto border-r border-neutral-800 p-[11.2px]">
          {declared.map((name) => {
            const c = byName.get(name)
            const s = stepOf(name, config?.pipelines)
            const active = name === selected
            return (
              <button
                type="button"
                key={name}
                data-testid={`agent-${name}`}
                aria-pressed={active}
                onClick={() => setSelected(name)}
                className={cn("flex flex-col gap-[4px] rounded-[8px] border px-[11.2px] py-[8.4px] text-left", active ? "border-accent-600 bg-accent-900" : "border-neutral-800 bg-surface hover:border-neutral-700")}
              >
                <span className="flex items-baseline justify-between">
                  <span className={cn("text-[13px] font-medium", active && "text-accent-200")}>{agentLabel(name)}</span>
                  <span className="font-mono text-[11px] text-neutral-500">{s?.step ?? "—"}</span>
                </span>
                <span className={cn("font-mono text-[11px]", active ? "text-accent-300" : "text-neutral-500")}>
                  {c?.model_config?.model ?? "model —"} · {c ? (c.tools.length ? `${c.tools.length} tools` : "no tools") : "tools —"} · gate {s?.gate ?? "none"}
                </span>
              </button>
            )
          })}
          <Card className="mt-auto p-[11.2px] text-[12px] leading-[1.5] text-neutral-300">Agents never call each other. The orchestrator holds the task graph and invokes one at a time over A2A.</Card>
        </aside>
        <main className="flex min-w-0 flex-1 flex-col gap-[16.8px] overflow-y-auto p-[16.8px]">
          {error && <Empty>Could not read the agents: {error}</Empty>}
          {!cluster && view && <Empty data-testid="cluster-unavailable">Cluster view unavailable — the orchestrator is not running inside the cluster (or lacks the agents-reader Role). Showing the declared graph only.</Empty>}
          <div className="flex items-center gap-[11.2px]">
            <h2 className="text-[18px] font-medium">{agentLabel(selected)}</h2>
            <span className="font-mono text-[11.5px] text-neutral-500">agents/{selected} · Agent/{selected}</span>
            {agent && (
              <span data-testid="ready-pill" className={cn("ml-auto rounded-[99px] border px-[8px] py-[3px] font-mono text-[11px]", agent.ready ? "border-neutral-700 text-neutral-200" : "border-fail-border text-fail")}>
                {agent.ready ? "Ready" : "Not ready"} {agent.replicas.ready}/{agent.replicas.wanted}
              </span>
            )}
          </div>
          <div className="grid grid-cols-3 gap-[16.8px]">
            <div className="flex flex-col gap-[4px]">
              <span className="label label-600">ModelConfig</span>
              <span className="font-mono text-[12px]">{agent?.model_config ? `${agent.model_config.name} · ${agent.model_config.model}` : "—"}</span>
              <span className="font-mono text-[11px] text-neutral-500">{agent?.model_config?.provider ?? "provider —"}</span>
            </div>
            <div className="flex flex-col gap-[4px]">
              <span className="label label-600">Harness</span>
              <span className="font-mono text-[12px]">{(agent?.harness ?? view?.harness ?? "kagent runtime (ADK)").split(" — ")[0]}</span>
              <span className="font-mono text-[11px] text-neutral-500">{(agent?.harness ?? view?.harness ?? "").split(" — ")[1] ?? "wrapped as an A2A endpoint"}</span>
            </div>
            <div className="flex flex-col gap-[4px]">
              <span className="label label-600">Loop limit</span>
              <span className="font-mono text-[12px]">{step ? `${step.max_loops + 1} attempts, then escalate` : "—"}</span>
              <span className="font-mono text-[11px] text-neutral-500">gate {step?.gate ?? "none"}{step?.approval ? " · your approval after" : ""}</span>
            </div>
          </div>
          <section className="flex flex-col gap-[8.4px]">
            <span className="label">Tools · MCPServer {agent?.tools[0]?.server ?? "toolserver"}</span>
            {agent && agent.tools.length ? (
              <table data-testid="tools-table" className="w-full text-[12.5px]">
                <thead>
                  <tr className="text-left text-[10.5px] uppercase tracking-[0.1em] text-neutral-500">
                    <th className="py-[6px] pr-[11.2px] font-normal">Tool</th>
                    <th className="py-[6px] pr-[11.2px] font-normal">What it can reach</th>
                    <th className="py-[6px] pr-[11.2px] font-normal">Approval</th>
                    <th className="py-[6px] font-normal">Calls today</th>
                  </tr>
                </thead>
                <tbody>
                  {agent.tools.map((t) => (
                    <tr key={t.name} data-testid={`tool-${t.name}`} className="border-t border-neutral-900">
                      <td className="py-[8px] pr-[11.2px] font-mono">{t.name}</td>
                      <td className="py-[8px] pr-[11.2px] text-neutral-500">{REACH[t.name] ?? "—"}{step?.tool_policy?.[t.name] ? ` · policy ${step.tool_policy[t.name]}` : ""}</td>
                      <td className="py-[8px] pr-[11.2px]">{t.require_approval ? <Tag kind="accent">requireApproval</Tag> : <span className="font-mono text-[11px] text-neutral-500">none</span>}</td>
                      <td className="py-[8px] font-mono">{calls.get(t.name) ?? "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : (
              <p className="font-mono text-[11.5px] text-neutral-500">{agent ? "This agent has no tools — LLM + prompt only." : "Tool list needs the cluster view."}</p>
            )}
            <p className="max-w-[640px] text-[12px] leading-[1.55] text-neutral-300">
              Approval here is kagent's permission model, not a prompt instruction — a tool listed under <code className="font-mono">requireApproval</code> pauses the run (A2A <code className="font-mono">input-required</code>) until a decision in Clearance resumes it. Out-of-scope writes are judged by the deterministic gate after the attempt; a rejected attempt is rolled back — the task's clone is reset to the last accepted commit, so nothing it wrote reaches the branch{config?.git?.repo ? ` on ${config.git.repo}` : ""}.
            </p>
          </section>
          <div className="flex gap-[16.8px]">
            <Stat label="Rolled-back attempts" value={rollbacks} detail={rollbacks ? "gate-rejected attempts whose writes were discarded" : "no attempt has been rejected on the board yet"} testId="stat-rollbacks" />
            <Stat label="Approvals waiting" value={stats?.tool_asks ?? "—"} detail={stats?.tool_asks ? "gated tool calls waiting in Clearance" : "no gated tool call waiting"} />
            <Stat label="Gate pass rate" value={gateRate} unit={stats?.gate_pass_rate == null ? undefined : "%"} detail={`last ${stats?.gated_attempts ?? 0} gated attempts`} />
          </div>
          <ProjectMemory repo={config?.git?.repo} />
          <p className="mt-auto font-mono text-[11.5px] text-neutral-500">Changes land through infra/ — this page reflects the cluster, it does not edit it.</p>
        </main>
      </div>
    </>
  )
}
