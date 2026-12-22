import { useEffect, useState, type ReactNode } from 'react'
import { Button, Panel } from './ui'

// Facts on this page come from README.md, docs/TIMING.md, and .env.example. Keep them in step.

const INSTALL = `python3 -m venv .venv
.venv/bin/pip install -e .`

const DEMO_CONFIG = `{
  "mcpServers": {
    "project-status": {
      "command": "/absolute/path/to/project-status-mcp/.venv/bin/python",
      "args": ["-m", "project_status"],
      "cwd": "/absolute/path/to/project-status-mcp"
    }
  }
}`

const GITHUB_CONFIG = `{
  "mcpServers": {
    "project-status": {
      "command": "/absolute/path/to/project-status-mcp/.venv/bin/python",
      "args": ["-m", "project_status"],
      "cwd": "/absolute/path/to/project-status-mcp",
      "env": {
        "STATUS_MODE": "live",
        "STATUS_TRACKER": "github",
        "GITHUB_REPOS": "owner/repo",
        "GOOGLE_SERVICE_ACCOUNT_FILE": "./service-account.json",
        "SHEETS_SPREADSHEET_ID": "your-spreadsheet-id",
        "SLACK_BOT_TOKEN": "xoxb-your-bot-token",
        "SLACK_CHANNEL_ID": "C0123456789"
      }
    }
  }
}`

const CONFIG_FILES = [
  ['Claude Desktop', 'claude_desktop_config.json'],
  ['Claude Code', '.mcp.json'],
  ['Cursor', '.cursor/mcp.json'],
] as const

const REFERENCE = [
  {
    title: '4 tools',
    items: [
      ['list_projects', 'Names the projects this server may report on.'],
      ['get_project_status', 'Counts and lists one project for one Monday-to-Sunday week.'],
      [
        'preview_status_update',
        'Builds the spreadsheet row and the chat text, stores that plan, and returns a token. It does not write.',
      ],
      [
        'confirm_action',
        'Runs the stored plan, or returns the result already stored. The only argument is the token.',
      ],
    ],
  },
  {
    title: '3 resources',
    items: [
      ['status://projects', 'The projects, sorted by key.'],
      [
        'status://approvals',
        'Every stored plan, oldest first: token, phase, project, week, expiry, and the outcome once it is finished.',
      ],
      ['status://audit/{token}', 'The stored plan and result for one token. An unknown token is an error.'],
    ],
  },
  {
    title: '2 prompts',
    items: [
      ['weekly-status-brief', 'A summary, then a preview, then a stop until a person approves.'],
      ['blocker-escalation', 'A draft message about blocked and overdue items. Nothing is posted.'],
    ],
  },
] as const

const LATENCY = [
  ['list_projects', '0.43', '0.55'],
  ['get_project_status', '0.96', '1.08'],
  ['preview_status_update', '1.28', '1.44'],
  ['confirm_action', '0.45', '0.53'],
  ['preview + confirm', '1.72', '1.95'],
  ['status://projects', '0.32', '0.38'],
  ['status://approvals', '0.40', '0.47'],
  ['status://audit/{token}', '0.48', '0.62'],
] as const

