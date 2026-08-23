// Failure triage: the attempts of the exhausted loop side by side, the evidence, and where to send it back to.
import { useEffect, useMemo, useState } from "react"
import { useNavigate, useParams } from "react-router"
import { GitLinks } from "@/components/GitLinks"
import { TraceLink } from "@/components/TraceLink"
import { Btn, Card, Empty, LinkBtn, Section } from "@/components/shell/Primitives"
import { TopBar } from "@/components/shell/TopBar"
import { decide, getCostStrips } from "@/lib/api"
import { agentLabel, attemptCost, fmtSeconds, loopAttempts, loopInfo, money, shortId, stepsFor, taskTitle, traceUrlOf } from "@/lib/model"
import { useApp } from "@/lib/store"
import type { Attempt, Task } from "@/lib/types"
import { cn } from "@/lib/utils"

const TESTS = /(^|\/)tests?\//

function verdictLine(a: Attempt): string {
  if (a.step === "verify") {
    const f = a.verdict?.failures?.[0] ?? a.gate?.reasons?.[0] ?? (a.gate?.passed ? "passed" : "failed")
    return `verify ${a.gate?.passed ? "✓" : "✗"} ${f.replace(/^verdict: fail — /, "").slice(0, 60)}`
  }
  return `${a.step} ${a.gate?.passed ? "✓" : "✗"} ${(a.gate?.reasons?.[0] ?? "").slice(0, 60)}`
}

function patternSentence(attempts: Attempt[]): string {
  const verifies = attempts.filter((a) => a.step === "verify" && a.gate && !a.gate.passed)
  const firsts = verifies.map((a) => a.verdict?.failures?.[0] ?? a.gate?.reasons?.[0] ?? "")
  const same = firsts.length > 1 && firsts.every((f) => f === firsts[0])
  const coderAttempts = attempts.filter((a) => a.step === "implement")
  const files = new Set(coderAttempts.flatMap((a) => a.summary?.writes ?? []))
  const parts: string[] = []
  if (verifies.length === 1) parts.push(`Testing failed once (${firsts[0].slice(0, 60)})`)
  else if (verifies.length) parts.push(same ? `The same test failed all ${verifies.length} times` : `${verifies.length} verify attempts failed for different reasons`)
  if (coderAttempts.length === 1) parts.push(`the Coder wrote ${files.size ? [...files].map((f) => f.split("/").pop()).join(", ") : "nothing"} in its single attempt`)
  else if (coderAttempts.length) parts.push(files.size > 1 ? `the Coder rewrote ${files.size} different files across ${coderAttempts.length} attempts` : `the Coder rewrote the same ${files.size === 1 ? [...files][0]?.split("/").pop() : "file"} each time`)
  return parts.length ? parts.join(", and ") + ". That pattern is the finding — not any single attempt." : "No failed attempts recorded for this item."
}

