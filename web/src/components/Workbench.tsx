import type { ConfirmResult, PlanState, Preview, Project, Snapshot } from '../api'
import { statusOf, type Outcome } from '../outcome'
import { shortToken, time } from '../format'
import { Button, Empty, Panel, Pill } from './ui'

interface WorkbenchProps {
  busy: boolean
  preview: Preview | null
  previewPlan: PlanState | undefined
  confirmedToken: string | null
  last: Outcome | null
  onList: () => void
  onStatus: () => void
  onPreview: () => void
  onConfirm: () => void
  onReconfirm: () => void
}

export default function Workbench(props: WorkbenchProps) {
  const { busy, preview, previewPlan, confirmedToken, last } = props
  const canConfirm = preview !== null && previewPlan?.phase === 'pending'
  return (
    <Panel title="Workbench" className="flex flex-col gap-4">
      <div className="flex flex-wrap gap-2" role="group" aria-label="Tools">
        <Button disabled={busy} onClick={props.onList}>
          List Projects
        </Button>
        <Button disabled={busy} onClick={props.onStatus}>
          Get Project Status
        </Button>
        <Button variant={canConfirm ? 'secondary' : 'primary'} disabled={busy} onClick={props.onPreview}>
          Preview Status Update
        </Button>
        <Button variant={canConfirm ? 'primary' : 'secondary'} disabled={busy || !canConfirm} onClick={props.onConfirm}>
          Confirm Action
        </Button>
        <Button disabled={busy || confirmedToken === null} onClick={props.onReconfirm}>
          Re-confirm Token
        </Button>
      </div>

      <FrozenPreview preview={preview} plan={previewPlan} />
      <LastResult last={last} />
    </Panel>
  )
}

function FrozenPreview({ preview, plan }: { preview: Preview | null; plan: PlanState | undefined }) {
  if (!preview) {
    return (
      <div className="rounded-lg border border-dashed border-border p-4">
        <Empty>Preview a status update to see the exact row and message that confirm will write.</Empty>
      </div>
    )
  }
  const row = preview.plan.actions.find((a) => a.kind === 'append_status_row')
  const chat = preview.plan.actions.find((a) => a.kind === 'post_chat_message')
  return (
    <div className="flex flex-col gap-3 rounded-lg border border-border p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-[14px] font-semibold text-ink">Frozen preview · {preview.plan.project_key}</h3>
        {plan && <Pill kind={plan.phase} />}
      </div>
      <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-1 text-[12px]">
        <dt className="text-ink-muted">token</dt>
        <dd className="font-mono break-all text-ink" title={preview.approval_token}>
          {shortToken(preview.approval_token)}
        </dd>
        <dt className="text-ink-muted">expires</dt>
        <dd className="font-mono text-ink">{time(preview.expires_at)}</dd>
      </dl>
      {row && row.kind === 'append_status_row' && (
        <div className="min-w-0">
          <div className="mb-1 text-[12px] text-ink-muted">
            Sheet row → <span className="font-mono">{row.spreadsheet_id}</span>
          </div>
          <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-0.5 rounded-lg bg-canvas p-3 font-mono text-[12px]">
            {Object.entries(row.row).map(([key, value]) => (
              <div key={key} className="contents">
                <dt className="text-ink-muted">{key}</dt>
                <dd className="break-words text-ink">{String(value) || '—'}</dd>
              </div>
            ))}
          </dl>
        </div>
      )}
      {chat && chat.kind === 'post_chat_message' && (
        <div className="min-w-0">
          <div className="mb-1 text-[12px] text-ink-muted">
            Slack text → <span className="font-mono">{chat.message.channel_id}</span>
          </div>
          <pre className="rounded-lg bg-canvas p-3 font-sans text-[14px] whitespace-pre-wrap break-words text-ink">
            {chat.message.text}
          </pre>
        </div>
      )}
    </div>
  )
}

function LastResult({ last }: { last: Outcome | null }) {
  if (!last) return null
  return (
    <div className="flex flex-col gap-2 rounded-lg border border-border p-4" aria-live="polite">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="font-mono text-[14px] font-medium text-ink">{last.tool}</h3>
        <Pill kind={statusOf(last)} />
      </div>
      <ResultBody last={last} />
    </div>
  )
}

function ResultBody({ last }: { last: Outcome }) {
  if ('error' in last) {
    return (
      <p className="text-[14px] text-ink-2">
        <span className="font-mono text-[12px] text-ink-muted">{last.error.code}</span> {last.error.message}
      </p>
    )
  }
  switch (last.tool) {
    case 'list_projects':
      return (
        <ul className="text-[14px] text-ink-2">
          {(last.result as Project[]).map((p) => (
            <li key={p.key}>
              <span className="font-mono text-ink">{p.key}</span> {p.name}
            </li>
          ))}
        </ul>
      )
    case 'get_project_status': {
      const snap = last.result as Snapshot
      const cells: Array<[string, number]> = [
        ['To do', snap.counts.todo],
        ['In progress', snap.counts.in_progress],
        ['Blocked', snap.counts.blocked],
        ['Done', snap.counts.done_in_period],
        ['Open', snap.counts.open_count],
      ]
      return (
        <div className="flex flex-col gap-2">
          <p className="text-[12px] text-ink-muted">
            {snap.project.name} · week{' '}
            <span className="font-mono">
              {snap.period.start} → {snap.period.end}
            </span>
          </p>
          <dl className="grid grid-cols-5 gap-2">
            {cells.map(([label, value]) => (
              <div key={label} className="min-w-0 rounded-lg bg-canvas p-2">
                <dt className="truncate text-[12px] text-ink-muted">{label}</dt>
                <dd className="font-mono text-[16px] font-medium text-ink">{value}</dd>
              </div>
            ))}
          </dl>
        </div>
      )
    }
    case 'preview_status_update':
      return <p className="text-[14px] text-ink-2">Plan stored. Nothing has been written. Confirm runs exactly this plan.</p>
    case 'confirm_action': {
      const result = last.result as ConfirmResult
      return (
        <ul className="flex flex-col gap-2">
          {result.results.map((r, index) => (
            <li key={index} className="text-[14px] text-ink-2">
              <span className="font-mono text-[12px] text-ink-muted">
                {r.kind} · {r.ok ? 'ok' : 'failed'}
              </span>
              <p className="break-words">{r.detail}</p>
            </li>
          ))}
        </ul>
      )
    }
    default:
      return null
  }
}
