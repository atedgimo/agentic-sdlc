import { NavLink } from "react-router"
import { useApp } from "@/lib/store"

const items: { to: string; label: string; end?: boolean }[] = [
  { to: "/", label: "Fleet", end: true },
  { to: "/strips", label: "Strips" },
  { to: "/clearance", label: "Clearance" },
  { to: "/agents", label: "Agents" },
  { to: "/cost", label: "Cost" },
  { to: "/audit", label: "Audit" },
]

export function Sidebar() {
  const { tasks, config } = useApp()
  const waiting = tasks.filter((t) => t.state === "awaiting_approval" || t.state === "escalated").length
  return (
    <nav data-testid="sidebar" className="flex w-[172px] shrink-0 flex-col border-r border-neutral-800 bg-bg px-[8.4px] py-[11.2px]">
      <div className="mb-[16.8px] flex items-center gap-[8.4px] px-[9px] pt-[5.6px]">
        <span className="inline-block size-[9px] bg-accent" aria-hidden="true" />
        <span className="text-[11px] font-medium uppercase tracking-[0.16em]">ASDLC</span>
      </div>
      <ul className="flex flex-col gap-[2.8px]">
        {items.map((it) => (
          <li key={it.to}>
            <NavLink
              to={it.to}
              end={it.end}
              className={({ isActive }) =>
                `flex items-center justify-between rounded-[4px] px-[9px] py-[6px] text-[13px] ${isActive ? "bg-accent-900 text-accent-200" : "text-neutral-300 hover:bg-neutral-900 hover:text-neutral-100"}`
              }
            >
              {it.label}
              {it.to === "/clearance" && waiting > 0 && (
                <span data-testid="clearance-count" className="font-mono text-[11px] text-accent-300">
                  {waiting}
                </span>
              )}
            </NavLink>
          </li>
        ))}
      </ul>
      <div className="mt-auto px-[9px] font-mono text-[11px] leading-[1.7] text-neutral-600">
        <div>k3s-local · asdlc</div>
        <div>orchestrator v{config?.version ?? "—"}</div>
      </div>
    </nav>
  )
}
