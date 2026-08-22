// The decision pane of the approval gate: the gate's checks, the strip's history, the note, three block buttons.
import { useEffect, useState } from "react"
import { ToolAsk } from "@/components/ClearanceRail"
import { Btn, Section } from "@/components/shell/Primitives"
import { decide } from "@/lib/api"
import { agentLabel, clockShort, isToolPause, stepsFor } from "@/lib/model"
import type { Attempt, DecisionKind, StepDef, Task } from "@/lib/types"
import { cn } from "@/lib/utils"

function nextLabel(task: Task, pipelines?: Record<string, StepDef[]>): string {
  const steps = stepsFor(task, pipelines)
  const idx = task.cursor.step_index
  const step = steps[idx]
  const next = steps[idx + 1]
  const items = task.artifacts.plan?.tasks ?? []
  const item = task.cursor.work_item ?? 0
  if (!step) return "continue"
  if (step.step === "verify" || (step.per_work_item && !next?.per_work_item)) {
    return item + 1 < items.length ? `close item ${items[item]?.id ?? item + 1}, start ${items[item + 1]?.id ?? `item ${item + 2}`}` : "complete the strip"
  }
  if (next?.per_work_item && !step.per_work_item) return `start the Coder on ${items[0]?.id ?? "the first work item"}`
  if (next) return `${next.step === "verify" ? "send item to Testing" : `start the ${agentLabel(next.agent)} on the ${step.artifact_kind ?? step.step}`}`
  return "complete the strip"
}

export function GateChecks({ attempt }: { attempt: Attempt | undefined }) {
  const gate = attempt?.gate
  if (!gate) return <p className="font-mono text-[11.5px] text-neutral-500">no gate on this attempt</p>
  const checks = gate.checks ?? []
  const ok = checks.filter((c) => c.passed).length
  return (
    <div data-testid="gate-checks" className="flex flex-col gap-[8.4px]">
      <div className="flex items-center gap-[8.4px] rounded-[8px] border border-neutral-800 bg-surface px-[11.2px] py-[8.4px]">
        <span className={cn("rounded-[3px] px-[6px] py-[2px] font-mono text-[11px]", gate.passed ? "bg-neutral-800 text-neutral-200" : "bg-fail-fill text-fail-on")}>{gate.passed ? "passed" : "failed"}</span>
        <span className="text-[12.5px] text-neutral-300">{checks.length ? `${ok} of ${checks.length} checks` : gate.reasons.join("; ") || "no checks recorded"}</span>
      </div>
      <ul className="flex flex-col gap-[3px] font-mono text-[11.5px]">
        {checks.map((c) => (
          <li key={c.name} className={c.passed ? "text-neutral-300" : "text-fail"} title={c.detail ?? undefined}>
            {c.passed ? "✓" : "✗"} {c.name}
          </li>
        ))}
      </ul>
      <p className="text-[12px] leading-[1.5] text-neutral-500">The gate is deterministic — it checks shape, not judgement. What it cannot judge is what it hands to you.</p>
    </div>
  )
}

export function History({ task }: { task: Task }) {
  const rows = task.decisions.map((d) => ({
    at: d.at,
    text: d.kind === "tool"
      ? `${d.tool} ${d.decision === "approve" ? "allowed" : d.decision === "changes" ? "rejected" : d.decision} by you${d.comment ? ` — “${d.comment.slice(0, 60)}”` : ""}`
      : `${d.step} · ${d.decision === "approve" ? "approved" : d.decision === "changes" ? "changes requested" : d.decision === "retry" ? `retry${d.from_step ? ` from ${d.from_step}` : ""}` : "rejected"} by you${d.comment && d.decision !== "approve" ? ` — “${d.comment.slice(0, 60)}”` : ""}`,
  }))
  if (task.pending) rows.push({ at: task.pending.since, text: `${task.pending.kind === "tool" ? task.pending.tool?.name : task.pending.step} · awaiting you` })
  return (
    <ol data-testid="history" className="flex flex-col gap-[3px] font-mono text-[11.5px] text-neutral-300">
      {rows.map((r, i) => (
        <li key={i}>
          <span className="text-neutral-500">{clockShort(r.at)}</span> {r.text}
        </li>
      ))}
      {rows.length === 0 && <li className="text-neutral-600">no decisions yet</li>}
    </ol>
  )
}

export function DecisionPane({ task, attempt, pipelines }: { task: Task; attempt: Attempt | undefined; pipelines?: Record<string, StepDef[]> }) {
  const [note, setNote] = useState("")
  const [noteFor, setNoteFor] = useState<"changes" | "retry" | null>(null)
  const [busy, setBusy] = useState<DecisionKind | null>(null)
  const [error, setError] = useState<string | null>(null)
  useEffect(() => {
    setNote("")
    setNoteFor(null)
    setError(null)
  }, [task.id, task.state, task.pending?.attempt_n])
  const send = async (d: DecisionKind) => {
    setBusy(d)
    setError(null)
    try {
      await decide(task.id, d, note.trim() || undefined)
      setNote("")
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setBusy(null)
    }
  }
  const tool = isToolPause(task)
  const step = task.pending?.step ?? attempt?.step ?? ""
  return (
    <aside data-testid="decision-pane" className="flex w-[380px] shrink-0 flex-col gap-[16.8px] overflow-y-auto border-l border-neutral-800 p-[16.8px]">
      {tool ? (
        <ToolAsk task={task} note={note} setNote={setNote} noteFor={noteFor} setNoteFor={setNoteFor} busy={busy} error={error} send={send} />
      ) : (
        <>
          <Section label={`Gate · ${attempt?.gate?.name ?? "—"}`}>
            <GateChecks attempt={attempt} />
          </Section>
          <Section label="History">
            <History task={task} />
          </Section>
          <div className="mt-auto flex flex-col gap-[8.4px]">
            <label htmlFor="gate-note" className="text-[12.5px] text-neutral-300">
              Note to the agent <span className="text-neutral-500">— required to request changes</span>
            </label>
            <textarea
              id="gate-note"
              data-testid="changes-note"
              value={note}
              onChange={(e) => setNote(e.target.value)}
              rows={4}
              className="w-full resize-none rounded-[8px] border border-neutral-800 bg-surface px-[11.2px] py-[8.4px] font-mono text-[12px] outline-none focus:border-accent-600"
              placeholder={step === "plan" ? "Drop T-3; cli.py is out of scope for this ADR." : `What should change in the ${step}?`}
            />
            {error && (
              <p role="alert" data-testid="clearance-error" className="border-l-2 border-fail-border pl-[8.4px] font-mono text-[12px] text-fail">
                {error}
              </p>
            )}
            <Btn kind="primary" block data-testid="approve" disabled={busy !== null} onClick={() => send("approve")}>
              {busy === "approve" ? "Approving…" : `Approve — ${nextLabel(task, pipelines)}`}
            </Btn>
            <Btn kind="secondary" block data-testid="request-changes" disabled={busy !== null || !note.trim()} onClick={() => send("changes")}>
              {busy === "changes" ? "Sending…" : `Request changes — re-run ${step} with the note`}
            </Btn>
            <Btn kind="ghost" block data-testid="reject" disabled={busy !== null} onClick={() => send("cancel")}>
              {busy === "cancel" ? "Stopping…" : "Reject task"}
            </Btn>
            <p className="text-[11.5px] leading-[1.5] text-neutral-500">
              The orchestrator has been parked in <code className="font-mono">awaiting_approval</code> since {task.pending ? clockShort(task.pending.since) : "—"}. Nothing is burning tokens while it waits.
            </p>
          </div>
        </>
      )}
    </aside>
  )
}
