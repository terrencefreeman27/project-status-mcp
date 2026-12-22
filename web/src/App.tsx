import { useCallback, useEffect, useRef, useState } from 'react'
import {
  EMPTY_STATE,
  call,
  fetchState,
  type ConfirmResult,
  type DemoResponse,
  type DemoState,
  type Endpoint,
  type FailureMode,
  type Preview,
  type Project,
  type Snapshot,
  type TraceStep,
} from './api'
import Graph from './components/Graph'
import HowItWorks from './components/HowItWorks'
import Inspector, { type Run } from './components/Inspector'
import Workbench from './components/Workbench'
import { Button } from './components/ui'
import { statusOf, type Outcome } from './outcome'
import { openView, useView, type View } from './view'

const STEP_MS = 150

const FAILURE_MODES: Array<[FailureMode, string]> = [
  ['normal', 'Normal'],
  ['slack_error', 'Slack Error'],
  ['mid_confirm_crash', 'Mid-Confirm Crash'],
  ['sheets_error', 'Sheets Error'],
]

const VIEWS: Array<[View, string]> = [
  ['demo', 'Live Demo'],
  ['how-it-works', 'How It Works'],
]

function prefersReducedMotion(): boolean {
  return window.matchMedia('(prefers-reduced-motion: reduce)').matches
}

