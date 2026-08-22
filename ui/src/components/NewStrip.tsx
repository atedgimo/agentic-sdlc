// The inlet: a feature request filed from the board (source: "ui").
import { useState } from "react"
import { Button } from "@/components/ui/button"
import { Textarea } from "@/components/ui/textarea"
import { submitFeature } from "@/lib/api"

export function NewStrip({ onCreated }: { onCreated: (id: string) => void }) {
  const [open, setOpen] = useState(false)
  const [title, setTitle] = useState("")
  const [description, setDescription] = useState("")
  const [constraints, setConstraints] = useState("")
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    setBusy(true)
    setError(null)
    try {
      const r = await submitFeature({
        title: title.trim(),
        description: description.trim(),
        constraints: constraints.split("\n").map((s) => s.trim()).filter(Boolean),
      })
      setTitle("")
      setDescription("")
      setConstraints("")
      setOpen(false)
      onCreated(r.id)
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      setBusy(false)
    }
  }

  if (!open) {
    return (
      <div className="shrink-0 py-2">
        <Button data-testid="new-strip" variant="outline" onClick={() => setOpen(true)}>
          File a feature request
        </Button>
      </div>
    )
  }

  return (
    <form data-testid="new-strip-form" onSubmit={submit} className="flex shrink-0 flex-col gap-2 border-t-2 border-rule py-3">
      <h2 className="font-display text-xs font-semibold uppercase tracking-[0.2em]">New strip · feature request</h2>
      <label className="flex flex-col gap-1 font-mono text-xs">
        title
        <input
          data-testid="feature-title"
          required
          minLength={3}
          value={title}
          onChange={(e) => setTitle(e.target.value)}
          className="border border-rule bg-strip-idle px-2 py-1.5 font-sans text-sm"
          placeholder="Add power and sqrt"
        />
      </label>
      <label className="flex flex-col gap-1 font-mono text-xs">
        description · problem, context, examples (markdown)
        <Textarea
          data-testid="feature-description"
          required
          minLength={10}
          value={description}
          onChange={(e) => setDescription(e.target.value)}
          className="min-h-24 bg-strip-idle font-sans text-sm"
          placeholder="The calculator lacks exponentiation and square roots…"
        />
      </label>
      <label className="flex flex-col gap-1 font-mono text-xs">
        constraints · one per line (optional)
        <Textarea data-testid="feature-constraints" value={constraints} onChange={(e) => setConstraints(e.target.value)} className="min-h-12 bg-strip-idle font-mono text-xs" placeholder="no new dependencies" />
      </label>
      {error && (
        <p role="alert" className="border-l-2 border-destructive pl-2 font-mono text-xs text-destructive">
          {error}
        </p>
      )}
      <div className="flex gap-2">
        <Button data-testid="feature-submit" type="submit" disabled={busy}>
          {busy ? "Filing…" : "File request"}
        </Button>
        <Button type="button" variant="ghost" onClick={() => setOpen(false)} disabled={busy}>
          Cancel
        </Button>
      </div>
    </form>
  )
}
