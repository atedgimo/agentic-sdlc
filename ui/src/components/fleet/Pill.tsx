import { cn } from "@/lib/utils"
import type { Pill as PillT, PillState } from "@/lib/model"

const STYLE: Record<PillState, string> = {
  passed: "bg-neutral-800 text-neutral-300",
  running: "bg-accent-700 text-accent-100",
  loop: "border border-dashed border-accent-600 text-accent-300",
  awaiting: "border border-accent-500 text-accent-200",
  failed: "bg-fail-fill text-fail-on",
  queued: "border border-neutral-800 text-neutral-600",
  na: "border border-neutral-900 text-neutral-700",
}

export function Pill({ pill }: { pill: PillT }) {
  return (
    <span data-testid={`pill-${pill.key}`} data-state={pill.state} className={cn("inline-flex flex-none items-center rounded-[3px] px-[6px] py-[3px] font-mono text-[10.5px] whitespace-nowrap", STYLE[pill.state])}>
      {pill.label}
    </span>
  )
}
