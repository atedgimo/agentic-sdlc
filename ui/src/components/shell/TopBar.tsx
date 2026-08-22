import type { ReactNode } from "react"
import { Link } from "react-router"
import { LiveBadge } from "./LiveBadge"

export function TopBar({ title, crumb, children, right }: { title: ReactNode; crumb?: { to: string; label: string }; children?: ReactNode; right?: ReactNode }) {
  return (
    <header className="flex h-[46px] shrink-0 items-center gap-[16.8px] border-b border-neutral-800 px-[16.8px]">
      <h1 className="flex shrink-0 items-center gap-[8px] text-[14px] font-medium">
        {crumb && (
          <>
            <Link to={crumb.to} className="font-mono text-[12.5px] font-normal text-neutral-500 hover:text-neutral-300">
              {crumb.label}
            </Link>
            <span className="font-mono text-neutral-600">/</span>
          </>
        )}
        {title}
      </h1>
      <LiveBadge />
      <div className="flex min-w-0 flex-1 items-center gap-[16.8px]">{children}</div>
      {right && <div className="flex shrink-0 items-center gap-[11.2px]">{right}</div>}
    </header>
  )
}
