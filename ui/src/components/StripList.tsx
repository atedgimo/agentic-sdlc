import { cn } from "@/lib/utils"
import { currentStep, isToolPause, shortId, STATE_WORD, taskTitle, toolVerb } from "@/lib/model"
import type { StatusLine, StepDef, Task, TaskState } from "@/lib/types"

const STRIP: Record<TaskState, string> = {
  queued: "bg-strip-idle",
  running: "bg-strip-running strip-running",
  awaiting_approval: "bg-strip-clearance",
  completed: "bg-strip-passed",
  failed: "bg-strip-failed",
  escalated: "bg-strip-failed",
  cancelled: "bg-strip-idle text-muted-foreground",
}

export function StripList({
  tasks,
  selectedId,
  onSelect,
  statuses,
  pipelines,
}: {
  tasks: Task[]
  selectedId: string | null
  onSelect: (id: string) => void
  statuses: Record<string, StatusLine>
  pipelines?: Record<string, StepDef[]>
}) {
  return (
    <section aria-label="Strips" data-testid="strip-list" className="flex shrink-0 flex-col">
      <h2 className="flex items-baseline gap-3 py-2 font-display text-xs font-semibold uppercase tracking-[0.2em]">
        Strips <span className="font-mono text-[11px] font-normal tracking-normal text-muted-foreground">{tasks.length} on the board</span>
      </h2>
      {tasks.length === 0 ? (
        <p data-testid="strips-empty" className="border-y border-rule/40 py-4 font-mono text-sm text-muted-foreground">
          Nothing on the board. File a feature request below to start a strip.
        </p>
      ) : (
        <ol className="border-t border-rule/40">
          {tasks.map((t) => {
            const step = currentStep(t, pipelines)
            const status = statuses[t.id]
            return (
              <li key={t.id}>
                <button
                  type="button"
                  data-testid={`strip-${t.id}`}
                  data-state={t.state}
                  aria-pressed={t.id === selectedId}
                  onClick={() => onSelect(t.id)}
                  className={cn(
                    "grid w-full grid-cols-[9.5rem_minmax(0,1fr)_6rem_5rem_8.5rem] items-center gap-3 border-b border-rule/40 px-3 py-2 text-left font-mono text-sm",
                    STRIP[t.state],
                    t.id === selectedId && "outline-2 -outline-offset-2 outline-ink",
                  )}
                >
                  <span className="whitespace-nowrap">
                    {shortId(t.id)}
                    <span className="text-muted-foreground"> · {t.cursor.pipeline}</span>
                  </span>
                  <span className="min-w-0">
                    <span className="block truncate font-sans">{taskTitle(t)}</span>
                    {status && <span className="block truncate text-[11px] text-muted-foreground">{status.text}</span>}
                  </span>
                  <span>{step ?? "—"}</span>
                  <span>{t.attempts.length} att.</span>
                  <span className="text-right font-display text-xs font-semibold uppercase tracking-[0.15em]">
                    {isToolPause(t) ? `hold · ${toolVerb(t.pending?.tool)}` : STATE_WORD[t.state]}
                  </span>
                </button>
              </li>
            )
          })}
        </ol>
      )}
    </section>
  )
}
