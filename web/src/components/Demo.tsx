import type { ReactNode } from 'react'
import type { ApiError, ConfirmResult, DemoState, Preview, Snapshot } from '../api'
import { plural, weekRange } from '../format'
import SheetCard from './SheetCard'
import SlackCard from './SlackCard'
import { SEGMENT_TRACK, segment } from './segment'
import { Button, Icon, Pill, type Tone } from './ui'

const PROJECTS = [
  ['PORTAL', 'Northwind Portal'],
  ['BILL', 'Harbor Billing'],
] as const

interface Written {
  rows: number
  messages: number
}

/** What the latest approval of the current preview did. */
export interface Approval {
  result: ConfirmResult | null
  error: ApiError | null
  /** Set when the preview had already been approved. */
  repeat: { before: Written; after: Written } | null
}

export interface Problem {
  step: 1 | 2 | 3
  text: string
}

interface DemoProps {
  busy: boolean
  project: string
  snapshot: Snapshot | null
  preview: Preview | null
  approval: Approval | null
  state: DemoState
  problem: Problem | null
  /** Label of the simulated problem, or null when none is on. */
  simulating: string | null
  onProject: (key: string) => void
  onRefresh: () => void
  onPreview: () => void
  onApprove: () => void
  onReset: () => void
  onStopSimulating: () => void
}

export default function Demo(props: DemoProps) {
  const { busy, preview, approval, state, problem } = props
  const plan = preview && state.plans.find((p) => p.token === preview.approval_token)
  const phase = plan?.phase ?? null
  const actions = preview?.plan.actions ?? []
  const row = actions.find((a) => a.kind === 'append_status_row')?.row ?? null
  const message = actions.find((a) => a.kind === 'post_chat_message')?.message ?? null
  const wrote = (kind: string) => plan?.result?.results.some((r) => r.kind === kind && r.ok) ?? false
  const logged = wrote('append_status_row')
  const posted = wrote('post_chat_message')

  return (
    <>
      <div className="max-w-[760px]">
        <h1 className="text-[32px] leading-[1.15] font-semibold tracking-[-0.025em] sm:text-[40px]">
          Weekly project updates, drafted by <span className="whitespace-nowrap">AI —</span> approved by you.
        </h1>
        <p className="mt-4 max-w-[68ch] text-base text-ink-2">
          It reads this week&apos;s status from Jira or GitHub and prepares your Google Sheet row and Slack update.
          Nothing is posted until you click Approve.
        </p>
        <p className="mt-4 inline-block rounded-full border border-border bg-surface px-3 py-1 text-xs font-medium text-ink-2">
          Demo mode · Sample data · No sign-in required
        </p>
      </div>

      <section aria-labelledby="step-1" className="rounded-card border border-border bg-surface p-4 shadow-card sm:p-6">
        <StepHeader n={1} title="This week's status">
          <div role="group" aria-label="Project" className={`${SEGMENT_TRACK} max-sm:w-full`}>
            {PROJECTS.map(([key, name]) => (
              <button
                key={key}
                type="button"
                aria-pressed={props.project === key}
                onClick={() => props.project !== key && props.onProject(key)}
                className={segment(props.project === key)}
              >
                {name}
              </button>
            ))}
          </div>
          <Button busy={busy} onClick={props.onRefresh} className="max-sm:w-full">
            <Icon name="refresh" />
            Refresh status
          </Button>
        </StepHeader>
        <Status snapshot={props.snapshot} />
        <Alert problem={problem} step={1} />
      </section>

      <section aria-labelledby="step-2">
        <StepHeader n={2} title="Preview" hint="See the exact Slack message and spreadsheet row before anything is sent.">
          <Button
            variant={phase === 'pending' ? 'secondary' : 'primary'}
            busy={busy}
            onClick={props.onPreview}
            className="max-sm:w-full"
          >
            Preview weekly update
          </Button>
        </StepHeader>
        <Alert problem={problem} step={2} />
        <div className="mt-5 grid grid-cols-1 gap-5 lg:grid-cols-[5fr_7fr]">
          <SlackCard
            posted={state.messages}
            events={state.events}
            draft={
              message && plan && !posted
                ? { message, at: plan.created_at, unconfirmed: phase === 'partial' }
                : null
            }
          />
          <SheetCard
            headers={state.sheet.headers}
            rows={state.sheet.rows}
            pending={logged ? null : row}
            lastIsNew={logged}
          />
        </div>
        <p aria-live="polite" className="sr-only">
          {phase === 'pending' && !approval ? 'Preview ready. Nothing has been posted yet.' : ''}
        </p>
      </section>

      <section aria-labelledby="step-3" className="rounded-card border border-border bg-surface p-4 shadow-card sm:p-6">
        <StepHeader n={3} title="Approve" />
        <div aria-live="polite" className="mt-4">
          <ApproveMessage phase={phase} approval={approval} />
        </div>
        {props.simulating && (
          <p className="mt-3 flex flex-wrap items-center gap-x-2 text-sm text-ink-2">
            Simulating a problem: {props.simulating}.
            <button
              type="button"
              onClick={props.onStopSimulating}
              className="rounded-[4px] py-1 font-medium text-ink underline decoration-[#C9C8C4] underline-offset-4 hover:decoration-ink"
            >
              Stop simulating
            </button>
          </p>
        )}
        <Alert problem={problem} step={3} />
        <div className="mt-5 flex flex-col gap-3 sm:flex-row">
          <Button
            variant={phase === 'pending' ? 'primary' : 'secondary'}
            disabled={phase === null || phase === 'expired'}
            busy={busy}
            onClick={props.onApprove}
          >
            {phase === 'completed' || phase === 'partial' ? 'Approve again' : 'Approve & send update'}
          </Button>
          <Button busy={busy} onClick={props.onReset}>
            Reset demo
          </Button>
        </div>
      </section>
    </>
  )
}

