import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import {
  EMPTY_STATE,
  FAILURE_MODES,
  call,
  type ConfirmResult,
  type DemoResponse,
  type DemoState,
  type Endpoint,
  type FailureMode,
  type Preview,
  type Project,
  type Snapshot,
} from './api'
import Demo, { type Approval, type Problem } from './components/Demo'
import HowItWorks from './components/HowItWorks'
import UnderTheHood, { type Run } from './components/UnderTheHood'
import { SEGMENT_TRACK, segment } from './components/segment'
import { Icon } from './components/ui'
import { openView, useView, type View } from './view'

const VIEWS: Array<[View, string]> = [
  ['demo', 'Live Demo'],
  ['how-it-works', 'How It Works'],
]

const MAX_RUNS = 25

export default function App() {
  const view = useView()
  const [hoodOpen, setHoodOpen] = useState(false)
  const [project, setProject] = useState('PORTAL')
  const [snapshot, setSnapshot] = useState<Snapshot | null>(null)
  const [preview, setPreview] = useState<Preview | null>(null)
  const [approval, setApproval] = useState<Approval | null>(null)
  const [state, setState] = useState<DemoState>(EMPTY_STATE)
  const [runs, setRuns] = useState<Run[]>([])
  const [failureMode, setFailureMode] = useState<FailureMode>('normal')
  const [problem, setProblem] = useState<Problem | null>(null)
  const [inFlight, setInFlight] = useState(0)

  // The browser carries the demo session, so calls run one at a time and each sends the last answer's session.
  const session = useRef<unknown>(null)
  const queue = useRef<Promise<unknown>>(Promise.resolve())
  const nextRun = useRef(1)
  const hoodToggle = useRef<HTMLButtonElement>(null)
  const demoTab = useRef<HTMLAnchorElement>(null)
  const shownView = useRef(view)

  useLayoutEffect(() => {
    document.title = `project-status-mcp · ${view === 'demo' ? 'Live demo' : 'How it works'}`
    if (shownView.current !== view) window.scrollTo(0, 0)
    shownView.current = view
  }, [view])

  const send = useCallback(
    <R,>(step: Problem['step'], endpoint: Endpoint, args: Record<string, unknown>): Promise<DemoResponse<R> | null> => {
      const task = queue.current.then(async () => {
        setInFlight((n) => n + 1)
        try {
          const data = await call<R>(endpoint, endpoint === 'reset' ? {} : { ...args, session: session.current })
          session.current = data.session
          setState(data.state)
          setProblem(null)
          return data
        } catch (error) {
          setProblem({
            step,
            text: `The demo did not respond (${(error as Error).message}). Wait a moment, then try again.`,
          })
          return null
        } finally {
          setInFlight((n) => n - 1)
        }
      })
      queue.current = task
      return task
    },
    [],
  )

  const runTool = useCallback(
    async <R,>(tool: string, step: Problem['step'], endpoint: Endpoint, args: Record<string, unknown>) => {
      const data = await send<R>(step, endpoint, args)
      if (!data) return null
      const { result, error, trace, state: after } = data
      const token = args.approval_token ?? (result as { approval_token?: string } | null)?.approval_token
      const run: Run = {
        id: nextRun.current++,
        tool,
        ok: error === null,
        at: new Date().toISOString(),
        token: typeof token === 'string' ? token : null,
        trace,
        request: { method: 'POST', path: `/api/demo/${endpoint}`, body: { ...args, session: '(omitted)' } },
        response: { result, error, trace, state: after, session: '(omitted)' },
      }
      setRuns((previous) => [run, ...previous].slice(0, MAX_RUNS))
      // An approval explains its own error in step 3.
      if (error && endpoint !== 'confirm') setProblem({ step, text: error.message })
      return data
    },
    [send],
  )

  const loadStatus = useCallback(
    async (key: string) => {
      const data = await runTool<Snapshot>('get_project_status', 1, 'get-status', { project_key: key })
      if (data?.result) setSnapshot(data.result)
    },
    [runTool],
  )

  useEffect(() => {
    void queue.current.then(() => loadStatus('PORTAL'))
  }, [loadStatus])

  const switchProject = (key: string) => {
    setProject(key)
    setPreview(null)
    setApproval(null)
    void loadStatus(key)
  }

  const previewUpdate = async () => {
    const data = await runTool<Preview>('preview_status_update', 2, 'preview', { project_key: project })
    if (!data?.result) return
    setPreview(data.result)
    setApproval(null)
  }

  const approve = async () => {
    if (!preview) return
    const token = preview.approval_token
    const plan = state.plans.find((p) => p.token === token)
    const count = (s: DemoState) => ({ rows: s.sheet.rows.length, messages: s.messages.length })
    const data = await runTool<ConfirmResult>('confirm_action', 3, 'confirm', {
      approval_token: token,
      failure_mode: failureMode,
    })
    if (!data) return
    setApproval({
      result: data.result,
      error: data.error,
      repeat: plan?.result ? { before: count(state), after: count(data.state) } : null,
    })
  }

  const reset = async () => {
    if (!(await send(3, 'reset', {}))) return
    setRuns([])
    setPreview(null)
    setApproval(null)
    setFailureMode('normal')
  }

  const closeHood = () => {
    setHoodOpen(false)
    hoodToggle.current?.focus()
  }

  const busy = inFlight > 0

  return (
    <>
      <header className="z-20 border-b border-border bg-canvas sm:sticky sm:top-0">
        <div className="mx-auto flex max-w-[1200px] flex-wrap items-center justify-between gap-x-6 gap-y-3 px-4 py-3 sm:h-16 sm:flex-nowrap sm:px-6 sm:py-0">
          <span className="text-[15px] font-semibold tracking-[-0.01em]">project-status-mcp</span>
          <nav aria-label="View" className={`${SEGMENT_TRACK} max-sm:order-last max-sm:w-full`}>
            {VIEWS.map(([id, label]) => (
              <a
                key={id}
                ref={id === 'demo' ? demoTab : undefined}
                href={`#${id}`}
                aria-current={view === id ? 'page' : undefined}
                className={segment(view === id)}
              >
                {label}
              </a>
            ))}
          </nav>
          {/* Keeps its space on How It Works so the bar does not jump. */}
          <button
            ref={hoodToggle}
            type="button"
            aria-pressed={hoodOpen}
            onClick={() => setHoodOpen(!hoodOpen)}
            className={`flex h-9 items-center gap-2 rounded-control border px-3 text-sm font-medium transition-colors duration-150 ${
              hoodOpen
                ? 'border-slate bg-slate text-white hover:bg-slate-raised'
                : 'border-border bg-surface text-ink hover:bg-section'
            } ${view === 'demo' ? '' : 'invisible'}`}
          >
            <Icon name="code" />
            Under the hood
          </button>
        </div>
      </header>

      {/* Hidden, not unmounted, so the demo survives a tab switch. */}
      <div hidden={view !== 'demo'}>
        <main className="mx-auto flex max-w-[1200px] flex-col gap-10 px-4 pt-8 pb-16 sm:px-6 sm:pt-12">
          <Demo
            busy={busy}
            project={project}
            snapshot={snapshot?.project.key === project ? snapshot : null}
            preview={preview?.plan.project_key === project ? preview : null}
            approval={approval}
            state={state}
            problem={problem}
            simulating={failureMode === 'normal' ? null : FAILURE_MODES[failureMode]}
            onProject={switchProject}
            onRefresh={() => void loadStatus(project)}
            onPreview={() => void previewUpdate()}
            onApprove={() => void approve()}
            onReset={() => void reset()}
            onStopSimulating={() => setFailureMode('normal')}
          />
        </main>
        {hoodOpen && (
          <UnderTheHood
            busy={busy}
            runs={runs}
            state={state}
            failureMode={failureMode}
            onFailureMode={setFailureMode}
            onListProjects={() => void runTool<Project[]>('list_projects', 1, 'list-projects', {})}
            onClose={closeHood}
          />
        )}
      </div>

      {view === 'how-it-works' && (
        <HowItWorks
          onTryDemo={() => {
            openView('demo')
            demoTab.current?.focus()
          }}
        />
      )}
    </>
  )
}
