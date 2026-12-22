import type { ButtonHTMLAttributes, ReactNode } from 'react'

// Every pair is at least 4.5:1.
const TONE = {
  neutral: 'bg-[#ECEBE8] text-[#4B535C]',
  blue: 'bg-[#E0EDFF] text-[#1D4ED8]',
  amber: 'bg-[#FEF3C7] text-[#92400E]',
  rose: 'bg-[#FFE4E6] text-[#9F1239]',
  green: 'bg-[#DCFCE7] text-[#166534]',
}

export type Tone = keyof typeof TONE

export function Pill({ tone, children }: { tone: Tone; children: ReactNode }) {
  return (
    <span className={`inline-flex min-h-6 items-center rounded-full px-2.5 text-xs font-medium ${TONE[tone]}`}>
      {children}
    </span>
  )
}

interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: 'primary' | 'secondary'
  /** Ignores clicks but keeps keyboard focus, which `disabled` would drop. */
  busy?: boolean
}

export function Button({ variant = 'secondary', busy = false, className = '', onClick, ...props }: ButtonProps) {
  const look =
    variant === 'primary'
      ? 'border-ink bg-ink text-white hover:bg-[#33393F]'
      : 'border-border bg-surface text-ink hover:bg-section'
  return (
    <button
      type="button"
      aria-disabled={busy || undefined}
      onClick={busy ? undefined : onClick}
      className={`inline-flex h-10 shrink-0 items-center justify-center gap-2 rounded-control border px-4 text-sm font-medium whitespace-nowrap shadow-[0_1px_2px_rgba(0,0,0,0.08)] transition duration-150 enabled:hover:-translate-y-px active:enabled:translate-y-0 disabled:cursor-not-allowed disabled:border-border disabled:bg-track disabled:text-ink-2 disabled:shadow-none ${look} ${className}`}
      {...props}
    />
  )
}

const ICONS = {
  check: 'M3.5 8.5l3 3 6-7',
  refresh: 'M13 8a5 5 0 1 1-1.5-3.6M13 2.5v2.8h-2.8',
  chevron: 'M6 3.5L10.5 8 6 12.5',
  arrow: 'M3 8h10M9 4l4 4-4 4',
  hash: 'M6.5 2.5l-1.5 11M11 2.5l-1.5 11M3 6h10.5M2.5 10H13',
  grid: 'M2.5 3h11v10h-11zM2.5 6.5h11M6.5 6.5V13',
  code: 'M5.5 4.5L2 8l3.5 3.5M10.5 4.5L14 8l-3.5 3.5',
  alert: 'M8 2.5l6 11H2zM8 6.5v3M8 11.6v.1',
}

export function Icon({ name, className = '' }: { name: keyof typeof ICONS; className?: string }) {
  return (
    <svg
      aria-hidden
      viewBox="0 0 16 16"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.5"
      strokeLinecap="round"
      strokeLinejoin="round"
      className={`size-4 shrink-0 ${className}`}
    >
      <path d={ICONS[name]} />
    </svg>
  )
}
