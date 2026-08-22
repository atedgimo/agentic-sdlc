// The artifact the reviewer decides on — spec / ADR / plan tabs — plus an evidence tab for implement / verify pauses.
import { useEffect, useState } from "react"
import { Card } from "@/components/shell/Primitives"
import { attemptCost, money } from "@/lib/model"
import type { Adr, Attempt, Plan, Spec, Task } from "@/lib/types"
import { cn } from "@/lib/utils"

type TabKey = "spec" | "adr" | "plan" | "evidence"

export function ArtifactPane({ task, attempt, stripUsd, defaultTab }: { task: Task; attempt: Attempt | undefined; stripUsd?: number; defaultTab: TabKey }) {
  const tabs: { key: TabKey; label: string; available: boolean }[] = [
    { key: "spec", label: "spec", available: !!task.artifacts.spec },
    { key: "adr", label: "adr", available: !!task.artifacts.adr },
    { key: "plan", label: `plan${task.artifacts.plan?.tasks ? ` · ${task.artifacts.plan.tasks.length} tasks` : ""}`, available: !!task.artifacts.plan },
    { key: "evidence", label: "evidence", available: !!attempt && (attempt.step === "implement" || attempt.step === "verify" || !!attempt.summary?.writes?.length) },
  ]
  const [tab, setTab] = useState<TabKey>(defaultTab)
  useEffect(() => setTab(defaultTab), [defaultTab, task.id])
  const active = tabs.find((t) => t.key === tab && t.available) ? tab : (tabs.find((t) => t.available)?.key ?? "evidence")
  const cost = attempt ? attemptCost(task, attempt, stripUsd) : null
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="flex gap-[2px] border-b border-neutral-800 px-[16.8px] pt-[11.2px]">
        {tabs.filter((t) => t.available).map((t) => (
          <button
            type="button"
            key={t.key}
            data-testid={`tab-${t.key}`}
            aria-selected={active === t.key}
            onClick={() => setTab(t.key)}
            className={cn(
              "-mb-px rounded-t-[8px] px-[11.2px] py-[6px] font-mono text-[12px]",
              active === t.key ? "border border-b-bg border-neutral-800 bg-surface text-text" : "text-neutral-500 hover:text-neutral-300",
            )}
          >
            {t.label}
          </button>
        ))}
      </div>
      <div data-testid="artifact-body" className="flex min-h-0 flex-1 flex-col gap-[11.2px] overflow-y-auto p-[16.8px]">
        {active === "spec" && task.artifacts.spec && <SpecView spec={task.artifacts.spec} />}
        {active === "adr" && task.artifacts.adr && <AdrView adr={task.artifacts.adr} />}
        {active === "plan" && task.artifacts.plan && <PlanView plan={task.artifacts.plan} adr={task.artifacts.adr} />}
        {active === "evidence" && attempt && <EvidenceView attempt={attempt} />}
      </div>
      {attempt && (
        <footer className="border-t border-neutral-800 px-[16.8px] py-[8.4px] font-mono text-[11.5px] text-neutral-500">
          <span className="label mr-[11.2px]">Attempt {attempt.n} · {attempt.agent} · {attempt.summary?.seconds ? `${Math.round(attempt.summary.seconds)}s` : "—"}</span>
          {attempt.summary?.llm_turns ?? 0} llm turns · {attempt.summary?.tool_calls ?? 0} tool calls · {(attempt.summary?.tools ?? []).join(", ") || "no tools"} ·{" "}
          {(attempt.summary?.usage?.input ?? 0).toLocaleString()} in / {(attempt.summary?.usage?.output ?? 0).toLocaleString()} out tokens · {money(cost)}
        </footer>
      )}
    </div>
  )
}

function Lines({ items, className }: { items: string[] | undefined; className?: string }) {
  if (!items?.length) return null
  return (
    <ul className={cn("flex flex-col gap-[3px] text-[12.5px] text-neutral-300", className)}>
      {items.map((x, i) => (
        <li key={i}>· {x}</li>
      ))}
    </ul>
  )
}

