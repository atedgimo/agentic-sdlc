import { useNavigate } from "react-router"
import { Pill } from "./Pill"
import { Empty } from "@/components/shell/Primitives"
import { liveDetail, money, pills, shortId, STATE_WORD, taskTitle } from "@/lib/model"
import type { StatusLine, StepDef, Task } from "@/lib/types"
import { cn } from "@/lib/utils"

const GRID = "grid grid-cols-[78px_minmax(0,1fr)_360px_92px_76px] items-center gap-[11.2px]"

export function routeFor(t: Task): string {
  if (t.state === "awaiting_approval") return `/clearance/${t.id}`
  if (t.state === "escalated") return `/triage/${t.id}`
  return `/strips/${t.id}`
}

function rowClass(t: Task): string {
  switch (t.state) {
    case "running":
    case "queued":
      return "border-accent-700 bg-accent-900 row-running"
    case "awaiting_approval":
      return "border-accent-700 bg-surface"
    case "escalated":
      return "border-fail-border bg-surface"
    default:
      return "border-neutral-800"
  }
}

function idClass(t: Task): string {
  if (t.state === "escalated" || t.state === "failed") return "text-fail"
  if (t.state === "running" || t.state === "queued" || t.state === "awaiting_approval") return "text-accent-200"
  return "text-neutral-500"
}

export function FleetRows({ tasks, statuses, pipelines, costs }: { tasks: Task[]; statuses: Record<string, StatusLine>; pipelines?: Record<string, StepDef[]>; costs: Record<string, { usd: number }> }) {
  const navigate = useNavigate()
  return (
    <section aria-label="Strips" className="flex min-h-0 flex-1 flex-col gap-[8.4px] overflow-y-auto px-[16.8px] py-[16.8px]">
      <div className={cn(GRID, "px-[8.4px] text-[10.5px] uppercase tracking-[0.1em] text-neutral-500")}>
        <span>Strip</span>
        <span>Goal</span>
        <span>Bays · pdm → architect → lead → coder ⟲ testing</span>
        <span>State</span>
        <span>Cost</span>
      </div>
      {tasks.length === 0 && <Empty>Nothing on the board. File a request to start a strip.</Empty>}
      {tasks.map((t) => {
        const cost = t.trace_id ? costs[t.trace_id]?.usd : undefined
        return (
          <button
            type="button"
            key={t.id}
            data-testid={`row-${t.id}`}
            data-state={t.state}
            onClick={() => navigate(routeFor(t))}
            className={cn(GRID, "rounded-[8px] border px-[8.4px] py-[11.2px] text-left hover:border-neutral-700", rowClass(t))}
          >
            <span className={cn("font-mono text-[12px]", idClass(t))}>{shortId(t.id)}</span>
            <span className="min-w-0">
              <span className="block truncate text-[13px] font-medium">{taskTitle(t)}</span>
              <span className="mt-[3px] block truncate font-mono text-[11px] text-neutral-500">
                <span data-testid="row-git">{t.branch ?? t.spec.project}{t.pr_number ? ` · PR #${t.pr_number}` : ""}</span> · {t.cursor.pipeline} · {liveDetail(t, statuses[t.id])}
              </span>
            </span>
            <span className="flex gap-[5px] overflow-hidden">
              {pills(t, pipelines).map((p) => (
                <Pill key={p.key} pill={p} />
              ))}
            </span>
            <span className={cn("font-mono text-[11.5px]", t.state === "escalated" && "text-fail")}>{STATE_WORD[t.state]}</span>
            <span className="font-mono text-[11.5px] text-neutral-500">{cost == null ? "—" : money(cost)}</span>
          </button>
        )
      })}
    </section>
  )
}
