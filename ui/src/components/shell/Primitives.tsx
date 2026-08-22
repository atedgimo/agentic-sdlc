// Small Nocturne primitives shared by the screens: buttons in the four handoff styles, tags, cards, stat cells.
import type { ButtonHTMLAttributes, ReactNode } from "react"
import { Link } from "react-router"
import { cn } from "@/lib/utils"

export type BtnKind = "primary" | "secondary" | "ghost" | "danger"
const BTN: Record<BtnKind, string> = {
  primary: "border border-accent-500 bg-accent-900/60 text-accent-200 hover:bg-accent-800",
  secondary: "border border-neutral-700 bg-transparent text-neutral-200 hover:bg-neutral-900",
  ghost: "border border-transparent text-accent-300 hover:bg-neutral-900",
  danger: "border border-fail-border bg-fail-fill/40 text-fail-on hover:bg-fail-fill",
}

export function Btn({ kind = "secondary", block, className, ...props }: ButtonHTMLAttributes<HTMLButtonElement> & { kind?: BtnKind; block?: boolean }) {
  return (
    <button
      type="button"
      {...props}
      className={cn(
        "inline-flex items-center justify-center gap-[5.6px] rounded-[8px] px-[10px] py-[5px] text-[12px] font-medium whitespace-nowrap transition-colors disabled:cursor-not-allowed disabled:opacity-50",
        BTN[kind],
        block && "w-full py-[8px] text-[13px]",
        className,
      )}
    />
  )
}

export function LinkBtn({ to, kind = "secondary", className, children, testId }: { to: string; kind?: BtnKind; className?: string; children: ReactNode; testId?: string }) {
  return (
    <Link data-testid={testId} to={to} className={cn("inline-flex items-center justify-center gap-[5.6px] rounded-[8px] px-[10px] py-[5px] text-[12px] font-medium whitespace-nowrap transition-colors", BTN[kind], className)}>
      {children}
    </Link>
  )
}

export type TagKind = "accent" | "neutral" | "outline" | "fail"
const TAG: Record<TagKind, string> = {
  accent: "bg-accent-800 text-accent-100",
  neutral: "bg-neutral-800 text-neutral-300",
  outline: "border border-accent-600 text-accent-300",
  fail: "bg-fail-fill text-fail-on",
}
export function Tag({ kind = "neutral", className, children, ...rest }: { kind?: TagKind; className?: string; children: ReactNode } & Record<string, unknown>) {
  return (
    <span {...rest} className={cn("inline-flex items-center rounded-[3px] px-[6px] py-[3px] font-mono text-[10.5px] whitespace-nowrap", TAG[kind], className)}>
      {children}
    </span>
  )
}

export function Card({ className, children, ...rest }: { className?: string; children: ReactNode } & Record<string, unknown>) {
  return (
    <div {...rest} className={cn("rounded-[8px] border border-neutral-800 bg-surface", className)}>
      {children}
    </div>
  )
}

export function Stat({ label, value, unit, detail, tone, testId }: { label: string; value: ReactNode; unit?: string; detail?: ReactNode; tone?: "accent" | "fail"; testId?: string }) {
  return (
    <div
      data-testid={testId}
      className={cn("flex flex-1 flex-col rounded-[8px] border bg-surface p-[16.8px]", tone === "accent" ? "border-accent-700 bg-accent-900" : "border-neutral-800")}
    >
      <span className="label">{label}</span>
      <span className={cn("mt-[6px] text-[26px] leading-none font-medium", tone === "accent" ? "text-accent-200" : tone === "fail" ? "text-fail" : "")}>
        {value}
        {unit && <span className="ml-[2px] text-[14px] text-neutral-500">{unit}</span>}
      </span>
      {detail && <span className="mt-[6px] font-mono text-[11px] text-neutral-500">{detail}</span>}
    </div>
  )
}

export function Section({ label, children, className }: { label: string; children: ReactNode; className?: string }) {
  return (
    <section className={cn("flex flex-col gap-[8.4px]", className)}>
      <span className="label">{label}</span>
      {children}
    </section>
  )
}

export function Empty({ children }: { children: ReactNode }) {
  return <p className="rounded-[8px] border border-dashed border-neutral-800 p-[16.8px] font-mono text-[12px] text-neutral-500">{children}</p>
}
