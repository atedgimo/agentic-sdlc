// The HITL rail: persistent, never modal. It fills when the selected strip waits for a decision
// (awaiting_approval) or has escalated; otherwise it stays a quiet column that lists other strips on hold.
import { Fragment, useEffect, useState } from "react"
import { Button } from "@/components/ui/button"
import { Textarea } from "@/components/ui/textarea"
import { decide } from "@/lib/api"
import { failedAttempts, isToolPause, shortId, taskTitle, toolVerb } from "@/lib/model"
import type { Attempt, DecisionKind, Task } from "@/lib/types"
import { TraceLink } from "./TraceLink"

const WHY: Record<string, string> = {
  spec: "The pipeline pauses before every hand-off. Approving hands the spec to the Architect.",
  design: "The pipeline pauses before every hand-off. Approving hands the ADR to the Tech lead.",
  plan: "The pipeline pauses before every hand-off. Approving hands the first work item to the Coder.",
  implement: "The pipeline pauses before every hand-off. Approving sends this work item to Testing.",
  verify: "The pipeline pauses before every hand-off. Approving closes this work item and moves to the next one (or finishes).",
}

function plain(report: string): string {
  return report.replace(/```[a-z]*\n?[\s\S]*?```/g, "").replace(/\s+/g, " ").trim().slice(0, 300) || report.slice(0, 300)
}

function artifactSummary(task: Task, attempt: Attempt | undefined): string | null {
  const kind = task.pending?.artifact_kind
  const art = (attempt?.artifact ?? (kind ? task.artifacts[kind as "spec" | "adr" | "plan"] : null)) as Record<string, unknown> | null
  if (!art) return null
  if (kind === "plan") {
    const tasks = (art.tasks as { id: string; title: string }[] | undefined) ?? []
    return `plan with ${tasks.length} work item${tasks.length === 1 ? "" : "s"}: ${tasks.map((t) => `${t.id} ${t.title}`).join(" · ")}`
  }
  const title = typeof art.title === "string" ? art.title : ""
  const extra = kind === "adr" && typeof art.decision === "string" ? ` — ${art.decision}` : ""
  return `${kind}: ${title}${extra}`.slice(0, 220)
}

