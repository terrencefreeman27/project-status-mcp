import { useState } from 'react'
import type { ApprovalEvent, DemoState, TraceStep } from '../api'
import { layerColor } from '../graph'
import { shortToken, time } from '../format'
import { Empty, Panel, Pill, type PillKind } from './ui'

export interface Run {
  id: number
  tool: string
  status: PillKind
  at: string
  totalMs: number
  steps: TraceStep[]
  request: unknown
  response: unknown
}

export default function Inspector({ runs, state }: { runs: Run[]; state: DemoState }) {
  return (
    <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
      <TraceRuns runs={runs} />
      <Timeline events={state.events} />
      <SheetTable headers={state.sheet.headers} rows={state.sheet.rows} />
      <SlackFeed messages={state.messages} />
    </div>
  )
}

function TraceRuns({ runs }: { runs: Run[] }) {
  const [open, setOpen] = useState<number | null>(null)
  return (
    <Panel title="Trace Runs" aside={<Count n={runs.length} />}>
      {runs.length === 0 ? (
        <Empty>Run a tool to record its trace.</Empty>
      ) : (
        <ul className="flex flex-col divide-y divide-border rounded-lg border border-border">
          {runs.map((run) => {
            const expanded = open === run.id
            return (
              <li key={run.id} className="min-w-0">
                <button
                  type="button"
                  aria-expanded={expanded}
                  aria-controls={`run-${run.id}`}
                  onClick={() => setOpen(expanded ? null : run.id)}
                  className="flex w-full min-w-0 items-center gap-2 px-3 py-2 text-left hover:bg-canvas"
                >
                  <span aria-hidden className="w-3 shrink-0 font-mono text-[12px] text-ink-muted">
                    {expanded ? '▾' : '▸'}
                  </span>
                  <span className="min-w-0 flex-1 truncate font-mono text-[14px] text-ink">{run.tool}</span>
                  <Pill kind={run.status} />
                  <span className="w-16 shrink-0 text-right font-mono text-[12px] text-ink-muted">
                    {run.totalMs.toFixed(1)} ms
                  </span>
                  <span className="hidden shrink-0 font-mono text-[12px] text-ink-muted sm:inline">{time(run.at)}</span>
                </button>
                {expanded && (
                  <div id={`run-${run.id}`} className="flex flex-col gap-3 border-t border-border p-3">
                    <Waterfall steps={run.steps} total={run.totalMs} />
                    <JsonDrawer request={run.request} response={run.response} />
                  </div>
                )}
              </li>
            )
          })}
        </ul>
      )}
    </Panel>
  )
}

function Waterfall({ steps, total }: { steps: TraceStep[]; total: number }) {
  const span = Math.max(total, 0.001)
  return (
    <ol className="flex flex-col gap-1" aria-label="Step waterfall">
      {steps.map((step, index) => {
        const left = (step.start_ms / span) * 100
        const width = Math.max((step.duration_ms / span) * 100, 0.8)
        return (
          <li key={index} className="grid grid-cols-[minmax(0,11rem)_minmax(0,1fr)] items-center gap-2 sm:grid-cols-[minmax(0,15rem)_minmax(0,1fr)_4rem]">
            <span
              className="truncate font-mono text-[12px] text-ink-2"
              style={{ paddingLeft: `${indent(step.layer) * 8}px` }}
              title={step.detail ? `${step.label} — ${step.detail}` : step.label}
            >
              {step.label}
              {step.status === 'error' && <span className="text-[#9F1239]"> · error</span>}
            </span>
            <span className="relative h-2 rounded-full bg-canvas">
              <span
                className="absolute inset-y-0 rounded-full"
                style={{ left: `${Math.min(left, 99.2)}%`, width: `${Math.min(width, 100 - Math.min(left, 99.2))}%`, background: layerColor(step) }}
              />
            </span>
            <span className="hidden text-right font-mono text-[12px] text-ink-muted sm:inline">
              {step.duration_ms.toFixed(2)}
            </span>
          </li>
        )
      })}
    </ol>
  )
}

function indent(layer: TraceStep['layer']): number {
  return { tool: 0, service: 1, port: 2, adapter: 3 }[layer]
}

