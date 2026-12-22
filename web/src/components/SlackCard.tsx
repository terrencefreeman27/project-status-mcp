import type { ReactNode } from 'react'
import type { ApprovalEvent, ChatMessage } from '../api'
import { localTime, plural } from '../format'
import { Icon, Pill } from './ui'

const SHOWN = 3

interface SlackCardProps {
  posted: ChatMessage[]
  events: ApprovalEvent[]
  /** The previewed message, until it appears in `posted`. */
  draft: { message: ChatMessage; at: string; unconfirmed: boolean } | null
}

export default function SlackCard({ posted, events, draft }: SlackCardProps) {
  const channel = (draft?.message ?? posted.at(-1))?.channel_id.replace(/^#/, '') ?? 'demo-channel'
  // A message is posted exactly when a plan completes, so the two lists end together.
  const times = events.filter((e) => e.phase === 'completed').map((e) => e.at)
  const visible = posted.slice(-SHOWN)
  return (
    <section
      aria-label="Slack preview"
      className="flex min-w-0 flex-col overflow-hidden rounded-card border border-border bg-surface shadow-card"
    >
      <header className="flex items-center justify-between gap-3 border-b border-border px-4 py-3">
        <h3 className="flex min-w-0 items-center gap-2 text-sm font-semibold">
          <Icon name="hash" className="text-[#7C3AED]" />
          <span className="truncate">#{channel}</span>
          <span className="font-normal text-ink-2">Slack</span>
        </h3>
        <span className="shrink-0 text-xs text-ink-2">{plural(posted.length, 'message')} posted</span>
      </header>

      {!draft && posted.length === 0 ? (
        <p className="m-auto max-w-[32ch] px-6 py-12 text-center text-sm text-ink-2">
          Preview the update to see exactly what will be sent.
        </p>
      ) : (
        <div className="flex flex-col gap-5 p-4">
          {posted.length > SHOWN && (
            <p className="text-xs text-ink-2">{plural(posted.length - SHOWN, 'earlier message')} not shown</p>
          )}
          {visible.map((message, index) => (
            <Message key={posted.length - visible.length + index} message={message} at={times.at(index - visible.length)}>
              <Pill tone="green">Posted to #{message.channel_id.replace(/^#/, '')}</Pill>
            </Message>
          ))}
          {draft && (
            <Message message={draft.message} at={draft.at}>
              {draft.unconfirmed ? (
                <Pill tone="rose">Slack failed — not confirmed</Pill>
              ) : (
                <Pill tone="amber">Draft — not sent yet</Pill>
              )}
            </Message>
          )}
        </div>
      )}
    </section>
  )
}

function Message({ message, at, children }: { message: ChatMessage; at: string | undefined; children: ReactNode }) {
  return (
    <article className="flex animate-settle gap-3">
      <span aria-hidden className="flex size-9 shrink-0 items-center justify-center rounded-control bg-ink text-white">
        <Icon name="check" />
      </span>
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-x-2">
          <span className="text-[15px] font-semibold">Project Status</span>
          <span className="rounded-[4px] bg-track px-1 text-xs font-medium text-ink-2">APP</span>
          {at && <time className="text-xs text-ink-2">{localTime(at)}</time>}
        </div>
        <p className="mt-0.5 mb-3 text-[15px] leading-6 break-words whitespace-pre-wrap" data-testid="slack-text">
          {message.text}
        </p>
        {children}
      </div>
    </article>
  )
}
