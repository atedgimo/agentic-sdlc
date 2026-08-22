import { useEffect, useState } from "react"
import { FleetRail } from "@/components/fleet/FleetRail"
import { FleetRows } from "@/components/fleet/FleetRows"
import { StatBand } from "@/components/fleet/StatBand"
import { LinkBtn } from "@/components/shell/Primitives"
import { Ticker } from "@/components/shell/Ticker"
import { TopBar } from "@/components/shell/TopBar"
import { getCostStrips } from "@/lib/api"
import { shortId } from "@/lib/model"
import { useApp } from "@/lib/store"

export function Fleet() {
  const { stream, tasks, config } = useApp()
  const [costs, setCosts] = useState<Record<string, { usd: number }>>({})
  useEffect(() => {
    let alive = true
    const tick = () => getCostStrips("30d").then((c) => alive && setCosts(c.strips)).catch(() => undefined)
    tick()
    const id = window.setInterval(tick, 30_000)
    return () => {
      alive = false
      window.clearInterval(id)
    }
  }, [])
  const last = stream.lastStatus
  return (
    <>
      <TopBar title="Fleet" right={<><Ticker /><LinkBtn to="/file" kind="primary" testId="new-strip">File a request</LinkBtn></>}>
        <span data-testid="status-line" data-task={last?.task_id ?? ""} className="min-w-0 flex-1 truncate font-mono text-[11.5px] text-neutral-400">
          {last ? (
            <span key={last.id} className="status-in inline-block">
              {shortId(last.task_id)} · {last.text}
            </span>
          ) : (
            "nothing on the board yet"
          )}
        </span>
      </TopBar>
      <div className="flex min-h-0 flex-1">
        <main className="flex min-w-0 flex-1 flex-col">
          <StatBand />
          <FleetRows tasks={tasks} statuses={stream.statuses} pipelines={config?.pipelines} costs={costs} />
        </main>
        <FleetRail tasks={tasks} log={stream.statusLog} pipelines={config?.pipelines} />
      </div>
    </>
  )
}
