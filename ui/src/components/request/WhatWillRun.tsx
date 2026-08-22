import { useEffect, useState } from "react"
import { Card } from "@/components/shell/Primitives"
import { getCostSummary, getStats } from "@/lib/api"
import { fmtSeconds, money } from "@/lib/model"
import type { StepDef } from "@/lib/types"

const TITLE: Record<string, string> = { pdm: "PDM → spec", architect: "Architect → ADR", techlead: "Tech lead → plan", coder: "Coder", testing: "Testing" }

export function WhatWillRun({ steps, pipeline, project }: { steps: StepDef[] | undefined; pipeline: string; project: string }) {
  const [hint, setHint] = useState<{ usd: number | null; seconds: number | null; source: string } | null>(null)
  useEffect(() => {
    let alive = true
    Promise.all([getCostSummary("30d").catch(() => null), getStats().catch(() => null)]).then(([c, s]) => {
      if (!alive) return
      setHint({ usd: c?.per_completed_strip ?? null, seconds: s?.typical_duration_s ?? null, source: c?.source ?? "unavailable" })
    })
    return () => {
      alive = false
    }
  }, [])
  const entries: { title: string; detail: string[]; accent?: boolean }[] = []
  if (steps) {
    const block = steps.filter((s) => s.per_work_item)
    for (const s of steps) {
      if (s.per_work_item) continue
      entries.push({ title: TITLE[s.agent] ?? `${s.agent} → ${s.step}`, detail: [`gate ${s.gate ?? "none"}${s.approval ? " · your approval" : ""}`] })
    }
    const loopSteps = block.length ? block : steps.filter((s) => s.step === "implement" || s.step === "verify")
    if (loopSteps.length) {
      const max = Math.max(...loopSteps.map((s) => s.max_loops)) + 1
      entries.push({
        title: "Coder ⟲ Testing",
        detail: [`${block.length ? "per work item · " : ""}up to ${max} attempts`, `gates ${loopSteps.map((s) => s.gate).filter(Boolean).join(", ")}${loopSteps.some((s) => s.approval) ? " · your approval" : ""}`],
        accent: true,
      })
    }
  }
  return (
    <aside data-testid="what-will-run" className="flex w-[330px] shrink-0 flex-col gap-[16.8px] border-l border-neutral-800 p-[16.8px]">
      <span className="label">What will run</span>
      <ol className="flex flex-col gap-[11.2px]">
        {entries.map((e) => (
          <li key={e.title} className={`flex gap-[11.2px] border-l pl-[11.2px] ${e.accent ? "border-accent-700" : "border-neutral-800"}`}>
            <div className="flex flex-col gap-[3px]">
              <span className={`text-[13px] font-medium ${e.accent ? "text-accent-200" : ""}`}>{e.title}</span>
              {e.detail.map((d) => (
                <span key={d} className="font-mono text-[11px] text-neutral-500">{d}</span>
              ))}
            </div>
          </li>
        ))}
        {entries.length > 0 && <li className="pl-[11.2px] text-[12px] text-neutral-500">Escalates to you after the last attempt — from triage you send it back to the Coder, the Tech lead or the Architect.</li>}
        {entries.length === 0 && <li className="font-mono text-[11px] text-neutral-600">pipeline “{pipeline}” — loading…</li>}
      </ol>
      <Card data-testid="cost-hint" className="mt-auto p-[11.2px] text-[12px] leading-[1.5] text-neutral-300">
        {hint?.usd != null ? (
          <>
            Comparable runs on <span className="font-mono">{project}</span> cost about <span className="font-mono text-text">{money(hint.usd)}</span>
            {hint.seconds != null ? <> and took <span className="font-mono text-text">{fmtSeconds(hint.seconds)}</span></> : null} — {hint.source === "demo" ? "demo numbers" : "from Langfuse, completed strips, last 30 days"}.
          </>
        ) : (
          <span className="text-neutral-500">No comparable runs yet — the first completed strip sets the baseline.</span>
        )}
      </Card>
    </aside>
  )
}
