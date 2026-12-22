import { useEffect, useRef } from 'react'
import { FAILURE_MODES, type DemoState, type FailureMode, type TraceStep } from '../api'
import { shortToken, utcTime } from '../format'
import { FAMILY_COLOR, GRAPH_COLUMNS, visitedNodes } from '../graph'
import { Icon } from './ui'

/** One tool call, as the log shows it. */
export interface Run {
  id: number
  tool: string
  ok: boolean
  at: string
  token: string | null
  trace: TraceStep[]
  request: unknown
  response: unknown
}

const PHASE_COLOR: Record<string, string> = {
  pending: 'text-[#FCD34D]',
  executing: 'text-[#A5B4FC]',
  completed: 'text-[#6EE7B7]',
  partial: 'text-[#FDA4AF]',
  released: 'text-[#7DD3FC]',
  expired: 'text-slate-ink-2',
}

const CONTROL =
  'h-10 rounded-control border border-slate-line bg-slate-raised px-3 text-sm font-medium text-slate-ink transition-colors duration-150 hover:border-slate-ink-2'

interface UnderTheHoodProps {
  busy: boolean
  runs: Run[]
  state: DemoState
  failureMode: FailureMode
  onFailureMode: (mode: FailureMode) => void
  onListProjects: () => void
  onClose: () => void
}

export default function UnderTheHood(props: UnderTheHoodProps) {
  const { busy, runs, state } = props
  const phases = new Map(state.plans.map((plan) => [plan.token, plan.phase]))
  const section = useRef<HTMLElement>(null)

  // The panel mounts below the workflow, often off screen. Bring it into view when it opens.
  // Braces matter: newer Chrome returns a promise here, and React would call it as a cleanup.
  useEffect(() => {
    section.current?.scrollIntoView({ block: 'start' })
  }, [])

  return (
    <section ref={section} aria-labelledby="hood-title" className="on-slate bg-slate text-slate-ink">

      <div className="mx-auto flex max-w-[1200px] flex-col gap-10 px-4 py-10 sm:px-6">
        <header className="flex flex-col gap-5">
          <div className="flex items-start justify-between gap-4">
            <div>
              <h2 id="hood-title" className="text-xl font-semibold tracking-[-0.01em]">
                Under the hood
              </h2>
              <p className="mt-1 max-w-[68ch] text-sm text-slate-ink-2">
                Each button above calls one tool. It runs through the real services against sample-data adapters.
              </p>
            </div>
            <button type="button" onClick={props.onClose} className={CONTROL}>
              Close
            </button>
          </div>
          <div className="flex flex-wrap items-end gap-3">
            <label className="flex flex-col gap-1.5 text-sm text-slate-ink-2">
              Simulate a problem
              <select
                value={props.failureMode}
                onChange={(e) => props.onFailureMode(e.target.value as FailureMode)}
                className={`${CONTROL} min-w-48`}
              >
                {Object.entries(FAILURE_MODES).map(([value, label]) => (
                  <option key={value} value={value}>
                    {label}
                  </option>
                ))}
              </select>
            </label>
            <button
              type="button"
              aria-disabled={busy || undefined}
              onClick={busy ? undefined : props.onListProjects}
              className={CONTROL}
            >
              List projects
            </button>
          </div>
        </header>

        <Trace run={runs[0]} />

        <div className="grid grid-cols-1 gap-10 lg:grid-cols-[2fr_1fr]">
          <div className="min-w-0">
            <h3 className="text-base font-semibold">MCP call log</h3>
            {runs.length === 0 ? (
              <p className="mt-3 text-sm text-slate-ink-2">No calls yet. Refresh the status or preview an update.</p>
            ) : (
              <ul className="mt-3 divide-y divide-slate-line border-y border-slate-line">
                {runs.map((run) => (
                  <LogEntry key={run.id} run={run} phase={run.token ? phases.get(run.token) : undefined} />
                ))}
              </ul>
            )}
          </div>
          <Approvals state={state} />
        </div>
      </div>
    </section>
  )
}

