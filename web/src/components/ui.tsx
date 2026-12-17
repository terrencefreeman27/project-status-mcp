import type { ButtonHTMLAttributes, ReactNode } from 'react'

// Approval pills from DESIGN.md. `ok` and `error` reuse the completed and partial pairs.
const PILL: Record<string, [string, string]> = {
  pending: ['#FEF3C7', '#92400E'],
  executing: ['#E0E7FF', '#3730A3'],
  completed: ['#D1FAE5', '#065F46'],
  partial: ['#FFE4E6', '#9F1239'],
  released: ['#E0F2FE', '#075985'],
  expired: ['#F1F5F9', '#475569'],
  ok: ['#D1FAE5', '#065F46'],
  error: ['#FFE4E6', '#9F1239'],
}

export type PillKind = keyof typeof PILL

export function Pill({ kind }: { kind: PillKind }) {
  const [bg, fg] = PILL[kind] ?? PILL.expired
  return (
    <span
      className="inline-flex h-5 shrink-0 items-center rounded-full px-2 font-mono text-[12px] leading-none font-medium"
      style={{ background: bg, color: fg }}
    >
      {kind}
    </span>
  )
}

export function Panel({
  title,
  aside,
  children,
  className = '',
}: {
  title: ReactNode
  aside?: ReactNode
  children: ReactNode
  className?: string
}) {
  return (
    <section className={`min-w-0 rounded-lg border border-border bg-surface p-4 shadow-card ${className}`}>
      <header className="mb-3 flex min-w-0 items-center justify-between gap-2">
        <h2 className="truncate text-[16px] leading-6 font-semibold text-ink">{title}</h2>
        {aside}
      </header>
      {children}
    </section>
  )
}

export function Button({
  variant = 'secondary',
  className = '',
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: 'primary' | 'secondary' }) {
  const look =
    variant === 'primary'
      ? 'bg-ink text-white border-ink hover:opacity-90'
      : 'bg-surface text-ink border-border hover:bg-canvas'
  return (
    <button
      type="button"
      className={`inline-flex h-8 items-center justify-center rounded-lg border px-3 text-[14px] font-medium whitespace-nowrap transition-colors duration-150 disabled:cursor-not-allowed disabled:opacity-50 ${look} ${className}`}
      {...props}
    />
  )
}

export function Empty({ children }: { children: ReactNode }) {
  return <p className="text-[14px] text-ink-muted">{children}</p>
}
