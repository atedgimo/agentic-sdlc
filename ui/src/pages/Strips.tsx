import { useEffect, useState } from "react"
import { useNavigate, useParams } from "react-router"
import { Board } from "@/components/Board"
import { ClearanceRail } from "@/components/ClearanceRail"
import { GitLinks } from "@/components/GitLinks"
import { StatusLine } from "@/components/StatusLine"
import { StripDetail } from "@/components/StripDetail"
import { StripList } from "@/components/StripList"
import { LinkBtn } from "@/components/shell/Primitives"
import { Ticker } from "@/components/shell/Ticker"
import { TopBar } from "@/components/shell/TopBar"
import { fallbackStatus, isActive } from "@/lib/model"
import { useApp } from "@/lib/store"

/** The step-7 board: one strip in full — bays, the holding pattern, the attempts table and the rail. */
export function Strips() {
  const { stream, tasks, config } = useApp()
  const { id } = useParams()
  const navigate = useNavigate()
  const [selectedId, setSelectedId] = useState<string | null>(id ?? null)

  useEffect(() => {
    if (id) setSelectedId(id)
  }, [id])
  useEffect(() => {
    if (selectedId !== null) return
    const pick = tasks.find(isActive) ?? tasks[0]
    if (pick) setSelectedId(pick.id)
  }, [tasks, selectedId])

  const selected = selectedId ? (stream.tasks[selectedId] ?? null) : null
  const select = (tid: string) => {
    setSelectedId(tid)
    navigate(`/strips/${tid}`, { replace: true })
  }

  return (
    <>
      <TopBar title="Strips" right={<>{selected && <GitLinks task={selected} />}<Ticker /><LinkBtn to="/file" kind="primary" testId="new-strip">File a request</LinkBtn></>}>
        <StatusLine status={stream.lastStatus} fallback={selected ? { taskId: selected.id, text: fallbackStatus(selected, config?.pipelines) } : null} />
      </TopBar>
      <main className="grid min-h-0 flex-1 grid-cols-[minmax(0,1fr)_24rem]">
        <div className="flex min-h-0 flex-col gap-3 overflow-y-auto px-[16.8px] pb-4">
          <Board task={selected} pipelines={config?.pipelines} publicUrl={config?.langfuse_public_url} project={config?.langfuse_project} />
          <StripList tasks={tasks} selectedId={selectedId} onSelect={select} statuses={stream.statuses} pipelines={config?.pipelines} />
          <StripDetail task={selected} publicUrl={config?.langfuse_public_url} project={config?.langfuse_project} />
        </div>
        <ClearanceRail task={selected} others={tasks.filter((t) => t.id !== selectedId)} onSelect={select} />
      </main>
    </>
  )
}
