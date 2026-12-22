import { useSyncExternalStore, type ReactNode } from 'react'
import { plural } from '../format'
import { Icon, Pill } from './ui'

const TITLES: Record<string, string> = {
  week_ending: 'Week ending',
  project_key: 'Key',
  project_name: 'Project',
  todo: 'To do',
  in_progress: 'In progress',
  blocked: 'Blocked',
  done_in_period: 'Done',
  open_count: 'Open',
  blocker_summary: 'Blockers',
  note: 'Note',
  source_as_of: 'Data as of',
}

const NUMERIC = new Set(['todo', 'in_progress', 'blocked', 'done_in_period', 'open_count'])
// On a phone these lead. Each column keeps its real spreadsheet letter.
const NARROW_FIRST = ['project_name', 'todo', 'in_progress', 'blocked', 'done_in_period']
const NARROW_QUERY = '(max-width: 639px)'

function subscribeNarrow(onChange: () => void) {
  const query = window.matchMedia(NARROW_QUERY)
  query.addEventListener('change', onChange)
  return () => query.removeEventListener('change', onChange)
}

const isNarrow = () => window.matchMedia(NARROW_QUERY).matches

/** The preview and the sheet spell the same UTC instant differently, so show one form for both. */
function cellText(header: string, value: string): string {
  if (header !== 'source_as_of') return value
  return `${new Date(value).toISOString().slice(0, 16).replace('T', ' ')} UTC`
}

interface SheetCardProps {
  headers: string[]
  rows: string[][]
  /** The previewed row, while it is not in `rows`. */
  pending: Record<string, string | number> | null
  /** The last row came from the preview on screen. */
  lastIsNew: boolean
}

export default function SheetCard({ headers, rows, pending, lastIsNew }: SheetCardProps) {
  const narrow = useSyncExternalStore(subscribeNarrow, isNarrow)
  const columns = headers.map((header, index) => ({ header, index, letter: String.fromCharCode(65 + index) }))
  if (narrow) {
    const rank = (header: string) => (NARROW_FIRST.includes(header) ? NARROW_FIRST.indexOf(header) : NARROW_FIRST.length)
    columns.sort((a, b) => rank(a.header) - rank(b.header))
  }

  const cells = (value: (column: (typeof columns)[number]) => string) =>
    columns.map((column) => (
      <td
        key={column.header}
        className={`border-r border-border px-2.5 py-2 align-top ${
          NUMERIC.has(column.header) ? 'text-right' : ''
        } ${column.header === 'blocker_summary' ? 'min-w-72' : 'whitespace-nowrap'}`}
      >
        {cellText(column.header, value(column))}
      </td>
    ))

  return (
    <section
      aria-label="Google Sheets preview"
      className="flex min-w-0 flex-col overflow-hidden rounded-card border border-border bg-surface shadow-card"
    >
      <header className="flex items-center justify-between gap-3 border-b border-border px-4 py-3">
        <h3 className="flex min-w-0 items-center gap-2 text-sm font-semibold">
          <Icon name="grid" className="text-[#059669]" />
          <span className="truncate">Status Log</span>
          <span className="font-normal text-ink-2">Google Sheets</span>
        </h3>
        <span className="shrink-0 text-xs text-ink-2" data-testid="row-count">
          {plural(rows.length, 'row')} logged
        </span>
      </header>

      <div className="scroll-thin overflow-x-auto -outline-offset-2" tabIndex={0} role="region" aria-label="Status Log rows">
        <table className="w-max min-w-full border-separate border-spacing-0 text-[13px] tabular-nums">
          <thead>
            <tr aria-hidden className="bg-section text-xs text-ink-2">
              <td className="w-9 border-r border-b border-border" />
              {columns.map(({ letter }) => (
                <td key={letter} className="border-r border-b border-border py-0.5 text-center">
                  {letter}
                </td>
              ))}
            </tr>
            <tr>
              <td className="border-r border-b border-border bg-section text-center text-xs text-ink-2">1</td>
              {columns.map(({ header }) => (
                <th
                  key={header}
                  scope="col"
                  className={`border-r border-b border-border px-2.5 py-2 font-semibold whitespace-nowrap ${
                    NUMERIC.has(header) ? 'text-right' : 'text-left'
                  }`}
                >
                  {TITLES[header] ?? header}
                </th>
              ))}
            </tr>
          </thead>
          {rows.map((row, index) => {
            const isNew = lastIsNew && index === rows.length - 1
            return (
              <SheetRow
                key={index}
                number={index + 2}
                span={columns.length}
                tint={isNew ? 'bg-[#F0FDF4]' : ''}
                tag={isNew && <Pill tone="green">Logged</Pill>}
              >
                {cells((column) => row[column.index])}
              </SheetRow>
            )
          })}
          {pending && (
            <SheetRow
              number={rows.length + 2}
              span={columns.length}
              tint="bg-[#FFFBEB]"
              tag={<Pill tone="amber">Pending approval</Pill>}
            >
              {cells((column) => String(pending[column.header] ?? ''))}
            </SheetRow>
          )}
        </table>
      </div>

      {rows.length === 0 && !pending ? (
        <p className="m-auto max-w-[32ch] px-6 py-10 text-center text-sm text-ink-2">
          Preview the update to see exactly what will be sent.
        </p>
      ) : (
        <>
          {/* Blank rows, so a short sheet still reads as a sheet. */}
          <div
            aria-hidden
            className="flex-1 bg-[repeating-linear-gradient(to_bottom,transparent_0_36px,var(--color-track)_36px_37px)]"
          />
          <p className="border-t border-border px-4 py-2.5 text-xs text-ink-2">
            Scroll the sheet sideways to see blockers, note, and data time.
          </p>
        </>
      )}
    </section>
  )
}

interface SheetRowProps {
  number: number
  span: number
  tint: string
  tag: ReactNode
  children: ReactNode
}

/** One spreadsheet row. A tagged row carries its pill on a second line that stays put while the cells scroll. */
function SheetRow({ number, span, tint, tag, children }: SheetRowProps) {
  const line = tag ? '' : '[&>td]:border-b'
  return (
    <tbody className={`${tint} ${tag ? 'animate-settle' : ''}`}>
      <tr className={line}>
        <td
          rowSpan={tag ? 2 : 1}
          className="border-r border-b border-border bg-section py-2 text-center align-top text-xs text-ink-2"
        >
          {number}
        </td>
        {children}
      </tr>
      {tag && (
        <tr>
          <td colSpan={span} className="border-b border-border px-2.5 pb-2.5">
            <span className="sticky left-2.5 inline-block">{tag}</span>
          </td>
        </tr>
      )}
    </tbody>
  )
}
