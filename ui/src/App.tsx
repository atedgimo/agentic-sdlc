import { useEffect, useMemo, useState } from "react"
import { Board } from "@/components/Board"
import { ClearanceRail } from "@/components/ClearanceRail"
import { CostTicker } from "@/components/CostTicker"
import { NewStrip } from "@/components/NewStrip"
import { StatusLine } from "@/components/StatusLine"
import { StripDetail } from "@/components/StripDetail"
import { StripList } from "@/components/StripList"
import { getConfig } from "@/lib/api"
import { fallbackStatus, isActive } from "@/lib/model"
import { useEventStream, type Connection } from "@/lib/sse"
import type { Config } from "@/lib/types"

const CONN: Record<Connection, { word: string; dot: string }> = {
  connecting: { word: "connecting", dot: "bg-muted-foreground" },
  live: { word: "live", dot: "bg-signal live-dot" },
  reconnecting: { word: "reconnecting", dot: "bg-strip-running" },
  offline: { word: "offline", dot: "bg-destructive" },
}

export default function App() {
  const stream = useEventStream()
  const [config, setConfig] = useState<Config | null>(null)
  const [selectedId, setSelectedId] = useState<string | null>(null)

  useEffect(() => {
    getConfig().then(setConfig).catch(() => setConfig(null))
  }, [])

  const tasks = useMemo(
    () => Object.values(stream.tasks).sort((a, b) => (a.created_at < b.created_at ? 1 : a.created_at > b.created_at ? -1 : 0)),
    [stream.tasks],
  )

  // default selection (only while nothing is selected): the most recent strip that still needs something,
  // else the newest. A strip just filed from the form stays selected even before its first SSE event lands.
  useEffect(() => {
    if (selectedId !== null) return
    const pick = tasks.find(isActive) ?? tasks[0]
    if (pick) setSelectedId(pick.id)
  }, [tasks, selectedId])

  const selected = selectedId ? stream.tasks[selectedId] ?? null : null
  const conn = CONN[stream.connection]

  return (
    <div className="grid h-screen grid-rows-[auto_1fr] overflow-hidden">
      <header className="flex items-center gap-4 border-b-[3px] border-rule px-4 py-2">
        <h1 className="shrink-0 font-display text-base font-semibold uppercase tracking-[0.22em]">ASDLC strip board</h1>
        <span
          data-testid="conn-badge"
          data-state={stream.connection}
          data-reconnects={stream.reconnects}
          className="flex shrink-0 items-center gap-1.5 border border-rule px-2 py-0.5 font-mono text-xs"
          title={`SSE ${stream.connection} · last event #${stream.lastEventId} · reconnected ${stream.reconnects}×`}
        >
          <span className={`inline-block size-2 rounded-full ${conn.dot}`} aria-hidden="true" />
          {conn.word}
        </span>
        <StatusLine status={stream.lastStatus} fallback={selected ? { taskId: selected.id, text: fallbackStatus(selected, config?.pipelines) } : null} />
        <CostTicker />
      </header>

      <main className="grid min-h-0 grid-cols-[minmax(0,1fr)_24rem]">
        <div className="flex min-h-0 flex-col gap-3 overflow-y-auto px-4 pb-4">
          <Board task={selected} pipelines={config?.pipelines} publicUrl={config?.langfuse_public_url} project={config?.langfuse_project} />
          <StripList tasks={tasks} selectedId={selectedId} onSelect={setSelectedId} statuses={stream.statuses} pipelines={config?.pipelines} />
          <NewStrip onCreated={setSelectedId} />
          <StripDetail task={selected} publicUrl={config?.langfuse_public_url} project={config?.langfuse_project} />
        </div>
        <ClearanceRail task={selected} others={tasks.filter((t) => t.id !== selectedId)} onSelect={setSelectedId} />
      </main>
    </div>
  )
}