function JsonDrawer({ request, response }: { request: unknown; response: unknown }) {
  return (
    <div className="grid min-w-0 grid-cols-1 gap-2 lg:grid-cols-2">
      {(
        [
          ['Request', request],
          ['Response', response],
        ] as const
      ).map(([label, value]) => (
        <div key={label} className="min-w-0">
          <div className="mb-1 text-[12px] text-ink-muted">{label}</div>
          <pre
            tabIndex={0}
            aria-label={`${label} JSON`}
            className="max-h-64 overflow-auto rounded-lg bg-code-bg p-3 font-mono text-[12px] leading-5 text-code-fg"
          >
            {JSON.stringify(value, null, 2)}
          </pre>
        </div>
      ))}
    </div>
  )
}

function Timeline({ events }: { events: ApprovalEvent[] }) {
  const tokens = [...new Set(events.map((e) => e.token))].reverse()
  return (
    <Panel title="Approval Store" aside={<Count n={tokens.length} label="tokens" />}>
      {tokens.length === 0 ? (
        <Empty>Preview stores a plan here as pending.</Empty>
      ) : (
        <div className="flex max-h-96 flex-col gap-4 overflow-y-auto">
          {tokens.map((token) => (
            <div key={token}>
              <div className="mb-2 font-mono text-[12px] text-ink-muted">{shortToken(token)}</div>
              <ol className="relative ml-1.5 flex flex-col gap-2 border-l border-border pl-4">
                {events
                  .filter((e) => e.token === token)
                  .map((event, index) => (
                    <li key={index} className="relative flex items-center justify-between gap-2">
                      <span aria-hidden className="absolute -left-[21px] h-2 w-2 rounded-full border border-border bg-surface" />
                      <Pill kind={event.phase} />
                      <span className="font-mono text-[12px] text-ink-muted">{time(event.at)}</span>
                    </li>
                  ))}
              </ol>
            </div>
          ))}
        </div>
      )}
    </Panel>
  )
}

function SheetTable({ headers, rows }: { headers: string[]; rows: string[][] }) {
  return (
    <Panel title="Status Log" aside={<Count n={rows.length} label="rows" />}>
      {rows.length === 0 ? (
        <Empty>Confirm appends one row to the demo sheet.</Empty>
      ) : (
        <div className="overflow-x-auto rounded-lg border border-border" tabIndex={0} aria-label="Status Log sheet">
          <table className="w-max min-w-full border-collapse font-mono text-[12px]">
            <thead>
              <tr className="bg-canvas">
                {headers.map((h) => (
                  <th key={h} scope="col" className="border-b border-border px-2 py-1.5 text-left font-medium whitespace-nowrap text-ink-muted">
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((row, r) => (
                <tr key={r} className="border-b border-border last:border-b-0">
                  {row.map((cell, c) => (
                    <td key={c} className="max-w-64 truncate px-2 py-1.5 whitespace-nowrap text-ink" title={cell}>
                      {cell || '—'}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Panel>
  )
}

function SlackFeed({ messages }: { messages: DemoState['messages'] }) {
  return (
    <Panel title="#project-status" aside={<Count n={messages.length} label="messages" />}>
      {messages.length === 0 ? (
        <Empty>Confirm posts one message to the demo channel.</Empty>
      ) : (
        <ol className="flex max-h-96 flex-col gap-3 overflow-y-auto">
          {messages.map((m, i) => (
            <li key={i} className="flex gap-3">
              <span aria-hidden className="mt-0.5 h-7 w-7 shrink-0 rounded-lg border border-border bg-canvas" />
              <div className="min-w-0">
                <div className="text-[14px] font-semibold text-ink">
                  Status Bot <span className="font-mono text-[12px] font-normal text-ink-muted">{m.channel_id}</span>
                </div>
                <p className="text-[14px] whitespace-pre-wrap break-words text-ink-2">{m.text}</p>
              </div>
            </li>
          ))}
        </ol>
      )}
    </Panel>
  )
}

function Count({ n, label = 'runs' }: { n: number; label?: string }) {
  return (
    <span className="font-mono text-[12px] text-ink-muted">
      {n} {label}
    </span>
  )
}
