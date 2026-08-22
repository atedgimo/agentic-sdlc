import { deriveStages, loopInfo } from "@/lib/model"
import type { StepDef, Task } from "@/lib/types"
import { Bay } from "./Bay"
import { HoldingPattern } from "./HoldingPattern"

export function Board({ task, pipelines, publicUrl, project }: { task: Task | null; pipelines?: Record<string, StepDef[]>; publicUrl?: string; project?: string }) {
  const stages = deriveStages(task, pipelines, publicUrl, project)
  const byKey = Object.fromEntries(stages.map((s) => [s.key, s]))
  return (
    <section aria-label="Pipeline" data-testid="board" data-task={task?.id ?? ""} className="grid grid-cols-[repeat(4,minmax(0,1fr))_11rem_minmax(0,1fr)] border-y-[3px] border-rule">
      <Bay stage={byKey.pdm} first />
      <Bay stage={byKey.architect} />
      <Bay stage={byKey.techlead} />
      <Bay stage={byKey.coder} />
      <HoldingPattern loop={loopInfo(task, pipelines)} />
      <Bay stage={byKey.testing} />
    </section>
  )
}
