// The signature element: the Coder ↔ Testing loop as a holding pattern. A marker orbits while
// something is circling; the counter reads "attempt n/N" for the work item on the loop.
import type { LoopInfo } from "@/lib/model"
import { useReducedMotion } from "@/lib/motion"

const TRACK = "M 34 22 H 142 A 22 22 0 0 1 142 66 H 34 A 22 22 0 0 1 34 22 Z"

export function HoldingPattern({ loop }: { loop: LoopInfo }) {
  const reduce = useReducedMotion()
  const label = loop.inLoop ? `attempt ${loop.n}/${loop.max}` : "holding"
  return (
    <div
      data-testid="holding-pattern"
      data-in-loop={loop.inLoop}
      data-orbiting={loop.orbiting}
      className="flex flex-col items-center justify-center gap-1 border-l-2 border-rule bg-board px-1"
      aria-label={loop.inLoop ? `Coder–Testing loop, ${label}` : "Coder–Testing loop, idle"}
    >
      <svg viewBox="0 0 176 88" className="w-full max-w-44" role="img" aria-hidden="true">
        <path d={TRACK} fill="none" stroke="var(--rule)" strokeWidth={2} strokeDasharray={loop.inLoop ? undefined : "5 4"} />
        <path d="M 86 16.5 l 9 5.5 l -9 5.5 z" fill="var(--rule)" />
        <path d="M 90 60.5 l -9 5.5 l 9 5.5 z" fill="var(--rule)" />
        <text x="88" y="48.5" textAnchor="middle" fontFamily="IBM Plex Mono, monospace" fontSize="12.5" fill="var(--ink)">
          {label}
        </text>
        {loop.orbiting && !reduce && (
          <circle r="5" fill="var(--signal)">
            <animateMotion dur="4s" repeatCount="indefinite" path={TRACK} />
          </circle>
        )}
        {loop.orbiting && reduce && <circle cx="142" cy="22" r="5" fill="var(--signal)" />}
      </svg>
    </div>
  )
}