function SpecView({ spec }: { spec: Spec }) {
  return (
    <>
      <Card className="flex flex-col gap-[8.4px] p-[11.2px]">
        <span className="text-[14px] font-medium">{spec.title}</span>
        <p className="text-[12.5px] leading-[1.55] text-neutral-300">{spec.problem}</p>
      </Card>
      {spec.user_stories?.length ? (
        <Card className="flex flex-col gap-[8.4px] p-[11.2px]">
          <span className="label">User stories</span>
          <Lines items={spec.user_stories.map((s) => `As a ${s.as_a}, I want ${s.i_want}, so that ${s.so_that}`)} />
        </Card>
      ) : null}
      {spec.acceptance_criteria?.length ? (
        <Card className="flex flex-col gap-[8.4px] p-[11.2px]">
          <span className="label">Acceptance criteria</span>
          <ul className="flex flex-col gap-[5.6px]">
            {spec.acceptance_criteria.map((c) => (
              <li key={c.id} className="text-[12.5px] text-neutral-300">
                <span className="mr-[8px] font-mono text-[11px] text-accent-300">{c.id}</span>
                given {c.given}, when {c.when}, then {c.then}
              </li>
            ))}
          </ul>
        </Card>
      ) : null}
      <div className="grid grid-cols-3 gap-[11.2px]">
        {(["constraints", "out_of_scope", "open_questions"] as const).map((k) =>
          spec[k]?.length ? (
            <Card key={k} className="flex flex-col gap-[5.6px] p-[11.2px]">
              <span className="label">{k.replace("_", " ")}</span>
              <Lines items={spec[k]} />
            </Card>
          ) : null,
        )}
      </div>
    </>
  )
}

function AdrView({ adr }: { adr: Adr }) {
  return (
    <>
      <Card className="flex flex-col gap-[8.4px] p-[11.2px]">
        <div className="flex items-baseline justify-between gap-[11.2px]">
          <span className="text-[14px] font-medium">{adr.title}</span>
          {adr.status && <span className="font-mono text-[11px] text-neutral-500">{adr.status}</span>}
        </div>
        <p className="text-[12.5px] leading-[1.55] text-neutral-300">{adr.context}</p>
      </Card>
      <Card className="flex flex-col gap-[8.4px] border-accent-700 p-[11.2px]">
        <span className="label">Decision</span>
        <p className="text-[12.5px] leading-[1.55]">{adr.decision}</p>
      </Card>
      {adr.options?.length ? (
        <div className="grid grid-cols-2 gap-[11.2px]">
          {adr.options.map((o) => (
            <Card key={o.name} className="flex flex-col gap-[5.6px] p-[11.2px]">
              <span className="text-[13px] font-medium">{o.name}</span>
              <Lines items={o.pros?.map((p) => `+ ${p}`)} />
              <Lines items={o.cons?.map((c) => `− ${c}`)} className="text-neutral-500" />
            </Card>
          ))}
        </div>
      ) : null}
      {adr.interfaces?.length ? (
        <Card className="flex flex-col gap-[5.6px] p-[11.2px]">
          <span className="label">Interfaces</span>
          {adr.interfaces.map((i) => (
            <div key={i.name} className="text-[12.5px]">
              <span className="font-mono text-[11.5px] text-accent-200">{i.signature}</span>
              {i.description && <span className="text-neutral-500"> — {i.description}</span>}
            </div>
          ))}
        </Card>
      ) : null}
      <div className="grid grid-cols-3 gap-[11.2px]">
        {adr.files_touched?.length ? (
          <Card className="flex flex-col gap-[5.6px] p-[11.2px]">
            <span className="label">Files touched</span>
            <Lines items={adr.files_touched} className="font-mono text-[11.5px]" />
          </Card>
        ) : null}
        {adr.consequences?.length ? (
          <Card className="flex flex-col gap-[5.6px] p-[11.2px]">
            <span className="label">Consequences</span>
            <Lines items={adr.consequences} />
          </Card>
        ) : null}
        {adr.risks?.length ? (
          <Card className="flex flex-col gap-[5.6px] p-[11.2px]">
            <span className="label">Risks</span>
            <Lines items={adr.risks} />
          </Card>
        ) : null}
      </div>
    </>
  )
}

