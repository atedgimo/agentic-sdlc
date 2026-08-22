// Cost & tokens: the header ticker opened up and attributed to the loop that caused it — Langfuse's numbers, one layer.
import { useEffect, useState } from "react"
import { Link } from "react-router"
import { Card, Empty, Section } from "@/components/shell/Primitives"
import { TopBar } from "@/components/shell/TopBar"
import { getCostSummary } from "@/lib/api"
import { agentLabel, fmtTokens, money, shortId } from "@/lib/model"
import { useApp } from "@/lib/store"
import type { CostSummary } from "@/lib/types"
import { cn } from "@/lib/utils"

type Range = "today" | "7d" | "30d"
const RANGES: { key: Range; label: string }[] = [
  { key: "today", label: "Today" },
  { key: "7d", label: "7 days" },
  { key: "30d", label: "30 days" },
]

function Kpi({ label, value, unit, sub, tone, testId }: { label: string; value: string; unit?: string; sub?: string; tone?: "fail"; testId?: string }) {
  return (
    <div data-testid={testId} className="flex flex-1 flex-col border-r border-neutral-800 p-[16.8px] last:border-r-0">
      <span className="label">{label}</span>
      <span className={cn("mt-[6px] text-[30px] leading-none font-medium", tone === "fail" && "text-fail")}>
        {value}
        {unit && <span className="ml-[2px] text-[16px] text-neutral-500">{unit}</span>}
      </span>
      {sub && <span className="mt-[6px] font-mono text-[11px] text-neutral-500">{sub}</span>}
    </div>
  )
}

