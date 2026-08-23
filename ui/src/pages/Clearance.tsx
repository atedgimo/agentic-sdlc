import { useEffect, useState } from "react"
import { Link, useNavigate, useParams } from "react-router"
import { ArtifactPane } from "@/components/gate/ArtifactPane"
import { DecisionPane } from "@/components/gate/DecisionPane"
import { GitLinks } from "@/components/GitLinks"
import { TraceLink } from "@/components/TraceLink"
import { Empty, LinkBtn } from "@/components/shell/Primitives"
import { TopBar } from "@/components/shell/TopBar"
import { getCostStrips } from "@/lib/api"
import { ago, isToolPause, shortId, taskTitle, toolVerb, traceUrlOf } from "@/lib/model"
import { useApp } from "@/lib/store"

/** The approval gate: the artifact, the gate that let it through, and your decision. Without an id: the queue. */
export function Clearance() {
  const { id } = useParams()
  const { stream, tasks, config } = useApp()
  const navigate = useNavigate()
  const [costs, setCosts] = useState<Record<string, { usd: number }>>({})
  useEffect(() => {
    getCostStrips("30d").then((c) => setCosts(c.strips)).catch(() => undefined)
  }, [id])
  const waiting = tasks.filter((t) => t.state === "awaiting_approval" || t.state === "escalated")
  const task = id ? (stream.tasks[id] ?? null) : null

  // after a decision the strip moves on: follow it to the fleet unless it paused again
  useEffect(() => {
    if (task && task.state !== "awaiting_approval" && task.state !== "escalated") navigate("/", { replace: true })
    if (task?.state === "escalated") navigate(`/triage/${task.id}`, { replace: true })
  }, [task?.state, task?.id])

  if (!id) {
    return (
      <>
        <TopBar title="Clearance" />
        <main className="flex flex-col gap-[8.4px] p-[16.8px]">
          {waiting.length === 0 && <Empty>Nothing waits for you. Strips that pause or escalate show up here.</Empty>}
          {waiting.map((t) => (
            <Link key={t.id} to={t.state === "escalated" ? `/triage/${t.id}` : `/clearance/${t.id}`} data-testid={`queue-${t.id}`} className="flex items-center gap-[11.2px] rounded-[8px] border border-neutral-800 bg-surface px-[11.2px] py-[8.4px] hover:border-accent-700">
              <span className={`font-mono text-[12px] ${t.state === "escalated" ? "text-fail" : "text-accent-200"}`}>{shortId(t.id)}</span>
              <span className="text-[13px] font-medium">{taskTitle(t)}</span>
              <span className="ml-auto font-mono text-[11px] text-neutral-500">
                {t.state === "escalated" ? "escalated" : isToolPause(t) ? `asks to ${toolVerb(t.pending?.tool)}` : `on hold · after ${t.pending?.step}`} · {ago(t.pending?.since ?? t.updated_at)}
              </span>
            </Link>
          ))}
        </main>
      </>
    )
  }
  if (!task) {
    return (
      <>
        <TopBar title="Clearance" crumb={{ to: "/clearance", label: "Clearance" }} />
        <main className="p-[16.8px]"><Empty>Strip {id} is not on the board{stream.snapshots ? "." : " — waiting for the stream…"}</Empty></main>
      </>
    )
  }
  const pending = task.pending
  const attempt = pending ? task.attempts.find((a) => a.n === pending.attempt_n) : task.attempts.at(-1)
  const stripUsd = task.trace_id ? costs[task.trace_id]?.usd : undefined
  const kind = pending?.artifact_kind
  const defaultTab = kind === "spec" || kind === "adr" || kind === "plan" ? kind : "evidence"
  const pill = isToolPause(task) ? `asks to ${toolVerb(pending?.tool)} · ${ago(pending?.since)}` : `on hold · after ${pending?.step} · ${ago(pending?.since)}`
  return (
    <>
      <TopBar
        title={<span className="flex items-center gap-[8px]"><span className="font-mono text-[12.5px] text-accent-200">{shortId(task.id)}</span>{taskTitle(task)}</span>}
        crumb={{ to: "/clearance", label: "Clearance" }}
        right={<><GitLinks task={task} /><TraceLink url={traceUrlOf(attempt ?? null, task, config?.langfuse_public_url, config?.langfuse_project)} testId="trace-link" /><LinkBtn to={`/strips/${task.id}`} kind="ghost">Strip view</LinkBtn></>}
      >
        <span data-testid="hold-pill" className="rounded-[99px] border border-accent-600 px-[8px] py-[3px] font-mono text-[11px] text-accent-200">{pill}</span>
      </TopBar>
      <div className="flex min-h-0 flex-1">
        <ArtifactPane task={task} attempt={attempt} stripUsd={stripUsd} defaultTab={defaultTab} />
        <DecisionPane task={task} attempt={attempt} pipelines={config?.pipelines} />
      </div>
    </>
  )
}
