// The board's only live input: one EventSource on /api/events.
//   snapshot  → replace every task        task → upsert one task        status → a status line for one task
// The browser reconnects by itself (sending Last-Event-ID, which the server replays); when it gives up
// (readyState CLOSED) we open a fresh stream with exponential backoff (1 s → 30 s).
import { useEffect, useReducer } from "react"
import type { AuditEvent, StatusLine, Task } from "./types"

export type Connection = "connecting" | "live" | "reconnecting" | "offline"

export interface StreamState {
  tasks: Record<string, Task>
  statuses: Record<string, StatusLine>
  lastStatus: StatusLine | null
  /** the last ~60 status lines across strips — the fleet's status stream */
  statusLog: StatusLine[]
  /** audit events that arrived live (newest first, capped) */
  events: AuditEvent[]
  connection: Connection
  reconnects: number
  lastEventId: number
  snapshots: number
}

type Action =
  | { type: "snapshot"; tasks: Task[]; recent: StatusLine[]; id: number }
  | { type: "task"; task: Task; id: number }
  | { type: "status"; status: StatusLine }
  | { type: "event"; event: AuditEvent; id: number }
  | { type: "connection"; connection: Connection }

const initial: StreamState = {
  tasks: {},
  statuses: {},
  lastStatus: null,
  statusLog: [],
  events: [],
  connection: "connecting",
  reconnects: 0,
  lastEventId: 0,
  snapshots: 0,
}
const LOG_MAX = 60
const EVENTS_MAX = 200

function reduce(state: StreamState, action: Action): StreamState {
  switch (action.type) {
    case "snapshot": {
      const tasks: Record<string, Task> = {}
      for (const t of action.tasks) tasks[t.id] = t
      const known = new Set(state.statusLog.map((l) => l.id))
      const merged = [...state.statusLog, ...action.recent.filter((l) => !known.has(l.id))].sort((a, b) => a.id - b.id).slice(-LOG_MAX)
      const statuses = { ...state.statuses }
      for (const l of action.recent) if (!statuses[l.task_id] || statuses[l.task_id].id < l.id) statuses[l.task_id] = l
      return {
        ...state,
        tasks,
        statuses,
        statusLog: merged,
        lastStatus: merged.at(-1) ?? state.lastStatus,
        lastEventId: Math.max(state.lastEventId, action.id),
        snapshots: state.snapshots + 1,
      }
    }
    case "task":
      return { ...state, tasks: { ...state.tasks, [action.task.id]: action.task }, lastEventId: Math.max(state.lastEventId, action.id) }
    case "status":
      if (state.statusLog.some((l) => l.id === action.status.id)) return state
      return {
        ...state,
        statuses: { ...state.statuses, [action.status.task_id]: action.status },
        lastStatus: action.status,
        statusLog: [...state.statusLog, action.status].slice(-LOG_MAX),
        lastEventId: Math.max(state.lastEventId, action.status.id),
      }
    case "event":
      if (action.event.id != null && state.events.some((e) => e.id === action.event.id)) return state
      return { ...state, events: [action.event, ...state.events].slice(0, EVENTS_MAX), lastEventId: Math.max(state.lastEventId, action.id) }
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
        const body = JSON.parse(ev.data) as { tasks: Task[]; recent?: StatusLine[] }
        dispatch({ type: "snapshot", tasks: body.tasks, recent: body.recent ?? [], id: lastId })
      })
      es.addEventListener("event", (e) => {
        const ev = e as MessageEvent<string>
        lastId = Number(ev.lastEventId) || lastId
        dispatch({ type: "event", event: (JSON.parse(ev.data) as { event: AuditEvent }).event, id: lastId })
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