function StepHeader({ n, title, hint, children }: { n: number; title: string; hint?: string; children?: ReactNode }) {
  return (
    <div className="flex flex-col gap-4 md:flex-row md:items-center md:justify-between">
      <div className="flex gap-3">
        <span
          aria-hidden
          className="flex size-7 shrink-0 items-center justify-center rounded-full bg-ink text-sm font-semibold text-white"
        >
          {n}
        </span>
        <div>
          <h2 id={`step-${n}`} className="text-xl leading-7 font-semibold tracking-[-0.01em]">
            <span className="sr-only">Step {n}: </span>
            {title}
          </h2>
          {hint && <p className="mt-1 text-sm text-ink-2">{hint}</p>}
        </div>
      </div>
      {children && <div className="flex flex-wrap items-center gap-3">{children}</div>}
    </div>
  )
}

function Status({ snapshot }: { snapshot: Snapshot | null }) {
  const counts = snapshot?.counts
  const tiles: Array<[string, Tone, number | undefined]> = [
    ['Done this week', 'green', counts?.done_in_period],
    ['In progress', 'blue', counts?.in_progress],
    ['To do', 'neutral', counts?.todo],
    ['Blocked', 'rose', counts?.blocked],
  ]
  return (
    <div className="mt-6 grid grid-cols-1 gap-6 xl:grid-cols-[7fr_5fr] xl:gap-8">
      <div>
        <p className="text-sm text-ink-2">
          {snapshot ? `Week of ${weekRange(snapshot.period.start, snapshot.period.end)}` : 'Loading this week…'}
        </p>
        <dl className="mt-3 grid grid-cols-2 gap-3 sm:grid-cols-4">
          {tiles.map(([label, tone, value]) => (
            <div key={label} className="flex flex-col-reverse items-start gap-2 rounded-control bg-section p-3.5">
              <dt>
                <Pill tone={tone}>{label}</Pill>
              </dt>
              <dd className="text-[32px] leading-9 font-semibold tracking-[-0.02em] tabular-nums">{value ?? '–'}</dd>
            </div>
          ))}
        </dl>
      </div>
      <div className="min-h-[112px]">
        <h3 className="text-sm text-ink-2">What&apos;s blocked</h3>
        {snapshot?.blockers.length === 0 && <p className="mt-3 text-[15px]">Nothing is blocked this week.</p>}
        <ul className="mt-3 divide-y divide-border border-y border-border empty:border-0">
          {snapshot?.blockers.map((item) => (
            <li key={item.key} className="py-2.5 text-[15px]">
              <span className="font-medium">{item.title}</span>
              <span className="text-ink-2"> — {item.blocked_reason ?? 'No reason given'}</span>
            </li>
          ))}
        </ul>
      </div>
    </div>
  )
}

