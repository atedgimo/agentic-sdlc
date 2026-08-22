import { shortId } from "@/lib/model"
import type { StatusLine as Line } from "@/lib/types"

export function StatusLine({ status, fallback }: { status: Line | null; fallback?: { taskId: string; text: string } | null }) {
  return (
    <p data-testid="status-line" data-task={status?.task_id ?? fallback?.taskId ?? ""} className="min-w-0 flex-1 truncate font-mono text-sm" aria-live="polite">
      {status ? (
        <span key={status.id} className="status-in inline-block">
          <span className="text-muted-foreground">{shortId(status.task_id)} · </span>
          {status.text}
        </span>
      ) : fallback ? (
        <span className="text-muted-foreground">
          {shortId(fallback.taskId)} · {fallback.text}
        </span>
      ) : (
        <span className="text-muted-foreground">nothing on the board yet</span>
      )}
    </p>
  )
}
