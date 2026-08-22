import { useApp } from "@/lib/store"
import type { Connection } from "@/lib/sse"

const CONN: Record<Connection, { word: string; dot: string }> = {
  connecting: { word: "connecting", dot: "bg-neutral-500" },
  live: { word: "live", dot: "bg-accent live-dot" },
  reconnecting: { word: "reconnecting", dot: "bg-accent-500" },
  offline: { word: "offline", dot: "bg-fail" },
}

export function LiveBadge() {
  const { stream } = useApp()
  const c = CONN[stream.connection]
  return (
    <span
      data-testid="conn-badge"
      data-state={stream.connection}
      data-reconnects={stream.reconnects}
      className="flex shrink-0 items-center gap-[5.6px] rounded-[99px] border border-accent-700 px-[8.4px] py-[2.8px] font-mono text-[11px] text-accent-200"
      title={`SSE ${stream.connection} · last event #${stream.lastEventId} · reconnected ${stream.reconnects}×`}
    >
      <span className={`inline-block size-[6px] rounded-full ${c.dot}`} aria-hidden="true" />
      {c.word}
    </span>
  )
}
