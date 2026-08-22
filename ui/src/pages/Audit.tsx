// Audit: one stream of everything that decided something — human or machine — read from the persisted event log.
import { useEffect, useMemo, useState } from "react"
import { TraceLink } from "@/components/TraceLink"
import { Btn } from "@/components/shell/Primitives"
import { TopBar } from "@/components/shell/TopBar"
import { auditExportUrl, getAudit } from "@/lib/api"
import { clock, shortId } from "@/lib/model"
import { useApp } from "@/lib/store"
import type { AuditEvent } from "@/lib/types"
import { cn } from "@/lib/utils"

const GROUPS: { key: string; label: string; kinds: string[]; tag: "accent" | "neutral" | "outline" }[] = [
  { key: "decisions", label: "decisions", kinds: ["approve", "changes", "cancel", "retry", "filed"], tag: "accent" },
  { key: "gates", label: "gates", kinds: ["gate"], tag: "neutral" },
  { key: "escalations", label: "escalations", kinds: ["escalate", "pause", "failed", "done"], tag: "neutral" },
  { key: "tools", label: "tool calls", kinds: ["tool", "resume"], tag: "outline" },
]
const CHIP: Record<string, string> = {
  tool: "bg-neutral-800 text-neutral-300", changes: "bg-neutral-800 text-neutral-300", filed: "bg-neutral-800 text-neutral-300", resume: "bg-neutral-800 text-neutral-300",
  done: "bg-neutral-800 text-neutral-300", cancel: "bg-neutral-800 text-neutral-300", retry: "bg-neutral-800 text-neutral-300",
  approve: "bg-accent-800 text-accent-100", pause: "bg-accent-700 text-accent-100",
  gate: "bg-neutral-800 text-neutral-300", escalate: "bg-fail-fill text-fail-on", failed: "bg-fail-fill text-fail-on", refused: "bg-fail-fill text-fail-on",
}
const GRID = "grid grid-cols-[74px_76px_92px_minmax(0,1fr)_120px] items-baseline gap-[11.2px] px-[5.6px] py-[8.4px]"

export function Audit() {
  const { stream } = useApp()
  const [active, setActive] = useState<Set<string>>(new Set(["decisions", "gates", "escalations"]))
  const [q, setQ] = useState("")
  const [rows, setRows] = useState<AuditEvent[]>([])
  const [nextBefore, setNextBefore] = useState<number | null>(null)
  const [loading, setLoading] = useState(false)
  const kinds = useMemo(() => GROUPS.filter((g) => active.has(g.key)).flatMap((g) => g.kinds), [active])
  const query = useMemo(() => ({ kinds, q: q.trim() || undefined, limit: 50 }), [kinds, q])

  useEffect(() => {
    let alive = true
    setLoading(true)
    getAudit(query)
      .then((r) => {
        if (!alive) return
        setRows(r.events)
        setNextBefore(r.next_before)
      })
      .catch(() => alive && setRows([]))
      .finally(() => alive && setLoading(false))
    return () => {
      alive = false
    }
  }, [query])

  // live rows arrive over SSE; keep the ones that match the current filters
  useEffect(() => {
    if (!stream.events.length) return
    setRows((cur) => {
      const known = new Set(cur.map((e) => e.id))
      const fresh = stream.events.filter((e) => !known.has(e.id) && (!kinds.length || kinds.includes(e.kind)) && (!q.trim() || `${e.text} ${e.actor} ${e.kind} ${e.task_id ?? ""}`.toLowerCase().includes(q.trim().toLowerCase())))
      return fresh.length ? [...fresh, ...cur] : cur
    })
  }, [stream.events, kinds, q])

  const loadEarlier = async () => {
    if (!nextBefore) return
    setLoading(true)
    try {
      const r = await getAudit({ ...query, before: nextBefore })
      setRows((cur) => [...cur, ...r.events])
      setNextBefore(r.next_before)
    } finally {
      setLoading(false)
    }
  }
  const toggle = (key: string) =>
    setActive((s) => {
      const n = new Set(s)
      if (n.has(key)) n.delete(key)
      else n.add(key)
      return n
    })
  const day = rows[0] ? new Date(rows[0].at) : new Date()
  const dayLabel = day.toLocaleDateString(undefined, { month: "short", day: "numeric" })
  return (
    <>
      <TopBar title="Audit" right={<><span className="font-mono text-[11.5px] text-neutral-500">{dayLabel} · {rows.length} events{nextBefore ? "+" : ""}</span><a data-testid="export" href={auditExportUrl(query)} className="rounded-[8px] px-[10px] py-[5px] text-[12px] text-accent-300 hover:bg-neutral-900">Export JSON</a></>}>
        <input data-testid="audit-search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="strip id, agent, tool…" className="h-[30px] w-[230px] rounded-[8px] border border-neutral-800 bg-surface px-[10px] font-mono text-[12px] outline-none placeholder:text-neutral-600 focus:border-accent-600" />
        <div className="flex gap-[5.6px]">
          {GROUPS.map((g) => {
            const on = active.has(g.key)
            return (
              <button type="button" key={g.key} data-testid={`filter-${g.key}`} aria-pressed={on} onClick={() => toggle(g.key)} className={cn("rounded-[3px] px-[8px] py-[4px] font-mono text-[11px]", on ? (g.tag === "accent" ? "bg-accent-800 text-accent-100" : "bg-neutral-800 text-neutral-200") : "border border-accent-600 text-accent-300")}>
                {g.label}
              </button>
            )
          })}
        </div>
      </TopBar>
      <div className="flex min-h-0 flex-1 flex-col overflow-y-auto px-[16.8px]">
        <div className={cn(GRID, "text-[10.5px] uppercase tracking-[0.1em] text-neutral-500")}>
          <span>Time</span><span>Strip</span><span>Actor</span><span>Event</span><span>Trace</span>
        </div>
        <ol data-testid="audit-rows">
          {rows.map((e) => {
            const you = e.actor === "you"
            return (
              <li key={e.id ?? `${e.at}-${e.text}`} data-testid="audit-row" data-kind={e.kind} className={cn(GRID, "border-b border-neutral-900", you && "rounded-[6px] bg-accent-900/60")}>
                <span className="font-mono text-[11.5px] text-neutral-500">{clock(e.at)}</span>
                <span className={cn("font-mono text-[11.5px]", e.kind === "escalate" || e.kind === "failed" ? "text-fail" : "text-neutral-300")}>{e.task_id ? shortId(e.task_id) : "—"}</span>
                <span className="font-mono text-[11.5px] text-neutral-500">{e.actor}</span>
                <span className="min-w-0 text-[12.5px]">
                  <span className={cn("mr-[8px] inline-block rounded-[3px] px-[6px] py-[2px] font-mono text-[11px]", CHIP[e.kind] ?? "bg-neutral-800 text-neutral-300")}>{e.kind}</span>
                  <span>{e.text}</span>
                </span>
                <span><TraceLink url={e.trace_url} /></span>
              </li>
            )
          })}
        </ol>
        {rows.length === 0 && !loading && <p className="py-[16.8px] font-mono text-[12px] text-neutral-500">No events in this range. Decisions, gates and escalations appear here as they happen.</p>}
        <footer className="mt-auto flex items-center justify-between py-[16.8px]">
          <span className="text-[12px] text-neutral-500">Every row is reconstructable from the task record — decisions, attempts and gate results are persisted; this page only reads them.</span>
          <Btn kind="secondary" data-testid="load-earlier" disabled={!nextBefore || loading} onClick={loadEarlier}>{loading ? "Loading…" : "Load earlier"}</Btn>
        </footer>
      </div>
    </>
  )
}
