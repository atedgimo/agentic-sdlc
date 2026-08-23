import { ScrollArea } from "@/components/ui/scroll-area"
import { seconds, shortId, taskTitle, traceUrlOf } from "@/lib/model"
import type { Task } from "@/lib/types"
import { TraceLink } from "./TraceLink"

export function StripDetail({ task, publicUrl, project }: { task: Task | null; publicUrl?: string; project?: string }) {
  if (!task) return null
  return (
    <section aria-label="Selected strip" data-testid="strip-detail" className="flex shrink-0 flex-col">
      <h2 className="flex items-baseline gap-3 py-2 font-display text-xs font-semibold uppercase tracking-[0.2em]">
        Strip {shortId(task.id)}
        <span className="truncate font-sans text-sm font-normal normal-case tracking-normal">{taskTitle(task)}</span>
        <span className="ml-auto font-mono text-[11px] font-normal tracking-normal text-muted-foreground">
          {task.attempts.length} attempts · {task.decisions.length} decisions · loops {task.loops}
          {task.branch && <span data-testid="strip-git"> · {task.branch} @ {(task.workspace_head ?? "").slice(0, 7) || "—"} · {task.rollbacks?.length ?? 0} rolled back{task.pr_number ? ` · PR #${task.pr_number}` : ""}</span>}
        </span>
      </h2>
      <ScrollArea className="max-h-52 border-t border-rule/40">
        <table className="w-full font-mono text-xs">
          <thead className="text-left text-muted-foreground">
            <tr>
              <th className="py-1 pr-2 font-normal">#</th>
              <th className="py-1 pr-2 font-normal">step</th>
              <th className="py-1 pr-2 font-normal">agent</th>
              <th className="py-1 pr-2 font-normal">item</th>
              <th className="py-1 pr-2 font-normal">gate</th>
              <th className="py-1 pr-2 font-normal">tools</th>
              <th className="py-1 pr-2 font-normal">approvals</th>
              <th className="py-1 pr-2 font-normal">s</th>
              <th className="py-1 pr-2 font-normal">trace</th>
            </tr>
          </thead>
          <tbody>
            {task.attempts.map((a) => {
              const s = seconds(a)
              return (
                <tr key={a.n} data-testid={`attempt-${a.n}`} className="border-t border-rule/20 align-top">
                  <td className="py-1 pr-2">{a.n}</td>
                  <td className="py-1 pr-2">{a.step}</td>
                  <td className="py-1 pr-2">{a.agent}</td>
                  <td className="py-1 pr-2">{a.work_item == null ? "" : a.work_item + 1}</td>
                  <td className="py-1 pr-2">
                    {a.error ? (
                      <span className="text-destructive">error: {a.error.slice(0, 80)}</span>
                    ) : a.gate ? (
                      <span>
                        {a.gate.name} {a.gate.passed ? "✔" : "✖"}
                        {!a.gate.passed && a.gate.reasons[0] ? <span className="text-muted-foreground"> — {a.gate.reasons[0].slice(0, 90)}</span> : null}
                      </span>
                    ) : a.state === "running" ? (
                      "running…"
                    ) : (
                      "—"
                    )}
                  </td>
                  <td className="py-1 pr-2">{a.summary?.tool_calls ?? ""}</td>
                  <td className="py-1 pr-2" data-testid={`approvals-${a.n}`}>
                    {(a.approvals ?? []).map((d, i) => (
                      <span key={i} className="mr-1 whitespace-nowrap">
                        {d.tool} {d.decision === "approve" ? "✔" : "✖"}
                        {d.auto ? " auto" : ""}
                      </span>
                    ))}
                  </td>
                  <td className="py-1 pr-2">{s ?? ""}</td>
                  <td className="py-1 pr-2">
                    <TraceLink url={traceUrlOf(a, task, publicUrl, project)} testId={`trace-attempt-${a.n}`} />
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </ScrollArea>
    </section>
  )
}