function Trace({ run }: { run: Run | undefined }) {
  const visited = visitedNodes(run?.trace ?? [])
  return (
    <div>
      <h3 className="text-base font-semibold">Architecture trace</h3>
      <p className="mt-1 text-sm text-slate-ink-2">
        {run ? (
          <>
            Latest call: <code className="font-mono text-[13px] text-slate-ink">{run.tool}</code>
          </>
        ) : (
          'The next call lights up its path.'
        )}
      </p>
      <ol className="mt-4 grid grid-cols-1 gap-x-8 gap-y-6 sm:grid-cols-2 lg:grid-cols-4">
        {GRAPH_COLUMNS.map(({ title, nodes }, column) => (
          <li key={title} className="min-w-0">
            <h4 className="flex items-center justify-between text-sm font-medium">
              {title}
              {column < GRAPH_COLUMNS.length - 1 && (
                <Icon name="arrow" className="text-slate-ink-2 max-lg:hidden lg:-mr-6" />
              )}
            </h4>
            <ul className="mt-2 grid grid-cols-2 gap-2 sm:grid-cols-1">
              {nodes.map((node) => {
                const status = visited.get(node.id)
                return (
                  <li
                    key={node.id}
                    data-visited={status}
                    className={`min-w-0 rounded-control border px-3 py-2 transition-colors duration-150 ${
                      status === 'error'
                        ? 'border-[#FDA4AF] bg-slate-raised'
                        : status
                          ? 'border-slate-ink-2 bg-slate-raised'
                          : 'border-slate-raised text-slate-ink-2'
                    }`}
                  >
                    <div className="flex items-center gap-2 text-sm font-medium">
                      <span
                        aria-hidden
                        className="size-2 shrink-0 rounded-full"
                        style={{ background: FAMILY_COLOR[node.family] }}
                      />
                      <span className="min-w-0 flex-1 break-words">{node.title}</span>
                      {status === 'ok' && <Icon name="check" className="text-[#6EE7B7]" />}
                      {status === 'ok' && <span className="sr-only">called</span>}
                      {status === 'error' && <span className="text-xs text-[#FDA4AF]">error</span>}
                    </div>
                    <div className="mt-0.5 font-mono text-xs break-words text-slate-ink-2">
                      {/* Lets a long tool name wrap after an underscore on a phone. */}
                      {node.subtitle.replaceAll('_', '_\u200b')}
                    </div>
                  </li>
                )
              })}
            </ul>
          </li>
        ))}
      </ol>
    </div>
  )
}

function LogEntry({ run, phase }: { run: Run; phase: string | undefined }) {
  const ms = Math.max(0, ...run.trace.map((step) => step.start_ms + step.duration_ms))
  return (
    <li>
      <details className="group">
        <summary className="flex list-none flex-wrap items-center gap-x-3 gap-y-1 rounded-[4px] py-3 text-xs hover:bg-slate-raised [&::-webkit-details-marker]:hidden">
          <Icon name="chevron" className="text-slate-ink-2 transition-transform duration-150 group-open:rotate-90" />
          <code className="font-mono text-sm">{run.tool}</code>
          <span className={run.ok ? 'text-[#6EE7B7]' : 'text-[#FDA4AF]'}>{run.ok ? 'ok' : 'error'}</span>
          <span className="ml-auto font-mono text-slate-ink-2">
            {ms.toFixed(2)} ms · {utcTime(run.at)}
          </span>
          {run.token && (
            <span className="w-full pl-7 font-mono text-slate-ink-2">
              <span title={run.token}>{shortToken(run.token)}</span>{' '}
              {phase && <span className={PHASE_COLOR[phase]}>{phase}</span>}
            </span>
          )}
        </summary>
        <div className="grid grid-cols-1 gap-4 pb-4 md:grid-cols-2">
          <Json label="Request" value={run.request} />
          <Json label="Response" value={run.response} />
        </div>
      </details>
    </li>
  )
}

function Json({ label, value }: { label: string; value: unknown }) {
  return (
    <div className="min-w-0">
      <p className="mb-1.5 text-xs text-slate-ink-2">{label}</p>
      <pre
        tabIndex={0}
        role="region"
        aria-label={`${label} JSON`}
        className="scroll-thin max-h-72 overflow-auto rounded-control bg-slate-raised p-3 font-mono text-xs leading-5"
      >
        {JSON.stringify(value, null, 2)}
      </pre>
    </div>
  )
}

function Approvals({ state }: { state: DemoState }) {
  return (
    <div className="min-w-0">
      <h3 className="text-base font-semibold">Approval tokens</h3>
      {state.plans.length === 0 ? (
        <p className="mt-3 text-sm text-slate-ink-2">A preview stores its plan here and waits for approval.</p>
      ) : (
        <ul className="mt-3 divide-y divide-slate-line border-y border-slate-line">
          {[...state.plans].reverse().map((plan) => (
            <li key={plan.token} className="py-3 font-mono text-xs">
              <div className="flex flex-wrap justify-between gap-x-3">
                <span className="break-all">{plan.token}</span>
                <span className={PHASE_COLOR[plan.phase]}>{plan.phase}</span>
              </div>
              <ol className="mt-2 flex flex-col gap-1 text-slate-ink-2">
                {state.events
                  .filter((event) => event.token === plan.token)
                  .map((event, index) => (
                    <li key={index} className="flex justify-between gap-3">
                      <span>{event.phase}</span>
                      <time>{utcTime(event.at)}</time>
                    </li>
                  ))}
              </ol>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
