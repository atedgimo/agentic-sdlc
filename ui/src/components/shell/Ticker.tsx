import { useApp } from "@/lib/store"

export function Ticker() {
  const { cost } = useApp()
  const title =
    cost?.source === "langfuse"
      ? "Langfuse's cost for the orchestrator's own generations since local midnight (one instrumentation layer)"
      : cost?.source === "demo"
        ? "Demo backend: a fixed value"
        : "Cost unavailable — Langfuse is not configured or not reachable"
  const text = cost === null ? "$—" : cost.usd === null ? "cost n/a" : cost.usd > 0 && cost.usd < 0.005 ? "<$0.01 today" : `$${cost.usd.toFixed(2)} today`
  return (
    <span data-testid="cost-ticker" data-source={cost?.source ?? "loading"} title={title} className="shrink-0 font-mono text-[12px] text-neutral-300 tabular-nums">
      {text}
    </span>
  )
}
