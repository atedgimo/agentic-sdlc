// One place for the live stream, the config and the cost ticker value — every screen reads from here.
import { createContext, useContext, useEffect, useMemo, useState, type ReactNode } from "react"
import { getConfig, getCost, localMidnightIso } from "./api"
import { useEventStream, type StreamState } from "./sse"
import type { Config, Task } from "./types"

export interface App {
  stream: StreamState
  tasks: Task[]
  config: Config | null
  cost: { usd: number | null; source: string } | null
}

const Ctx = createContext<App | null>(null)

export function AppProvider({ children }: { children: ReactNode }) {
  const stream = useEventStream()
  const [config, setConfig] = useState<Config | null>(null)
  const [cost, setCost] = useState<App["cost"]>(null)

  useEffect(() => {
    getConfig().then(setConfig).catch(() => setConfig(null))
  }, [])

  useEffect(() => {
    let alive = true
    const tick = () =>
      getCost(localMidnightIso())
        .then((c) => alive && setCost({ usd: c.usd, source: c.source }))
        .catch(() => alive && setCost({ usd: null, source: "unavailable" }))
    tick()
    const id = window.setInterval(tick, 30_000)
    return () => {
      alive = false
      window.clearInterval(id)
    }
  }, [])

  const tasks = useMemo(
    () => Object.values(stream.tasks).sort((a, b) => (a.created_at < b.created_at ? 1 : a.created_at > b.created_at ? -1 : 0)),
    [stream.tasks],
  )
  const value = useMemo(() => ({ stream, tasks, config, cost }), [stream, tasks, config, cost])
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>
}

export function useApp(): App {
  const v = useContext(Ctx)
  if (!v) throw new Error("useApp outside AppProvider")
  return v
}
