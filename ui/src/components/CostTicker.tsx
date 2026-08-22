// "$X.XX today" from Langfuse's own cost metric (via the orchestrator's /cost, cached 30 s there too).
import { useEffect, useState } from "react"
import { getCost, localMidnightIso } from "@/lib/api"

export function CostTicker() {
  const [cost, setCost] = useState<{ usd: number | null; source: string } | null>(null)
  useEffect(() => {
    let alive = true
    const tick = () =>
      getCost(localMidnightIso())
        .then((c) => alive && setCost({ usd: c.usd, source: c.source }))
        .catch(() => alive && setCost({ usd: null, source: "unavailable" }))
    tick()
    const id = window.setInterval(tick, 30_000)
    return () => {
      alive = false
      window.clearInterval(id)
    }
  }, [])
  const title =
    cost?.source === "langfuse" ? "Sum of model cost tracked by Langfuse since local midnight" : cost?.source === "demo" ? "Demo backend: fixed value" : "Cost unavailable — Langfuse is not configured or not reachable"
  return (
    <span data-testid="cost-ticker" data-source={cost?.source ?? "loading"} title={title} className="shrink-0 font-mono text-sm tabular-nums">
      {cost === null ? "$—" : cost.usd === null ? "cost n/a" : cost.usd > 0 && cost.usd < 0.005 ? "<$0.01 today" : `$${cost.usd.toFixed(2)} today`}
    </span>
  )
}