export function Triage() {
  const { id } = useParams()
  const { stream, config } = useApp()
  const navigate = useNavigate()
  const task = id ? (stream.tasks[id] ?? null) : null
  const [costs, setCosts] = useState<Record<string, { usd: number }>>({})
  const [target, setTarget] = useState<string | null>(null)
  const [note, setNote] = useState("")
  const [busy, setBusy] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  useEffect(() => {
    getCostStrips("30d").then((c) => setCosts(c.strips)).catch(() => undefined)
  }, [id])
  useEffect(() => {
    if (task && task.state !== "escalated") navigate(task.state === "awaiting_approval" ? `/clearance/${task.id}` : "/", { replace: true })
  }, [task?.state, task?.id])

  const options = useMemo(() => {
    if (!task) return []
    const steps = stepsFor(task, config?.pipelines)
    const idx = task.cursor.step_index
    const cur = steps[idx]
    const out: { step: string; label: string; consequence: string }[] = []
    const loopTarget = cur?.on_fail ?? (cur?.step === "verify" ? "implement" : cur?.step)
    if (loopTarget) out.push({ step: loopTarget, label: agentLabel(steps.find((s) => s.step === loopTarget)?.agent ?? "coder"), consequence: "retry the same item with your note" })
    for (const s of steps.slice(0, idx).reverse()) {
      if (s.per_work_item || s.step === loopTarget) continue
      if (s.artifact_kind === "plan") out.push({ step: s.step, label: agentLabel(s.agent), consequence: "re-plan the work items (the plan is regenerated)" })
      else if (s.artifact_kind === "adr") out.push({ step: s.step, label: agentLabel(s.agent), consequence: "amend the ADR (ADR and plan are regenerated)" })
      else if (s.artifact_kind === "spec") out.push({ step: s.step, label: agentLabel(s.agent), consequence: "rewrite the spec (everything after it is regenerated)" })
    }
    return out
  }, [task?.id, task?.cursor.step_index, config])
  useEffect(() => {
    if (!target && options.length) setTarget(options[0].step)
  }, [options, target])

  if (!task) {
    return (
      <>
        <TopBar title="Triage" crumb={{ to: "/", label: "Strips" }} />
        <main className="p-[16.8px]"><Empty>Strip {id} is not on the board{stream.snapshots ? "." : " — waiting for the stream…"}</Empty></main>
      </>
    )
  }
  const loop = loopInfo(task, config?.pipelines)
  const attempts = loopAttempts(task)
  const lastVerify = [...attempts].reverse().find((a) => a.step === "verify") ?? attempts.at(-1)
  const stripUsd = task.trace_id ? costs[task.trace_id]?.usd : undefined
  const tokIn = task.attempts.reduce((s, a) => s + (a.summary?.usage?.input ?? 0), 0)
  const tokOut = task.attempts.reduce((s, a) => s + (a.summary?.usage?.output ?? 0), 0)
  const agentTime = task.attempts.reduce((s, a) => s + (a.summary?.seconds ?? 0), 0)
  const coderAttempts = attempts.filter((a) => a.step === "implement")
  const testTouched = coderAttempts.some((a) => (a.summary?.writes ?? []).some((w) => TESTS.test(w)))
  const item = task.cursor.work_item
  const items = task.artifacts.plan?.tasks?.length ?? 0
  const targetLabel = options.find((o) => o.step === target)?.label ?? "Coder"

  const send = async (kind: "retry-from" | "retry" | "cancel") => {
    setBusy(kind)
    setError(null)
    try {
      if (kind === "cancel") await decide(task.id, "cancel")
      else if (kind === "retry") await decide(task.id, "retry", note.trim() || undefined)
      else await decide(task.id, "retry", note.trim() || undefined, target ?? undefined)
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setBusy(null)
    }
  }

  return (
    <>
      <TopBar
        title={<span className="flex items-center gap-[8px]"><span className="font-mono text-[12.5px] text-fail">{shortId(task.id)}</span>{taskTitle(task)}</span>}
        crumb={{ to: "/", label: "Strips" }}
        right={<><GitLinks task={task} /><TraceLink url={traceUrlOf(lastVerify ?? null, task, config?.langfuse_public_url, config?.langfuse_project)} testId="trace-link" /><LinkBtn to={`/strips/${task.id}`} kind="ghost">Strip view</LinkBtn></>}
      >
        <span data-testid="escalated-pill" className="rounded-[99px] bg-fail-fill px-[8px] py-[3px] font-mono text-[11px] text-fail-on">
          escalated · loop exhausted {loop.n}/{loop.max}
        </span>
      </TopBar>
      <div className="flex min-h-0 flex-1 flex-col overflow-y-auto">
        <section className="flex flex-col gap-[8.4px] border-b border-neutral-800 p-[16.8px]">
          <span className="label">Coder ⟲ Testing{item != null && items ? ` · item ${item + 1}/${items}` : ""} · every attempt</span>
          <div data-testid="attempt-band" className="flex gap-[11.2px]">
            {attempts.map((a, i) => {
              const last = i === attempts.length - 1
              return (
                <Card key={a.n} data-testid={`band-${a.n}`} className={cn("flex flex-1 flex-col gap-[5px] px-[11.2px] py-[8.4px]", last && "border-fail-border bg-fail/5")}>
                  <span className="font-mono text-[11px] text-neutral-400">attempt {a.n} · {a.summary?.seconds ? fmtSeconds(a.summary.seconds) : "—"}</span>
                  <span className={cn("font-mono text-[11.5px]", a.gate?.passed ? "text-neutral-300" : "text-fail")}>{verdictLine(a)}</span>
                  <span className="font-mono text-[11px] text-neutral-500">{(a.summary?.tools ?? []).join(", ") || a.agent} · {money(attemptCost(task, a, stripUsd))}</span>
                </Card>
              )
            })}
            {attempts.length === 0 && <Empty>No attempts recorded for the current item.</Empty>}
          </div>
          <p data-testid="pattern" className="text-[12px] text-neutral-500">{patternSentence(attempts)}</p>
        </section>
        <div className="flex min-h-0 flex-1">
          <section className="flex min-w-0 flex-1 flex-col gap-[11.2px] p-[16.8px]">
            <span className="label">{lastVerify ? `Attempt ${lastVerify.n} · ${lastVerify.step === "verify" ? "testing verdict" : `${lastVerify.agent} result`}` : "Evidence"}</span>
            <pre data-testid="evidence-pre" className="rounded-[8px] border border-neutral-800 bg-pre p-[11.2px] font-mono text-[11.5px] leading-[1.75] whitespace-pre-wrap text-neutral-300">
              {lastVerify?.evidence?.pytest?.output_tail || lastVerify?.evidence?.pytest?.summary || lastVerify?.gate?.reasons.join("\n") || "no pytest output recorded"}
            </pre>
            {lastVerify?.verdict?.feedback_for_coder && (
              <blockquote className="border-l-2 border-accent-600 py-[5.6px] pl-[11.2px]">
                <span className="label block">verdict.feedback_for_coder</span>
                <p className="mt-[4px] text-[12.5px] leading-[1.6]">{lastVerify.verdict.feedback_for_coder}</p>
              </blockquote>
            )}
            {(task.escalation?.feedback || task.escalation?.reason) && (
              <blockquote data-testid="escalation-note" className="border-l-2 border-fail-border py-[5.6px] pl-[11.2px]">
                <span className="label block">escalation · orchestrator</span>
                <p className="mt-[4px] text-[12.5px] leading-[1.6]">{task.escalation?.reason}{task.escalation?.feedback && task.escalation.feedback !== lastVerify?.verdict?.feedback_for_coder ? ` — ${task.escalation.feedback.slice(0, 400)}` : ""}</p>
              </blockquote>
            )}
            <footer className="mt-auto pt-[11.2px]">
              <span className="label block">Spend on this strip</span>
              <span className="font-mono text-[11.5px] text-neutral-300">
                {money(stripUsd)} across {task.attempts.length} attempts · {tokIn.toLocaleString()} in / {tokOut.toLocaleString()} out tokens · {fmtSeconds(Math.round(agentTime))} of agent time
              </span>
            </footer>
          </section>
          <aside className="flex w-[392px] shrink-0 flex-col gap-[16.8px] overflow-y-auto border-l border-neutral-800 p-[16.8px]">
            <Section label="What changed each attempt">
              <ul data-testid="diffstats" className="flex flex-col gap-[3px] font-mono text-[11.5px]">
                {coderAttempts.map((a, i) => {
                  const d = a.summary?.diffstat ?? {}
                  const files = a.summary?.writes ?? []
                  return (
                    <li key={a.n} className="text-neutral-300">
                      {i + 1} · {files.length ? files.map((f) => f.split("/").pop()).join(", ") : "no files written"}
                      {files.map((f) => d[f]).filter(Boolean).length ? (
                        <span className="ml-[8px] text-neutral-500">
                          +{files.reduce((s, f) => s + (d[f]?.[0] ?? 0), 0)} −{files.reduce((s, f) => s + (d[f]?.[1] ?? 0), 0)}
                        </span>
                      ) : null}
                    </li>
                  )
                })}
                {coderAttempts.length === 0 && <li className="text-neutral-600">no implement attempts on this item</li>}
              </ul>
              {coderAttempts.length > 0 && <p className="text-[12px] text-neutral-500">{testTouched ? "A test file was written during these attempts." : "The test file was never touched — the Coder's scope did not allow it."}</p>}
            </Section>
            <Section label="Where to send it back to">
              <div role="radiogroup" data-testid="send-back" className="flex flex-col gap-[5.6px]">
                {options.map((o) => (
                  <label key={o.step} data-testid={`target-${o.step}`} className={cn("flex cursor-pointer items-start gap-[8.4px] rounded-[8px] border px-[11.2px] py-[8.4px]", target === o.step ? "border-accent-600 bg-accent-900/40" : "border-neutral-800")}>
                    <input type="radio" name="target" value={o.step} checked={target === o.step} onChange={() => setTarget(o.step)} className="mt-[3px] accent-[#9184d9]" />
                    <span className="text-[12.5px]">
                      <span className={cn("font-medium", target === o.step && "text-accent-200")}>{o.label}</span>
                      <span className="text-neutral-500"> — {o.consequence}</span>
                    </span>
                  </label>
                ))}
              </div>
            </Section>
            <label className="flex flex-col gap-[5.6px] text-[12.5px] text-neutral-300">
              Note carried into the retry
              <textarea data-testid="retry-note" rows={4} value={note} onChange={(e) => setNote(e.target.value)} className="w-full resize-none rounded-[8px] border border-neutral-800 bg-surface px-[11.2px] py-[8.4px] font-mono text-[12px] outline-none focus:border-accent-600" placeholder="Decide storage in the ADR, then re-plan item 2 with the test file in scope." />
            </label>
            {error && (
              <p role="alert" className="border-l-2 border-fail-border pl-[8.4px] font-mono text-[12px] text-fail">{error}</p>
            )}
            <div className="mt-auto flex flex-col gap-[8.4px]">
              <Btn kind="primary" block data-testid="retry-from" disabled={busy !== null || !target} onClick={() => send("retry-from")}>
                {busy === "retry-from" ? "Retrying…" : `Retry from ${targetLabel} with this note`}
              </Btn>
              <Btn kind="secondary" block data-testid="retry-reset" disabled={busy !== null} onClick={() => send("retry")}>
                {busy === "retry" ? "Retrying…" : "Reset the loop counter only"}
              </Btn>
              <Btn kind="ghost" block data-testid="reject" disabled={busy !== null} onClick={() => send("cancel")}>
                {busy === "cancel" ? "Stopping…" : "Reject task"}
              </Btn>
              <p className="text-[11.5px] leading-[1.5] text-neutral-500">Retrying resets <code className="font-mono">loops</code> to 0 and keeps the strip's attempt history.</p>
            </div>
          </aside>
        </div>
      </div>
    </>
  )
}

export type { Task }
