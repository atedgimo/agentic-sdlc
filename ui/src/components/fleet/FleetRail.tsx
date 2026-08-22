// The fleet's Clearance rail: one card per strip waiting for you (step pause, tool ask, escalation) + the status stream.
import { useState } from "react"
import { useNavigate } from "react-router"
import { Btn, LinkBtn } from "@/components/shell/Primitives"
import { decide } from "@/lib/api"
import { ago, agentLabel, clock, failedAttempts, isToolPause, loopInfo, shortId, toolVerb } from "@/lib/model"
import type { StatusLine, StepDef, Task } from "@/lib/types"

function summaryOf(t: Task): { context: string; summary: string; why: string; tone: "accent" | "fail" } {
  const attempt = t.pending ? t.attempts.find((a) => a.n === t.pending!.attempt_n) : t.attempts.at(-1)
  const agent = agentLabel(attempt?.agent ?? "")
  if (t.state === "escalated") {
    const loop = loopInfo(t)
    const failed = failedAttempts(t)
    const first = failed[0]?.gate?.reasons?.[0] ?? t.escalation?.reason ?? ""
    return {
      context: `${shortId(t.id)} · escalated after ${t.escalation?.step ?? attempt?.step} · ${ago(t.updated_at)}`,
      summary: `Coder ⟲ Testing hit ${loop.n} of ${loop.max} attempts`,
      why: first.slice(0, 160) || "The loop used its budget; a human decides where it goes back to.",
      tone: "fail",
    }
  }
  if (isToolPause(t) && t.pending?.tool) {
    const msg = typeof t.pending.tool.args.message === "string" ? t.pending.tool.args.message : ""
    return {
      context: `${shortId(t.id)} · asks to ${toolVerb(t.pending.tool)} · ${ago(t.pending.since)}`,
      summary: `${agent} asks to ${toolVerb(t.pending.tool)}${msg ? `: “${msg.slice(0, 60)}”` : ""}`,
      why: `${t.pending.tool.name} requires your approval before it runs; the policy for this step is human.`,
      tone: "accent",
    }
  }
  const step = t.pending?.step ?? ""
  const gate = attempt?.gate
  const kind = t.pending?.artifact_kind
  const art = kind ? t.artifacts[kind as "spec" | "adr" | "plan"] : null
  let summary = `${agent} finished ${step}`
  if (kind === "spec" && art) summary = `PDM drafted the spec: ${(art as { title?: string }).title ?? ""}`
  if (kind === "adr" && art) summary = `Architect decided: ${((art as { decision?: string }).decision ?? "").slice(0, 80)}`
  if (kind === "plan" && art) summary = `Tech lead split the ADR into ${(art as { tasks?: unknown[] }).tasks?.length ?? 0} tasks`
  if (step === "implement") summary = `Coder finished item ${(t.cursor.work_item ?? 0) + 1}/${t.artifacts.plan?.tasks?.length ?? 1}${attempt?.summary?.writes?.length ? ` (${attempt.summary.writes.map((w) => w.split("/").pop()).join(", ")})` : ""}`
  if (step === "verify") summary = `Testing passed item ${(t.cursor.work_item ?? 0) + 1}/${t.artifacts.plan?.tasks?.length ?? 1}`
  const why = gate ? `Gate ${gate.name} passed${gate.checks?.length ? ` (${gate.checks.filter((c) => c.passed).length} of ${gate.checks.length} checks)` : ""}. The next hand-off waits for you.` : "The next hand-off waits for you."
  return { context: `${shortId(t.id)} · after ${step} · ${ago(t.pending?.since)}`, summary, why, tone: "accent" }
}

export function FleetRail({ tasks, log }: { tasks: Task[]; log: StatusLine[]; pipelines?: Record<string, StepDef[]> }) {
  const navigate = useNavigate()
  const [busy, setBusy] = useState<string | null>(null)
  const waiting = tasks.filter((t) => t.state === "awaiting_approval" || t.state === "escalated")
  const act = async (t: Task, decision: "approve" | "cancel") => {
    setBusy(t.id)
    try {
      await decide(t.id, decision)
    } finally {
      setBusy(null)
    }
  }
  return (
    <aside data-testid="fleet-rail" className="flex w-[274px] shrink-0 flex-col gap-[11.2px] overflow-y-auto border-l border-neutral-800 p-[16.8px]">
      <h2 className="text-[10.5px] uppercase tracking-[0.14em] text-accent-300">Clearance · {waiting.length} waiting</h2>
      {waiting.length === 0 && <p className="font-mono text-[11px] text-neutral-600">Nothing waits for you.</p>}
      {waiting.map((t) => {
        const s = summaryOf(t)
        const tool = isToolPause(t)
        return (
          <article key={t.id} data-testid={`rail-${t.id}`} data-mode={t.state === "escalated" ? "escalated" : tool ? "tool" : "approval"} className={`flex flex-col gap-[6px] rounded-[8px] border bg-surface p-[11.2px] ${s.tone === "fail" ? "border-fail-border" : "border-accent-700"}`}>
            <span className={`font-mono text-[11px] ${s.tone === "fail" ? "text-fail" : "text-accent-300"}`}>{s.context}</span>
            <span className="text-[13px] font-medium leading-snug">{s.summary}</span>
            <span className="text-[12px] leading-[1.5] text-neutral-500">{s.why}</span>
            <div className="mt-[4px] flex flex-wrap gap-[5.6px]">
              {t.state === "escalated" ? (
                <LinkBtn to={`/triage/${t.id}`} kind="primary" testId={`triage-${t.id}`}>Open triage</LinkBtn>
              ) : (
                <>
                  <Btn kind="primary" data-testid={`approve-${t.id}`} disabled={busy === t.id} onClick={() => act(t, "approve")}>
                    {tool ? `Allow ${toolVerb(t.pending?.tool)}` : "Approve"}
                  </Btn>
                  <Btn kind="secondary" data-testid={`changes-${t.id}`} onClick={() => navigate(`/clearance/${t.id}`)}>
                    {tool ? "Reject with a reason" : "Request changes"}
                  </Btn>
                </>
              )}
              <Btn kind="ghost" data-testid={`reject-${t.id}`} disabled={busy === t.id} onClick={() => act(t, "cancel")}>Reject</Btn>
            </div>
          </article>
        )
      })}
      <div className="mt-auto pt-[11.2px]">
        <h3 className="label mb-[5.6px]">Status stream</h3>
        <ol data-testid="status-stream" className="flex flex-col font-mono text-[11px] leading-[1.8]">
          {log.slice(-8).reverse().map((l) => (
            <li key={l.id} className="truncate">
              <span className="text-neutral-400">{clock(l.at)}</span> <span className="text-neutral-500">{shortId(l.task_id)} {l.text}</span>
            </li>
          ))}
          {log.length === 0 && <li className="text-neutral-600">quiet — nothing has happened yet</li>}
        </ol>
      </div>
    </aside>
  )
}
