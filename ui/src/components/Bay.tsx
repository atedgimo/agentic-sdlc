import { cn } from "@/lib/utils"
import type { Stage, StageState } from "@/lib/model"
import { TraceLink } from "./TraceLink"

const FILL: Record<StageState, string> = {
  na: "bg-board text-muted-foreground",
  idle: "bg-strip-idle",
  running: "bg-strip-running bay-running",
  passed: "bg-strip-passed",
  failed: "bg-strip-failed",
  awaiting: "bg-strip-clearance",
  escalated: "bg-strip-failed",
  cancelled: "bg-strip-idle text-muted-foreground",
}

const WORD: Record<StageState, string> = {
  na: "—",
  idle: "idle",
  running: "working",
  passed: "passed",
  failed: "failed",
  awaiting: "hold",
  escalated: "escalated",
  cancelled: "stopped",
}

export function Bay({ stage, first = false }: { stage: Stage; first?: boolean }) {
  const gate = stage.last?.gate
  const n = stage.attempts.length
  return (
    <div
      data-testid={`bay-${stage.key}`}
      data-state={stage.state}
      className={cn("relative flex min-h-40 min-w-0 flex-col gap-2 overflow-hidden p-3", !first && "border-l-2 border-rule", FILL[stage.state])}
    >
      <div className="flex items-baseline justify-between gap-2">
        <span className="font-display text-sm font-semibold uppercase tracking-[0.18em]">{stage.label}</span>
        <span className="font-mono text-[11px] text-muted-foreground">{stage.step}</span>
      </div>
      <div className="font-mono text-[26px] leading-none" aria-live={stage.state === "running" ? "polite" : undefined}>
        {WORD[stage.state]}
      </div>
      <div className="font-mono text-xs text-muted-foreground">
        {gate ? (
          <span data-testid={`gate-${stage.key}`}>
            {gate.name} {gate.passed ? "✔" : "✖"}
          </span>
        ) : stage.state === "running" ? (
          "…"
        ) : (
          " "
        )}
      </div>
      <div className="mt-auto flex items-end justify-between gap-2 whitespace-nowrap font-mono text-xs">
        <span className="min-w-0 truncate">
          {n ? `${n} att.` : ""}
          {stage.itemLabel ? ` · ${stage.itemLabel}` : ""}
        </span>
        <TraceLink url={stage.traceUrl} testId={`trace-link-${stage.key}`} className="whitespace-nowrap" />
      </div>
    </div>
  )
}
