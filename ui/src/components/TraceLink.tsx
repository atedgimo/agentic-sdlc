// "View trace" → Langfuse. The board never rebuilds a log viewer; the trace is the log.
export function TraceLink({ url, testId, className = "" }: { url: string | null; testId?: string; className?: string }) {
  if (!url) {
    return (
      <span data-testid={testId} data-empty="true" className={`font-mono text-xs text-muted-foreground ${className}`} title="No trace for this bay yet">
        no trace
      </span>
    )
  }
  return (
    <a
      data-testid={testId}
      href={url}
      target="_blank"
      rel="noreferrer"
      className={`whitespace-nowrap font-mono text-xs text-signal underline decoration-1 underline-offset-2 hover:decoration-2 ${className}`}
    >
      View trace ↗
    </a>
  )
}
