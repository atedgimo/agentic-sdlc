import { useState } from "react"
import { useNavigate } from "react-router"
import { ChipGroup } from "@/components/request/ChipGroup"
import { WhatWillRun } from "@/components/request/WhatWillRun"
import { Btn } from "@/components/shell/Primitives"
import { TopBar } from "@/components/shell/TopBar"
import { submitFeature, submitTask } from "@/lib/api"
import { useApp } from "@/lib/store"
import { cn } from "@/lib/utils"

const input = "w-full rounded-[8px] border border-neutral-800 bg-surface px-[11.2px] py-[8.4px] text-[13px] outline-none focus:border-accent-600"

export function FileRequest() {
  const { config } = useApp()
  const navigate = useNavigate()
  const [title, setTitle] = useState("")
  const [description, setDescription] = useState("")
  const [project, setProject] = useState("sample-project")
  const [pipeline, setPipeline] = useState<"feature" | "code">("feature")
  const [constraints, setConstraints] = useState<string[]>([])
  const [outOfScope, setOutOfScope] = useState<string[]>([])
  const [hints, setHints] = useState<string[]>([])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    setBusy(true)
    setError(null)
    try {
      if (pipeline === "feature") {
        await submitFeature({ title: title.trim(), description: description.trim(), constraints, out_of_scope: outOfScope, acceptance_hints: hints, project })
      } else {
        await submitTask(`${title.trim()}\n\n${description.trim()}`.trim(), project)
      }
      navigate("/")
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <TopBar title="File a feature request" crumb={{ to: "/", label: "Fleet" }} right={<span className="font-mono text-[11.5px] text-neutral-500">{pipeline === "feature" ? "POST /api/features" : "POST /api/tasks"}</span>} />
      <div className="flex min-h-0 flex-1">
        <form data-testid="request-form" onSubmit={submit} className="flex min-w-0 flex-1 flex-col gap-[16.8px] overflow-y-auto px-[16.8px] py-[22.4px]">
          <label className="flex flex-col gap-[5.6px] text-[12.5px] text-neutral-300">
            Title
            <input data-testid="feature-title" required minLength={3} value={title} onChange={(e) => setTitle(e.target.value)} className={input} placeholder="Add a percentage helper to the calculator" />
          </label>
          <label className="flex flex-col gap-[5.6px] text-[12.5px] text-neutral-300">
            Description
            <textarea data-testid="feature-description" required minLength={10} rows={4} value={description} onChange={(e) => setDescription(e.target.value)} className={cn(input, "resize-none")} placeholder="Users want `12 % of 300`. Behaves like the other binary ops, same error handling, same CLI shape." />
          </label>
          <div className="grid grid-cols-2 gap-[16.8px]">
            <label className="flex flex-col gap-[5.6px] text-[12.5px] text-neutral-300">
              Project
              <input data-testid="feature-project" value={project} onChange={(e) => setProject(e.target.value)} className={input} />
            </label>
            <div className="flex flex-col gap-[5.6px] text-[12.5px] text-neutral-300">
              Pipeline
              <div data-testid="pipeline-switch" className="inline-flex w-fit rounded-[8px] border border-neutral-800 bg-surface p-[3px]">
                {(["feature", "code"] as const).map((p) => (
                  <button type="button" key={p} data-testid={`pipeline-${p}`} aria-pressed={pipeline === p} onClick={() => setPipeline(p)} className={cn("rounded-[6px] px-[14px] py-[5px] text-[13px]", pipeline === p ? "bg-accent-800 text-accent-100" : "text-neutral-300 hover:text-neutral-100")}>
                    {p}
                  </button>
                ))}
              </div>
            </div>
          </div>
          {pipeline === "feature" && (
            <>
              <ChipGroup label="Constraints" values={constraints} onChange={setConstraints} kind="accent" testId="chips-constraints" />
              <ChipGroup label="Out of scope" values={outOfScope} onChange={setOutOfScope} kind="neutral" testId="chips-out" />
              <ChipGroup label="Acceptance hints" values={hints} onChange={setHints} kind="neutral" testId="chips-hints" />
            </>
          )}
          {error && (
            <p role="alert" className="border-l-2 border-fail-border pl-[8.4px] font-mono text-[12px] text-fail">
              {error}
            </p>
          )}
          <div className="mt-auto flex items-center gap-[11.2px] pt-[11.2px]">
            <Btn type="submit" kind="primary" data-testid="feature-submit" disabled={busy} className="px-[14px] py-[7px] text-[13px]">
              {busy ? "Filing…" : "File request"}
            </Btn>
            <span className="text-[12px] text-neutral-500">{pipeline === "feature" ? "The PDM starts immediately; you decide after the spec." : "The Coder starts immediately; Testing verifies; no approvals."}</span>
          </div>
        </form>
        <WhatWillRun steps={config?.pipelines[pipeline]} pipeline={pipeline} project={project} />
      </div>
    </>
  )
}