const CALLOUT = {
  neutral: 'bg-section',
  amber: 'bg-[#FFFBEB]',
  green: 'bg-[#F0FDF4]',
  rose: 'bg-[#FFF1F2]',
}
const CALLOUT_TITLE = {
  neutral: 'text-ink',
  amber: 'text-[#92400E]',
  green: 'text-[#166534]',
  rose: 'text-[#9F1239]',
}

function Callout({ tone, title, children }: { tone: keyof typeof CALLOUT; title: string; children: ReactNode }) {
  return (
    <div className={`rounded-control p-4 ${CALLOUT[tone]}`}>
      <p className={`flex items-start gap-2 text-base font-semibold ${CALLOUT_TITLE[tone]}`}>
        {tone === 'green' && <Icon name="check" className="mt-1" />}
        {tone === 'rose' && <Icon name="alert" className="mt-1" />}
        {title}
      </p>
      <div className="mt-1 max-w-[75ch] space-y-1 text-sm text-ink-2">{children}</div>
    </div>
  )
}

function ApproveMessage({ phase, approval }: { phase: string | null; approval: Approval | null }) {
  if (phase === null) {
    return <p className="text-[15px] text-ink-2">Preview the update first. Then you can approve exactly what you saw.</p>
  }
  if (phase === 'expired') {
    return (
      <Callout tone="neutral" title="This preview has expired">
        <p>Nothing was sent. Preview the update again to approve it.</p>
      </Callout>
    )
  }
  if (approval?.error) {
    return (
      <Callout tone="rose" title="Nothing was sent or logged">
        <p>{approval.error.message}</p>
        <p>The same preview is still waiting, so you can approve it again.</p>
      </Callout>
    )
  }
  if (approval?.result) {
    const partial = approval.result.outcome === 'partial'
    return (
      <Callout
        tone={partial ? 'rose' : 'green'}
        title={
          partial
            ? 'The sheet was updated but Slack failed; it will not be retried automatically'
            : 'Sent to Slack and logged in Google Sheets'
        }
      >
        {approval.repeat ? (
          <Repeat repeat={approval.repeat} partial={partial} />
        ) : partial ? (
          approval.result.results.filter((r) => !r.ok).map((r) => <p key={r.kind}>{r.detail}</p>)
        ) : (
          <p>The message and row match the preview exactly. Try approving again: nothing will be sent twice.</p>
        )}
      </Callout>
    )
  }
  return (
    <Callout tone="amber" title="Nothing has been posted yet.">
      <p>Approving sends this exact message and row — nothing can change after preview.</p>
    </Callout>
  )
}

function Repeat({ repeat: { before, after }, partial }: { repeat: NonNullable<Approval['repeat']>; partial: boolean }) {
  return (
    <>
      <p className="font-medium text-ink">
        {partial ? 'Already closed' : 'Already sent'} — approving again did not post or log anything twice.
      </p>
      <p>
        Before: {plural(before.rows, 'row')}, {plural(before.messages, 'message')}. After: {plural(after.rows, 'row')},{' '}
        {plural(after.messages, 'message')}.
      </p>
    </>
  )
}

function Alert({ problem, step }: { problem: Problem | null; step: Problem['step'] }) {
  if (problem?.step !== step) return null
  return (
    <p role="alert" className="mt-4 rounded-control bg-[#FFF1F2] px-4 py-3 text-sm text-[#9F1239]">
      {problem.text}
    </p>
  )
}