export default function HowItWorks({ onTryDemo }: { onTryDemo: () => void }) {
  return (
    // The root font size is 14px, so rem-based spacing runs small. Pin DESIGN.md's 4px scale and 8px radius here.
    <main className="flex flex-col gap-4 [--radius-lg:8px] [--spacing:4px]">
      <Panel title="What it solves">
        <Prose>
          An AI assistant can read a project tracker and draft the weekly update, but letting it write straight to Slack
          and Google Sheets is risky. This server splits every write into preview, human approval, and confirm. Preview
          stores the exact row and message and returns a token. Confirm runs only that stored plan, and a second confirm
          with the same token returns the stored result without writing again.
        </Prose>
      </Panel>

      <Panel title="How the 3-step flow works">
        <ol className="mb-4 grid grid-cols-1 gap-4 lg:grid-cols-3">
          <Step n={1} title="Read" accent="bg-tracker" tools={['list_projects', 'get_project_status']}>
            Looks up projects and one week of status. No approval needed.
          </Step>
          <Step n={2} title="Preview" accent="bg-store" tools={['preview_status_update']}>
            Builds the row and chat text, stores the plan, and returns a token. Writes nothing.
          </Step>
          <Step n={3} title="Confirm" accent="bg-log" tools={['confirm_action']}>
            Runs the stored plan once, after a person approves it. A retry returns the same result.
          </Step>
        </ol>
        <Button variant="primary" onClick={onTryDemo}>
          Try the live demo
        </Button>
      </Panel>

      <Panel title="How to use it with your AI">
        <div className="flex flex-col gap-6">
          <div className="flex flex-col gap-2">
            <Subtitle>1. Install from the repository root</Subtitle>
            <pre className="rounded-lg border border-border bg-canvas p-3 font-mono text-[12px] leading-5 break-words whitespace-pre-wrap text-ink">
              {INSTALL}
            </pre>
          </div>

          <div className="flex flex-col gap-2">
            <Subtitle>2. Add one of these to your AI client&apos;s MCP config</Subtitle>
            <Prose>Replace the absolute paths with your own. The client starts the server for you.</Prose>
            <dl className="flex flex-col gap-x-6 gap-y-1 text-[14px] sm:flex-row sm:flex-wrap">
              {CONFIG_FILES.map(([client, file]) => (
                <div key={client} className="flex flex-wrap gap-x-2">
                  <dt className="text-ink-2">{client}</dt>
                  <dd>
                    <Code>{file}</Code>
                  </dd>
                </div>
              ))}
            </dl>
          </div>

          <div className="grid grid-cols-1 gap-6 xl:grid-cols-2 xl:gap-4">
            <ConfigBlock title="Demo mode" text={DEMO_CONFIG}>
              Sample data, no API keys. Leave <Code>STATUS_MODE</Code> unset, or set it to <Code>demo</Code>.
            </ConfigBlock>
            <ConfigBlock title="GitHub Issues tracker" text={GITHUB_CONFIG}>
              Live mode, reading issues through GitHub&apos;s free REST API. Public repos need no{' '}
              <Code>GITHUB_TOKEN</Code> (60 requests/hour limit). Posting to Google Sheets and Slack still needs your own
              Sheets and Slack values from <Code>.env.example</Code>, and live mode does not start without them.
            </ConfigBlock>
          </div>

          <div className="grid grid-cols-1 gap-6 xl:grid-cols-3 xl:gap-4">
            {REFERENCE.map(({ title, items }) => (
              <div key={title} className="flex min-w-0 flex-col gap-2">
                <Subtitle>{title}</Subtitle>
                <dl className="divide-y divide-border rounded-lg border border-border">
                  {items.map(([name, description]) => (
                    <div key={name} className="grid gap-x-4 gap-y-1 px-3 py-2 sm:grid-cols-[180px_1fr] xl:grid-cols-1">
                      <dt>
                        <Code>{name}</Code>
                      </dt>
                      <dd className="text-[14px] text-ink-2">{description}</dd>
                    </div>
                  ))}
                </dl>
              </div>
            ))}
          </div>
        </div>
      </Panel>

      <Panel title="Architecture & measured latency">
        <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
          <Prose>
            The server is hexagonal: tools call services, services call four ports (<Code>Tracker</Code>,{' '}
            <Code>StatusLog</Code>, <Code>Chat</Code>, <Code>ApprovalStore</Code>), and adapters implement the ports. The
            adapters are demo memory, Jira, GitHub Issues, Google Sheets, Slack, and SQLite. Swapping the tracker does not
            change the tools.
          </Prose>
          <LatencyTable />
        </div>
      </Panel>
    </main>
  )
}

function Prose({ children }: { children: ReactNode }) {
  return <p className="max-w-[72ch] text-[14px] text-ink-2">{children}</p>
}

function Subtitle({ children }: { children: ReactNode }) {
  return <h3 className="text-[14px] font-semibold text-ink">{children}</h3>
}

function Code({ children }: { children: ReactNode }) {
  return <code className="font-mono text-[12px] break-words text-ink">{children}</code>
}

interface StepProps {
  n: number
  title: string
  accent: string
  tools: string[]
  children: ReactNode
}

