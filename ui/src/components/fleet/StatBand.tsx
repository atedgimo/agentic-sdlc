import { useEffect, useState } from "react"
import { Stat } from "@/components/shell/Primitives"
import { getStats } from "@/lib/api"
import { useApp } from "@/lib/store"
import type { Stats } from "@/lib/types"

/** Aggregates come from the server (/stats); the live stream only nudges a refetch. */
export function useStats(): Stats | null {
  const { stream } = useApp()
  const [stats, setStats] = useState<Stats | null>(null)
  useEffect(() => {
    let alive = true
    getStats().then((s) => alive && setStats(s)).catch(() => alive && setStats(null))
    return () => {
      alive = false
    }
  }, [stream.lastEventId])
  return stats
}

export function StatBand() {
  const s = useStats()
  const rate = s?.gate_pass_rate == null ? "—" : Math.round(s.gate_pass_rate * 100)
  return (
    <div data-testid="stat-band" className="flex gap-[16.8px] px-[16.8px] pt-[16.8px]">
      <Stat testId="stat-in-flight" label="In flight" value={s?.in_flight ?? "—"} />
      <Stat testId="stat-awaiting" label="Awaiting you" value={s?.awaiting_you ?? "—"} tone="accent" />
      <Stat testId="stat-escalated" label="Escalated" value={s?.escalated ?? "—"} tone={s?.escalated ? "fail" : undefined} />
      <Stat testId="stat-done" label="Done today" value={s?.done_today ?? "—"} />
      <Stat testId="stat-gate" label="Gate pass rate" value={rate} unit={s?.gate_pass_rate == null ? undefined : "%"} />
    </div>
  )
}
