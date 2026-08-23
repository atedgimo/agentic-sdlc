// Step 11: where a strip's work lives — its branch on the target repository (accepted commits only) and its draft PR.
import type { Task } from "@/lib/types"

const LINK = "whitespace-nowrap rounded-[8px] border border-neutral-700 px-[10px] py-[5px] font-mono text-[11.5px] text-neutral-200 hover:bg-neutral-900"

export function GitLinks({ task }: { task: Task }) {
  if (!task.branch) return null
  return (
    <>
      {task.branch_url ? (
        <a data-testid="branch-link" href={task.branch_url} target="_blank" rel="noreferrer" className={LINK} title={`${task.repo ?? "target repo"} — only gate-accepted work is pushed here`}>
          {task.branch} ↗
        </a>
      ) : (
        <span data-testid="branch-link" className="font-mono text-[11.5px] text-neutral-500" title="branch in the task's clone — not pushed">
          {task.branch}
        </span>
      )}
      {task.pr_url && (
        <a data-testid="pr-link" href={task.pr_url} target="_blank" rel="noreferrer" className={LINK} title="draft pull request opened by the orchestrator">
          PR #{task.pr_number} ↗
        </a>
      )}
    </>
  )
}