function Step({ n, title, accent, tools, children }: StepProps) {
  return (
    <li className="relative flex min-w-0 flex-col gap-2 overflow-hidden rounded-lg border border-border bg-surface py-3 pr-3 pl-4">
      <span aria-hidden className={`absolute inset-y-0 left-0 w-[3px] ${accent}`} />
      <h3 className="text-[14px] font-semibold text-ink">
        <span className="font-mono font-medium text-ink-muted">{n}</span> {title}
      </h3>
      <div className="flex flex-wrap gap-x-3">
        {tools.map((tool) => (
          <Code key={tool}>{tool}</Code>
        ))}
      </div>
      <p className="text-[14px] text-ink-2">{children}</p>
    </li>
  )
}

function ConfigBlock({ title, text, children }: { title: string; text: string; children: ReactNode }) {
  return (
    <div className="flex min-w-0 flex-col gap-2">
      <div className="flex items-center justify-between gap-2">
        <Subtitle>{title}</Subtitle>
        <CopyButton text={text} label={`${title} config`} />
      </div>
      <p className="max-w-[72ch] text-[14px] text-ink-2">{children}</p>
      <pre
        tabIndex={0}
        role="region"
        aria-label={`${title} config`}
        className="overflow-x-auto rounded-lg bg-code-bg p-3 font-mono text-[12px] leading-5 text-code-fg"
      >
        {text}
      </pre>
    </div>
  )
}

function CopyButton({ text, label }: { text: string; label: string }) {
  const [message, setMessage] = useState('')

  useEffect(() => {
    if (!message) return
    const timer = window.setTimeout(() => setMessage(''), 2000)
    return () => window.clearTimeout(timer)
  }, [message])

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text)
      setMessage('Copied')
    } catch {
      setMessage('Copy failed. Select the text instead.')
    }
  }

  return (
    <div className="flex items-center gap-2">
      <span aria-live="polite" className="text-[12px] text-ink-2">
        {message}
      </span>
      <Button onClick={() => void copy()}>
        Copy<span className="sr-only"> {label}</span>
      </Button>
    </div>
  )
}

/** Explicit roles keep the table semantics when the rows stack under 640px. */
function LatencyTable() {
  return (
    <div className="min-w-0">
      <table role="table" aria-describedby="latency-note" className="block w-full rounded-lg border border-border text-left sm:table sm:border-separate sm:border-spacing-0">
        <thead role="rowgroup" className="sr-only sm:not-sr-only sm:table-header-group">
          <tr role="row" className="text-[12px] text-ink-muted">
            <th role="columnheader" scope="col" className="px-3 py-2 font-medium">
              Call
            </th>
            <th role="columnheader" scope="col" className="px-3 py-2 text-right font-medium">
              p50 ms
            </th>
            <th role="columnheader" scope="col" className="px-3 py-2 text-right font-medium">
              p95 ms
            </th>
          </tr>
        </thead>
        <tbody role="rowgroup" className="block divide-y divide-border sm:table-row-group sm:divide-y-0">
          {LATENCY.map(([call, p50, p95]) => (
            <tr role="row" key={call} className="flex flex-wrap gap-x-4 px-3 py-2 sm:table-row">
              <th role="rowheader" scope="row" className="w-full text-[12px] font-normal sm:w-auto sm:border-t sm:border-border sm:px-3 sm:py-2">
                <Code>{call}</Code>
              </th>
              <LatencyCell label="p50 ms" value={p50} />
              <LatencyCell label="p95 ms" value={p95} />
            </tr>
          ))}
        </tbody>
      </table>
      <p id="latency-note" className="mt-2 text-[12px] text-ink-muted">
        In-process, demo-mode server latency. No network, no model. Not time saved.
      </p>
    </div>
  )
}

function LatencyCell({ label, value }: { label: string; value: string }) {
  return (
    <td role="cell" className="font-mono text-[12px] text-ink sm:border-t sm:border-border sm:px-3 sm:py-2 sm:text-right">
      <span aria-hidden className="text-ink-muted sm:hidden">
        {label}{' '}
      </span>
      {value}
    </td>
  )
}
