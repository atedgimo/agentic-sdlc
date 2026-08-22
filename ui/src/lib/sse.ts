// The board's only live input: one EventSource on /api/events.
//   snapshot  → replace every task        task → upsert one task        status → a status line for one task
// The browser reconnects by itself (sending Last-Event-ID, which the server replays); when it gives up
// (readyState CLOSED) we open a fresh stream with exponential backoff (1 s → 30 s).
import { useEffect, useReducer } from "react"
import type { StatusLine, Task } from "./types"

export type Connection = "connecting" | "live" | "reconnecting" | "offline"

export interface StreamState {
  tasks: Record<string, Task>
  statuses: Record<string, StatusLine>
  lastStatus: StatusLine | null
  connection: Connection
  reconnects: number
  lastEventId: number
  snapshots: number
}

type Action =
  | { type: "snapshot"; tasks: Task[]; id: number }
  | { type: "task"; task: Task; id: number }
  | { type: "status"; status: StatusLine }
  | { type: "connection"; connection: Connection }

const initial: StreamState = { tasks: {}, statuses: {}, lastStatus: null, connection: "connecting", reconnects: 0, lastEventId: 0, snapshots: 0 }

function reduce(state: StreamState, action: Action): StreamState {
  switch (action.type) {
    case "snapshot": {
      const tasks: Record<string, Task> = {}
      for (const t of action.tasks) tasks[t.id] = t
      return { ...state, tasks, lastEventId: Math.max(state.lastEventId, action.id), snapshots: state.snapshots + 1 }
    }
    case "task":
      return { ...state, tasks: { ...state.tasks, [action.task.id]: action.task }, lastEventId: Math.max(state.lastEventId, action.id) }
    case "status":
      return {
        ...state,
        statuses: { ...state.statuses, [action.status.task_id]: action.status },
        lastStatus: action.status,
        lastEventId: Math.max(state.lastEventId, action.status.id),
      }
    case "connection": {
      if (action.connection === state.connection) return state
      const reconnects = action.connection === "live" && state.connection !== "connecting" ? state.reconnects + 1 : state.reconnects
      return { ...state, connection: action.connection, reconnects }
    }
  }
}

export const BACKOFF_MAX_MS = 30_000

export function backoffMs(failures: number): number {
  return Math.min(BACKOFF_MAX_MS, 1000 * 2 ** Math.max(0, failures - 1))
}

export function useEventStream(url = "/api/events"): StreamState {
  const [state, dispatch] = useReducer(reduce, initial)

  useEffect(() => {
    let es: EventSource | null = null
    let timer: number | undefined
    let failures = 0
    let stopped = false
    let lastId = 0

    const open = () => {
      if (stopped) return
      const target = lastId ? `${url}?lastEventId=${lastId}` : url
      es = new EventSource(target)
      es.onopen = () => {
        failures = 0
        dispatch({ type: "connection", connection: "live" })
      }
      es.addEventListener("snapshot", (e) => {
        const ev = e as MessageEvent<string>
        lastId = Number(ev.lastEventId) || lastId
        dispatch({ type: "snapshot", tasks: (JSON.parse(ev.data) as { tasks: Task[] }).tasks, id: lastId })
      })
      es.addEventListener("task", (e) => {
        const ev = e as MessageEvent<string>
        lastId = Number(ev.lastEventId) || lastId
        dispatch({ type: "task", task: (JSON.parse(ev.data) as { task: Task }).task, id: lastId })
      })
      es.addEventListener("status", (e) => {
        const ev = e as MessageEvent<string>
        lastId = Number(ev.lastEventId) || lastId
        dispatch({ type: "status", status: JSON.parse(ev.data) as StatusLine })
      })
      es.onerror = () => {
        if (stopped || !es) return
        if (es.readyState === EventSource.CLOSED) {
          es.close()
          es = null
          failures += 1
          dispatch({ type: "connection", connection: failures > 3 ? "offline" : "reconnecting" })
          timer = window.setTimeout(open, backoffMs(failures))
        } else {
          dispatch({ type: "connection", connection: "reconnecting" })
        }
      }
    }
    open()
    return () => {
      stopped = true
      window.clearTimeout(timer)
      es?.close()
    }
  }, [url])

  return state
}