export default function App() {
  const [project, setProject] = useState('PORTAL')
  const [failureMode, setFailureMode] = useState<FailureMode>('normal')
  const [session, setSession] = useState<unknown>(null)
  const [state, setState] = useState<DemoState>(EMPTY_STATE)
  const [steps, setSteps] = useState<TraceStep[]>([])
  const [revealed, setRevealed] = useState(0)
  const [runs, setRuns] = useState<Run[]>([])
  const [preview, setPreview] = useState<Preview | null>(null)
  const [confirmedToken, setConfirmedToken] = useState<string | null>(null)
  const [last, setLast] = useState<Outcome | null>(null)
  const [busy, setBusy] = useState(false)
  const [bridgeError, setBridgeError] = useState<string | null>(null)
  const nextRun = useRef(1)
  const view = useView()
  const demoToggle = useRef<HTMLButtonElement>(null)

  useEffect(() => {
    document.title = `project-status-mcp · ${view === 'demo' ? 'live demo' : 'how it works'}`
  }, [view])

  useEffect(() => {
    fetchState()
      .then((data) => {
        setState(data.state)
        setSession(data.session)
      })
      .catch((error: Error) => setBridgeError(error.message))
  }, [])

  // Light the traced path one step at a time. Nothing loops at rest.
  useEffect(() => {
    if (revealed >= steps.length) return
    const timer = window.setTimeout(() => setRevealed((n) => n + 1), STEP_MS)
    return () => window.clearTimeout(timer)
  }, [revealed, steps])

  const showTrace = useCallback((trace: TraceStep[]) => {
    setSteps(trace)
    setRevealed(prefersReducedMotion() ? trace.length : 0)
  }, [])

  const run = useCallback(
    async <R,>(tool: string, endpoint: Endpoint, args: Record<string, unknown>): Promise<DemoResponse<R> | null> => {
      setBusy(true)
      try {
        const data = await call<R>(endpoint, { ...args, session })
        setBridgeError(null)
        setSession(data.session)
        setState(data.state)
        showTrace(data.trace)
        const outcome: Outcome = data.error
          ? { tool, error: data.error, status: errorStatus(tool, args, data) }
          : ({ tool, result: data.result } as Outcome)
        setLast(outcome)
        const total = data.trace.reduce((max, s) => Math.max(max, s.start_ms + s.duration_ms), 0)
        const id = nextRun.current++
        setRuns((previous) => [
          {
            id,
            tool,
            status: statusOf(outcome),
            at: new Date().toISOString(),
            totalMs: total,
            steps: data.trace,
            request: { method: 'POST', path: `/api/demo/${endpoint}`, body: { ...args, session: '…omitted' } },
            response: { result: data.result, error: data.error },
          },
          ...previous.slice(0, 24),
        ])
        return data
      } catch (error) {
        setBridgeError((error as Error).message)
        return null
      } finally {
        setBusy(false)
      }
    },
    [session, showTrace],
  )

  const onPreview = async () => {
    const data = await run<Preview>('preview_status_update', 'preview', { project_key: project })
    if (data?.result) setPreview(data.result)
  }

  const confirm = async (token: string) => {
    const data = await run<ConfirmResult>('confirm_action', 'confirm', {
      approval_token: token,
      failure_mode: failureMode,
    })
    if (data) setConfirmedToken(token)
  }

  const onReset = async () => {
    setBusy(true)
    try {
      const data = await call('reset', {})
      setSession(data.session)
      setState(data.state)
      setSteps([])
      setRevealed(0)
      setRuns([])
      setPreview(null)
      setConfirmedToken(null)
      setLast(null)
      setBridgeError(null)
    } catch (error) {
      setBridgeError((error as Error).message)
    } finally {
      setBusy(false)
    }
  }

  const previewPlan = preview ? state.plans.find((p) => p.token === preview.approval_token) : undefined

  return (
    <div className="mx-auto flex min-h-screen max-w-[1600px] flex-col gap-4 px-4 py-4 sm:px-6 sm:py-6">
      <header className="flex flex-col gap-3 rounded-lg border border-border bg-surface p-4 shadow-card lg:flex-row lg:items-center lg:justify-between">
        <div className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-2">
          <h1 className="text-[20px] leading-7 font-semibold text-ink">project-status-mcp</h1>
          <span className="rounded-full bg-badge-bg px-2 py-0.5 font-mono text-[12px] text-badge-fg">
            DEMO MODE · 0 API KEYS
          </span>
          <div role="group" aria-label="View" className="flex">
            {VIEWS.map(([id, label]) => (
              <button
                key={id}
                ref={id === 'demo' ? demoToggle : undefined}
                type="button"
                aria-pressed={view === id}
                onClick={() => openView(id)}
                className="relative -ml-px h-[32px] border border-border bg-surface px-[12px] text-[14px] font-medium whitespace-nowrap text-ink-2 transition-colors duration-150 first:ml-0 first:rounded-l-[8px] last:rounded-r-[8px] hover:bg-canvas focus-visible:z-20 aria-pressed:z-10 aria-pressed:border-tool aria-pressed:bg-badge-bg aria-pressed:text-badge-fg"
              >
                {label}
              </button>
            ))}
          </div>
        </div>
        {/* These only drive the demo. On wide screens they keep their space so the top bar does not jump. */}
        <div className={`flex flex-wrap items-end gap-2 ${view === 'demo' ? '' : 'max-lg:hidden lg:invisible'}`}>
          <Field label="Project" id="project">
            <select
              id="project"
              value={project}
              disabled={busy}
              onChange={(e) => setProject(e.target.value)}
              className="h-8 rounded-lg border border-border bg-surface px-2 text-[14px] text-ink"
            >
              <option value="PORTAL">PORTAL · Northwind Portal</option>
              <option value="BILL">BILL · Harbor Billing</option>
            </select>
          </Field>
          <Field label="Failure mode" id="failure-mode">
            <select
              id="failure-mode"
              value={failureMode}
              disabled={busy}
              onChange={(e) => setFailureMode(e.target.value as FailureMode)}
              className="h-8 rounded-lg border border-border bg-surface px-2 text-[14px] text-ink"
            >
              {FAILURE_MODES.map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          </Field>
          <Button disabled={busy} onClick={onReset}>
            Reset
          </Button>
        </div>
      </header>

      {/* Hidden, not unmounted, so demo state survives a switch. Not display: none, because the graph
          would fit itself to a zero-size canvas. The negative margin cancels the page gap. */}
      <div className={`flex flex-col gap-4 ${view === 'demo' ? '' : 'invisible -mb-4 h-0 overflow-hidden'}`}>
        {bridgeError && (
          <p role="alert" className="rounded-lg border border-border bg-surface p-3 text-[14px] text-[#9F1239]">
            {bridgeError} Start the bridge with the commands in docs/DEMO.md.
          </p>
        )}

        <main className="grid grid-cols-1 gap-4 xl:grid-cols-[3fr_2fr]">
          <div className="min-w-0 xl:col-start-2 xl:row-start-1">
            <Workbench
              busy={busy}
              preview={preview}
              previewPlan={previewPlan}
              confirmedToken={confirmedToken}
              last={last}
              onList={() => void run<Project[]>('list_projects', 'list-projects', {})}
              onStatus={() => void run<Snapshot>('get_project_status', 'get-status', { project_key: project })}
              onPreview={() => void onPreview()}
              onConfirm={() => preview && void confirm(preview.approval_token)}
              onReconfirm={() => confirmedToken && void confirm(confirmedToken)}
            />
          </div>
          <section
            aria-label="Architecture graph"
            className="min-w-0 overflow-hidden rounded-lg border border-border bg-canvas shadow-card sm:h-[400px] xl:col-start-1 xl:row-start-1 xl:h-auto xl:min-h-[520px]"
          >
            <Graph steps={steps} revealed={revealed} />
          </section>
        </main>

        <Inspector runs={runs} state={state} />
      </div>

      {view === 'how-it-works' && (
        <HowItWorks
          onTryDemo={() => {
            openView('demo')
            demoToggle.current?.focus()
          }}
        />
      )}
    </div>
  )
}

function errorStatus(tool: string, args: Record<string, unknown>, data: DemoResponse): Run['status'] {
  if (tool !== 'confirm_action') return 'error'
  const token = args.approval_token
  const mine = data.state.events.filter((e) => e.token === token)
  return mine.at(-1)?.phase === 'released' ? 'released' : 'error'
}

function Field({ label, id, children }: { label: string; id: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-col gap-1">
      <label htmlFor={id} className="text-[12px] text-ink-muted">
        {label}
      </label>
      {children}
    </div>
  )
}