export function ClearanceRail({ task, others, onSelect }: { task: Task | null; others: Task[]; onSelect: (id: string) => void }) {
  const [note, setNote] = useState("")
  const [noteFor, setNoteFor] = useState<"changes" | "retry" | null>(null)
  const [busy, setBusy] = useState<DecisionKind | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    setNote("")
    setNoteFor(null)
    setError(null)
  }, [task?.id, task?.state, task?.pending?.attempt_n])

  const mode = task && isToolPause(task) ? "tool" : task?.state === "awaiting_approval" ? "approval" : task?.state === "escalated" ? "escalated" : "idle"

  const send = async (decision: DecisionKind) => {
    if (!task) return
    if ((decision === "changes" && !note.trim()) || (decision === "retry" && noteFor === "retry" && false)) return
    setBusy(decision)
    setError(null)
    try {
      await decide(task.id, decision, note.trim() || undefined)
      setNote("")
      setNoteFor(null)
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setBusy(null)
    }
  }

  const hold = others.filter((t) => t.state === "awaiting_approval" || t.state === "escalated")

  return (
    <aside
      data-testid="clearance-rail"
      data-mode={mode}
      className={`flex h-full min-h-0 flex-col gap-4 border-l-[3px] border-rule p-4 ${mode === "idle" ? "bg-board" : mode === "escalated" ? "bg-strip-failed" : "bg-strip-clearance"}`}
      aria-live="polite"
    >
      <h2 className="font-display text-sm font-semibold uppercase tracking-[0.2em]">Clearance</h2>

      {mode === "idle" && (
        <div className="flex flex-col gap-3 font-mono text-sm">
          <p className="text-muted-foreground">{task ? `Strip ${shortId(task.id)} needs no decision right now.` : "No strip selected."}</p>
          {hold.length > 0 && (
            <div>
              <p className="font-display text-xs font-semibold uppercase tracking-[0.18em]">On hold elsewhere</p>
              <ul className="mt-1 flex flex-col gap-1">
                {hold.map((t) => (
                  <li key={t.id}>
                    <button type="button" className="text-signal underline underline-offset-2" onClick={() => onSelect(t.id)}>
                      {shortId(t.id)} · {t.state === "escalated" ? "escalated" : isToolPause(t) ? `asks to ${toolVerb(t.pending?.tool)}` : `hold after ${t.pending?.step}`}
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}

      {task && mode === "tool" && <ToolAsk task={task} note={note} setNote={setNote} noteFor={noteFor} setNoteFor={setNoteFor} busy={busy} error={error} send={send} />}
      {task && (mode === "approval" || mode === "escalated") && <Decision task={task} mode={mode} note={note} setNote={setNote} noteFor={noteFor} setNoteFor={setNoteFor} busy={busy} error={error} send={send} />}
    </aside>
  )
}

function Decision({
  task,
  mode,
  note,
  setNote,
  noteFor,
  setNoteFor,
  busy,
  error,
  send,
}: {
  task: Task
  mode: "approval" | "escalated"
  note: string
  setNote: (v: string) => void
  noteFor: "changes" | "retry" | null
  setNoteFor: (v: "changes" | "retry" | null) => void
  busy: DecisionKind | null
  error: string | null
  send: (d: DecisionKind) => void
}) {
  const pending = task.pending
  const attempt = pending ? task.attempts.find((a) => a.n === pending.attempt_n) : task.attempts.at(-1)
  const failed = failedAttempts(task)
  const step = pending?.step ?? attempt?.step ?? "?"
  const item = task.cursor.work_item != null ? task.artifacts.plan?.tasks?.[task.cursor.work_item] : undefined
  const escalation = task.escalation as { reason?: string; step?: string; loops?: number } | null

  return (
    <div className="flex min-h-0 flex-col gap-4 font-sans text-sm">
      <div>
        <p className="font-mono text-xs text-muted-foreground">
          {shortId(task.id)} · {taskTitle(task)}
        </p>
        <p data-testid="clearance-title" className="font-display text-2xl font-semibold uppercase leading-tight tracking-wide">
          {mode === "approval" ? `Waiting after ${step}` : `Escalated at ${escalation?.step ?? step}`}
        </p>
        {attempt && (
          <p className="font-mono text-xs text-muted-foreground">
            attempt #{attempt.n} · {attempt.agent}
            {item ? ` · ${item.id} ${item.title}` : ""}
          </p>
        )}
      </div>

      <Section title="What happened">
        <p data-testid="clearance-what">
          {attempt
            ? `${attempt.agent} made ${attempt.summary?.tool_calls ?? 0} tool calls (${(attempt.summary?.tools ?? []).join(", ") || "none"})` +
              (attempt.gate ? ` and ${attempt.gate.passed ? "passed" : "failed"} the ${attempt.gate.name} gate.` : ".")
            : "No attempt recorded."}
        </p>
        {attempt?.summary?.writes !== undefined && (
          <p data-testid="clearance-writes" className="mt-1 font-mono text-xs">
            {attempt.summary.writes.length ? `wrote: ${attempt.summary.writes.join(", ")}` : "wrote: nothing"}
            {attempt.summary.commits?.length ? ` · commit ${attempt.summary.commits.join(", ")}` : ""}
          </p>
        )}
        {artifactSummary(task, attempt) && <p className="mt-1 font-mono text-xs">{artifactSummary(task, attempt)}</p>}
        {attempt?.verdict?.summary && <p className="mt-1 font-mono text-xs">verdict: {attempt.verdict.verdict} — {attempt.verdict.summary}</p>}
        {attempt?.report && !artifactSummary(task, attempt) && !attempt.verdict && (
          <p className="mt-1 line-clamp-4 font-mono text-xs text-muted-foreground">{plain(attempt.report)}</p>
        )}
        <div className="mt-1">
          <TraceLink url={attempt?.trace_url ?? null} testId="clearance-trace" />
        </div>
      </Section>

      <Section title={mode === "approval" ? "Why it paused" : "Why it escalated"}>
        <p data-testid="clearance-why">
          {mode === "approval" ? WHY[step] ?? "The pipeline pauses before every hand-off." : escalation?.reason ?? task.feedback ?? "The agents used up their loops."}
        </p>
        {mode === "escalated" && (
          <p className="mt-1 font-mono text-xs text-muted-foreground">
            loops used: {task.loops}/{task.max_loops}
          </p>
        )}
      </Section>

      <Section title={`Failed attempts (${failed.length})`}>
        {failed.length === 0 ? (
          <p className="text-muted-foreground">None on this strip.</p>
        ) : (
          <ul data-testid="clearance-failed" className="flex flex-col gap-1 font-mono text-xs">
            {failed.map((a) => (
              <li key={a.n} className="flex gap-2">
                <span className="shrink-0">#{a.n}</span>
                <span>
                  {a.step} · {a.agent}
                  {a.work_item != null ? ` · item ${a.work_item + 1}` : ""}: {a.error ?? a.gate?.reasons.join("; ") ?? "gate failed"}
                </span>
              </li>
            ))}
          </ul>
        )}
      </Section>

      {(noteFor === "changes" || noteFor === "retry") && (
        <div className="flex flex-col gap-1">
          <label htmlFor="clearance-note" className="font-display text-xs font-semibold uppercase tracking-[0.18em]">
            {noteFor === "changes" ? "What should change" : "Guidance for the retry (optional)"}
          </label>
          <Textarea
            id="clearance-note"
            data-testid="changes-note"
            value={note}
            onChange={(e) => setNote(e.target.value)}
            placeholder={noteFor === "changes" ? "e.g. split T2 into two items; sqrt must raise on negatives" : "e.g. the tests expect ValueError, not None"}
            className="min-h-24 bg-strip-idle font-mono text-xs"
          />
        </div>
      )}

      {error && (
        <p role="alert" data-testid="clearance-error" className="border-l-2 border-destructive pl-2 font-mono text-xs text-destructive">
          {error}
        </p>
      )}

      <div className="mt-auto flex flex-wrap gap-2">
        {mode === "approval" ? (
          <>
            <Button data-testid="approve" disabled={busy !== null} onClick={() => send("approve")}>
              {busy === "approve" ? "Approving…" : "Approve"}
            </Button>
            {noteFor === "changes" ? (
              <Button data-testid="request-changes" variant="outline" disabled={busy !== null || !note.trim()} onClick={() => send("changes")}>
                {busy === "changes" ? "Sending…" : "Send changes"}
              </Button>
            ) : (
              <Button data-testid="request-changes" variant="outline" disabled={busy !== null} onClick={() => setNoteFor("changes")}>
                Request changes
              </Button>
            )}
          </>
        ) : (
          <>
            {noteFor === "retry" ? (
              <Button data-testid="retry" disabled={busy !== null} onClick={() => send("retry")}>
                {busy === "retry" ? "Retrying…" : "Retry now"}
              </Button>
            ) : (
              <Button data-testid="retry" disabled={busy !== null} onClick={() => setNoteFor("retry")}>
                Retry
              </Button>
            )}
          </>
        )}
        <Button data-testid="reject" variant="destructive" disabled={busy !== null} onClick={() => send("cancel")}>
          {busy === "cancel" ? "Stopping…" : "Reject task"}
        </Button>
      </div>
    </div>
  )
}

/** A gated tool call (kagent paused the agent before it); the reviewer allows it, rejects it with a reason, or ends the task. */
export function ToolAsk({
  task,
  note,
  setNote,
  noteFor,
  setNoteFor,
  busy,
  error,
  send,
}: {
  task: Task
  note: string
  setNote: (v: string) => void
  noteFor: "changes" | "retry" | null
  setNoteFor: (v: "changes" | "retry" | null) => void
  busy: DecisionKind | null
  error: string | null
  send: (d: DecisionKind) => void
}) {
  const pending = task.pending!
  const tool = pending.tool!
  const attempt = task.attempts.find((a) => a.n === pending.attempt_n)
  const agent = attempt?.agent ?? "agent"
  const verb = toolVerb(tool)
  const message = typeof tool.args.message === "string" ? tool.args.message : null
  const path = typeof tool.args.path === "string" ? tool.args.path : null
  const other = Object.entries(tool.args).filter(([k]) => k !== "message" && k !== "path" && k !== "content")
  const writes = pending.writes_so_far ?? []
  return (
    <div className="flex min-h-0 flex-col gap-4 font-sans text-sm">
      <div>
        <p className="font-mono text-xs text-muted-foreground">
          {shortId(task.id)} · {taskTitle(task)}
        </p>
        <p data-testid="clearance-title" className="font-display text-2xl font-semibold uppercase leading-tight tracking-wide">
          {agent} asks to {verb}
        </p>
        <p className="font-mono text-xs text-muted-foreground">
          attempt #{pending.attempt_n} · {pending.step} · tool {tool.name}
        </p>
      </div>

      <Section title="The call">
        <dl data-testid="clearance-call" className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 font-mono text-xs">
          {message !== null && (
            <>
              <dt className="text-muted-foreground">message</dt>
              <dd className="whitespace-pre-wrap break-words">{message}</dd>
            </>
          )}
          {path !== null && (
            <>
              <dt className="text-muted-foreground">path</dt>
              <dd className="break-all">{path}</dd>
            </>
          )}
          {other.map(([k, v]) => (
            <Fragment key={k}>
              <dt className="text-muted-foreground">{k}</dt>
              <dd className="break-all">{typeof v === "string" ? v.slice(0, 200) : JSON.stringify(v).slice(0, 200)}</dd>
            </Fragment>
          ))}
        </dl>
      </Section>

      <Section title="What it did so far">
        <p data-testid="clearance-sofar" className="font-mono text-xs">
          {writes.length ? `wrote: ${writes.join(", ")}` : "no files written yet"}
          {attempt?.summary?.tool_calls ? ` · ${attempt.summary.tool_calls} tool calls` : ""}
        </p>
      </Section>

      <Section title="Why it paused">
        <p data-testid="clearance-why">
          {tool.name} requires your approval before it runs (kagent <code>requireApproval</code>; the step's policy for this tool is <code>human</code>).
          Allowing runs it now; rejecting sends your reason to the {agent}, which adapts and continues.
        </p>
      </Section>

      {noteFor === "changes" && (
        <div className="flex flex-col gap-1">
          <label htmlFor="clearance-note" className="font-display text-xs font-semibold uppercase tracking-[0.18em]">
            Why not — the {agent} reads this
          </label>
          <Textarea
            id="clearance-note"
            data-testid="changes-note"
            value={note}
            onChange={(e) => setNote(e.target.value)}
            placeholder="e.g. the commit message must reference the work item; run the tests again first"
            className="min-h-24 bg-strip-idle font-mono text-xs"
          />
        </div>
      )}

      {error && (
        <p role="alert" data-testid="clearance-error" className="border-l-2 border-destructive pl-2 font-mono text-xs text-destructive">
          {error}
        </p>
      )}

      <div className="mt-auto flex flex-wrap gap-2">
        <Button data-testid="approve" disabled={busy !== null} onClick={() => send("approve")}>
          {busy === "approve" ? "Allowing…" : `Allow ${verb}`}
        </Button>
        {noteFor === "changes" ? (
          <Button data-testid="request-changes" variant="outline" disabled={busy !== null || !note.trim()} onClick={() => send("changes")}>
            {busy === "changes" ? "Sending…" : "Send rejection"}
          </Button>
        ) : (
          <Button data-testid="request-changes" variant="outline" disabled={busy !== null} onClick={() => setNoteFor("changes")}>
            Reject with a reason
          </Button>
        )}
        <Button data-testid="reject" variant="destructive" disabled={busy !== null} onClick={() => send("cancel")}>
          {busy === "cancel" ? "Stopping…" : "Reject task"}
        </Button>
      </div>
    </div>
  )
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="border-t border-rule/40 pt-2">
      <h3 className="mb-1 font-display text-xs font-semibold uppercase tracking-[0.18em]">{title}</h3>
      {children}
    </section>
  )
}