export function Cost() {
  const { stream } = useApp()
  const [range, setRange] = useState<Range>("7d")
  const [data, setData] = useState<CostSummary | null>(null)
  useEffect(() => {
    let alive = true
    const tick = () => getCostSummary(range).then((d) => alive && setData(d)).catch(() => alive && setData(null))
    tick()
    const id = window.setInterval(tick, 30_000)
    return () => {
      alive = false
      window.clearInterval(id)
    }
  }, [range])
  const unavailable = !data || data.source === "unavailable"
  const byAgent = data?.by_agent ?? []
  const maxAgent = Math.max(0.000001, ...byAgent.map((a) => a.total))
  const daily = data?.daily ?? []
  const maxDay = Math.max(0.000001, ...daily.map((d) => d.usd))
  const today = new Date().toISOString().slice(0, 10)
  const tok = (data?.tokens?.in ?? 0) + (data?.tokens?.out ?? 0)
  const tasks = stream.tasks
  const rangeLabel = range === "today" ? "Today's" : range === "7d" ? "7-day" : "30-day"
  return (
    <>
      <TopBar
        title="Cost"
        right={<span className="font-mono text-[11.5px] text-neutral-500">source: {data?.source === "demo" ? "demo backend" : "Langfuse metrics"} · sum(totalCost) · llm-turn layer · cached 30s</span>}
      >
        <div data-testid="range" className="inline-flex rounded-[8px] border border-neutral-800 bg-surface p-[3px]">
          {RANGES.map((r) => (
            <button type="button" key={r.key} data-testid={`range-${r.key}`} aria-pressed={range === r.key} onClick={() => setRange(r.key)} className={cn("rounded-[6px] px-[12px] py-[4px] text-[12.5px]", range === r.key ? "bg-accent-800 text-accent-100" : "text-neutral-300 hover:text-neutral-100")}>
              {r.label}
            </button>
          ))}
        </div>
      </TopBar>
      <div className="flex min-h-0 flex-1 flex-col overflow-y-auto">
        <div data-testid="kpis" className="flex border-b border-neutral-800">
          <Kpi testId="kpi-spend" label={`${rangeLabel} spend`} value={unavailable ? "—" : money(data!.total, 2)} />
          <Kpi testId="kpi-per-strip" label="Per completed strip" value={unavailable ? "—" : money(data!.per_completed_strip ?? null)} />
          <Kpi testId="kpi-retries" label="Spent on retries" value={unavailable ? "—" : String(Math.round((data!.retries_share ?? 0) * 100))} unit={unavailable ? undefined : "%"} tone="fail" />
          <Kpi testId="kpi-tokens" label="Tokens" value={unavailable ? "—" : fmtTokens(tok)} sub={unavailable ? undefined : `${fmtTokens(data!.tokens?.in)} in / ${fmtTokens(data!.tokens?.out)} out`} />
        </div>
        {unavailable && <div className="p-[16.8px]"><Empty>Cost unavailable — Langfuse is not configured or not reachable. Nothing here is estimated.</Empty></div>}
        <div className="flex min-h-0 flex-1">
          <main className="flex min-w-0 flex-1 flex-col gap-[22.4px] p-[16.8px]">
            <Section label="By agent · first pass vs. retries">
              <div data-testid="by-agent" className="flex flex-col gap-[8.4px]">
                {byAgent.map((a) => {
                  const retryHeavy = a.retries > a.first_pass
                  return (
                    <div key={a.agent} data-testid={`agent-bar-${a.agent}`} className="flex items-center gap-[11.2px]">
                      <span className={cn("w-[74px] text-[12.5px]", retryHeavy && "text-accent-200")}>{agentLabel(a.agent)}</span>
                      <div className="flex h-[12px] flex-1 gap-[2px]">
                        <span className="h-full rounded-[2px] bg-accent-500" style={{ width: `${(a.first_pass / maxAgent) * 100}%` }} />
                        <span className="h-full rounded-[2px] bg-fail-bar" style={{ width: `${(a.retries / maxAgent) * 100}%` }} />
                      </div>
                      <span className={cn("w-[56px] text-right font-mono text-[11.5px]", retryHeavy ? "text-text" : "text-neutral-400")}>{money(a.total, 2)}</span>
                    </div>
                  )
                })}
                {!byAgent.length && !unavailable && <span className="font-mono text-[11.5px] text-neutral-600">no attributed spend in this range</span>}
              </div>
              <div className="flex gap-[16.8px] text-[12px] text-neutral-400">
                <span className="flex items-center gap-[6px]"><span className="inline-block size-[10px] rounded-[2px] bg-accent-500" />first pass</span>
                <span className="flex items-center gap-[6px]"><span className="inline-block size-[10px] rounded-[2px] bg-fail-bar" />retries after a failed gate</span>
              </div>
            </Section>
            <Section label="Most expensive strips">
              <table data-testid="top-strips" className="w-full text-[12.5px]">
                <thead>
                  <tr className="text-left text-[10.5px] uppercase tracking-[0.1em] text-neutral-500">
                    <th className="py-[6px] pr-[11.2px] font-normal">Strip</th>
                    <th className="py-[6px] pr-[11.2px] font-normal">Goal</th>
                    <th className="py-[6px] pr-[11.2px] font-normal">Attempts</th>
                    <th className="py-[6px] pr-[11.2px] font-normal">Tokens</th>
                    <th className="py-[6px] font-normal">Cost</th>
                  </tr>
                </thead>
                <tbody>
                  {(data?.top_strips ?? []).map((s) => (
                    <tr key={s.task_id} className="border-t border-neutral-900">
                      <td className="py-[8px] pr-[11.2px] font-mono">
                        <Link to={tasks[s.task_id]?.state === "escalated" ? `/triage/${s.task_id}` : `/strips/${s.task_id}`} className={s.state === "escalated" ? "text-fail" : "text-neutral-300"}>{shortId(s.task_id)}</Link>
                      </td>
                      <td className="max-w-[360px] truncate py-[8px] pr-[11.2px]">{s.goal}</td>
                      <td className="py-[8px] pr-[11.2px] font-mono">{s.attempts}</td>
                      <td className="py-[8px] pr-[11.2px] font-mono text-neutral-400">{fmtTokens(s.tokens)}</td>
                      <td className="py-[8px] font-mono">{money(s.usd)}</td>
                    </tr>
                  ))}
                  {!data?.top_strips?.length && (
                    <tr><td colSpan={5} className="py-[8px] font-mono text-[11.5px] text-neutral-600">{unavailable ? "—" : "no strips in this range"}</td></tr>
                  )}
                </tbody>
              </table>
            </Section>
          </main>
          <aside className="flex w-[330px] shrink-0 flex-col gap-[22.4px] border-l border-neutral-800 p-[16.8px]">
            <Section label="Daily">
              <div data-testid="daily" className="flex h-[110px] items-end gap-[6px]">
                {daily.map((d) => {
                  const isToday = d.day === today
                  const peak = d.usd === maxDay && d.usd > 0
                  return <span key={d.day} title={`${d.day} ${money(d.usd)}`} className={cn("flex-1 rounded-t-[2px]", isToday ? "bg-accent-600" : peak ? "bg-neutral-700" : "bg-neutral-800")} style={{ height: `${Math.max(4, (d.usd / maxDay) * 100)}%` }} />
                })}
                {!daily.length && <span className="font-mono text-[11px] text-neutral-600">—</span>}
              </div>
              <div className="flex justify-between font-mono text-[11px] text-neutral-500">
                <span>{daily[0]?.day.slice(5) ?? ""}</span>
                <span>today {unavailable ? "—" : money(daily.find((d) => d.day === today)?.usd ?? 0, 2)}</span>
              </div>
            </Section>
            <Section label="By model">
              <ul data-testid="by-model" className="flex flex-col gap-[5.6px] font-mono text-[12px]">
                {(data?.by_model ?? []).map((m) => (
                  <li key={m.model} className="flex justify-between">
                    <span className="text-neutral-300">{m.model}</span>
                    <span>{money(m.usd, 2)}</span>
                  </li>
                ))}
                {!data?.by_model?.length && <li className="text-neutral-600">—</li>}
              </ul>
            </Section>
            <Card className="mt-auto p-[11.2px] text-[12px] leading-[1.5] text-neutral-300">
              Every figure is Langfuse's own cost data for project <span className="font-mono">asdlc</span> — there is no separate ledger — counted once, on the orchestrator's generations (the agent pods report the same calls again; those are excluded). Numbers move when a trace closes, not per token.
            </Card>
          </aside>
        </div>
      </div>
    </>
  )
}
