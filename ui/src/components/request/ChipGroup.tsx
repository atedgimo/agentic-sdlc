import { useState } from "react"
import { Tag, type TagKind } from "@/components/shell/Primitives"

export function ChipGroup({ label, values, onChange, kind, testId }: { label: string; values: string[]; onChange: (v: string[]) => void; kind: TagKind; testId: string }) {
  const [adding, setAdding] = useState(false)
  const [draft, setDraft] = useState("")
  const commit = () => {
    const v = draft.trim()
    if (v) onChange([...values, v])
    setDraft("")
    setAdding(false)
  }
  return (
    <div data-testid={testId} className="flex flex-col gap-[5.6px]">
      <span className="text-[11px] uppercase tracking-[0.1em] text-neutral-500">{label}</span>
      <div className="flex flex-wrap items-center gap-[5.6px]">
        {values.map((v, i) => (
          <Tag key={`${v}-${i}`} kind={kind} className="gap-[6px] py-[5px] text-[11.5px]">
            {v}
            <button type="button" aria-label={`remove ${v}`} className="text-neutral-400 hover:text-neutral-100" onClick={() => onChange(values.filter((_, j) => j !== i))}>
              ×
            </button>
          </Tag>
        ))}
        {adding ? (
          <input
            autoFocus
            data-testid={`${testId}-input`}
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") {
                e.preventDefault()
                commit()
              }
              if (e.key === "Escape") {
                setDraft("")
                setAdding(false)
              }
            }}
            onBlur={commit}
            className="h-[26px] min-w-[180px] rounded-[3px] border border-accent-600 bg-bg px-[6px] font-mono text-[11.5px] outline-none"
            placeholder="type, then Enter"
          />
        ) : (
          <button type="button" data-testid={`${testId}-add`} onClick={() => setAdding(true)} className="inline-flex items-center rounded-[3px] border border-accent-600 px-[8px] py-[4px] font-mono text-[10.5px] text-accent-300 hover:bg-accent-900">
            + add
          </button>
        )}
      </div>
    </div>
  )
}