const norm = (p: string) => p.replace(/^\.?\//, "").replace(/^sample-project\//, "")

/** Plan tasks; files outside the ADR's `files_touched` are flagged — the one thing the gate cannot judge. */
export function PlanView({ plan, adr }: { plan: Plan; adr: Adr | null }) {
  const declared = new Set((adr?.files_touched ?? []).map(norm))
  return (
    <>
      {(plan.tasks ?? []).map((t) => {
        const outside = declared.size ? (t.files_allowed ?? []).filter((f) => !declared.has(norm(f))) : []
        const drift = outside.length > 0
        return (
          <Card key={t.id} data-testid={`plan-task-${t.id}`} data-drift={drift} className={cn("flex flex-col gap-[8.4px] p-[11.2px]", drift && "border-fail-border")}>
            <div className="flex items-baseline gap-[8.4px]">
              <span className={cn("font-mono text-[11.5px]", drift ? "text-fail" : "text-neutral-500")}>{t.id}</span>
              <span className="text-[13px] font-medium">{t.title}</span>
              <span className={cn("ml-auto font-mono text-[11.5px]", drift ? "text-fail" : "text-neutral-500")}>
                {drift ? "outside the ADR interface" : `scope ${t.files_allowed?.length ?? 0} file${t.files_allowed?.length === 1 ? "" : "s"}`}
              </span>
            </div>
            <span className="font-mono text-[11.5px] text-neutral-500">files_allowed: {(t.files_allowed ?? []).join(", ")}</span>
            <Lines items={t.acceptance_criteria} />
            {drift && (
              <p className="text-[12px] leading-[1.5] text-fail">
                The ADR declares only {[...declared].map((f) => <code key={f} className="font-mono">{f}</code>).reduce<React.ReactNode[]>((acc, el, i) => (i ? [...acc, ", ", el] : [el]), [])}. Approving this widens the
                Coder's scope by {outside.length} file{outside.length === 1 ? "" : "s"} ({outside.join(", ")}) — or send it back and let the Tech lead drop the task.
              </p>
            )}
          </Card>
        )
      })}
    </>
  )
}

export function EvidenceView({ attempt }: { attempt: Attempt }) {
  const writes = attempt.summary?.writes ?? []
  const diff = attempt.summary?.diffstat ?? {}
  const py = attempt.evidence?.pytest
  return (
    <>
      <Card className="flex flex-col gap-[5.6px] p-[11.2px]">
        <span className="label">What the {attempt.agent} wrote</span>
        {writes.length ? (
          <ul className="flex flex-col gap-[3px] font-mono text-[11.5px]">
            {writes.map((w) => (
              <li key={w}>
                {w}
                {diff[w] ? <span className="ml-[8px] text-neutral-500">+{diff[w][0]} −{diff[w][1]}</span> : null}
              </li>
            ))}
          </ul>
        ) : (
          <span className="font-mono text-[11.5px] text-neutral-500">nothing — no write_file in this attempt</span>
        )}
        {attempt.summary?.commits?.length ? <span className="font-mono text-[11.5px] text-neutral-500">commit {attempt.summary.commits.join(", ")}</span> : null}
      </Card>
      {py && (
        <Card className="flex flex-col gap-[5.6px] p-[11.2px]">
          <span className="label">run_pytest · {py.passed ? "passed" : "failed"}</span>
          <pre className="max-h-[320px] overflow-auto rounded-[8px] border border-neutral-800 bg-pre p-[11.2px] font-mono text-[11.5px] leading-[1.75] whitespace-pre-wrap text-neutral-300">{py.output_tail || py.summary}</pre>
        </Card>
      )}
      {attempt.verdict && (
        <Card className="flex flex-col gap-[5.6px] p-[11.2px]">
          <span className="label">Testing verdict · {attempt.verdict.verdict}</span>
          <p className="text-[12.5px] leading-[1.55] text-neutral-300">{attempt.verdict.summary}</p>
          <Lines items={attempt.verdict.failures} className="text-fail" />
        </Card>
      )}
      {attempt.report && (
        <Card className="flex flex-col gap-[5.6px] p-[11.2px]">
          <span className="label">{attempt.agent}'s report</span>
          <p className="text-[12.5px] leading-[1.55] whitespace-pre-wrap text-neutral-300">{attempt.report.slice(0, 1500)}</p>
        </Card>
      )}
    </>
  )
}
