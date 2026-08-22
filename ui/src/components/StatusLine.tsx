import { shortId } from "@/lib/model"
import type { StatusLine as Line } from "@/lib/types"

export function StatusLine({ status }: { status: Line | null }) {
  return (
    <p data-testid="status-line" data-task={status?.task_id ?? ""} className="min-w-0 flex-1 truncate font-mono text-sm" aria-live="polite">
      {status ? (
        <span key={status.id} className="status-in inline-block">
          <span className="text-muted-foreground">{shortId(status.task_id)} · </span>
          {status.text}
        </span>
      ) : (
        <span className="text-muted-foreground">waiting for the first status line…</span>
      )}
    </p>
  )
}
