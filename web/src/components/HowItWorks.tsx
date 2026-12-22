import { useEffect, useState, type ReactNode } from 'react'
import { Button, Icon } from './ui'

// Facts on this page come from README.md, docs/TIMING.md, and .env.example. Keep them in step.

const STEPS = [
  ['Read', "It reads this week's status from Jira or GitHub."],
  ['Preview', 'You see the exact Slack post and Google Sheet row.'],
  ['Approve', 'You approve once, and only then is it sent.'],
] as const

const BENEFITS = [
  ['No surprises', 'The preview is frozen. Approving sends exactly what you saw.'],
  ['No accidental double-posts', 'Approving twice, or a retry after a glitch, never writes twice.'],
  ['Swappable tools', 'Jira or GitHub today. Asana, Smartsheet, or Teams can be added later.'],
  ['Safe to try', 'Demo mode needs no accounts or API keys.'],
] as const

const ARCHITECTURE = [
  ['Tools', ['list_projects', 'get_project_status', 'preview_status_update', 'confirm_action']],
  ['Services', ['read', 'preview and confirm']],
  ['Ports', ['Tracker', 'StatusLog', 'Chat', 'ApprovalStore']],
  ['Adapters', ['Demo memory', 'Jira', 'GitHub Issues', 'Google Sheets', 'Slack', 'SQLite']],
] as const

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
  {
    client: 'Claude Desktop',
    files: [
      '~/Library/Application Support/Claude/claude_desktop_config.json',
      '%APPDATA%\\Claude\\claude_desktop_config.json',
    ],
    hint: 'macOS first, then Windows. Restart Claude Desktop after saving.',
  },
  { client: 'Claude Code', files: ['.mcp.json'], hint: 'In the project.' },
  { client: 'Cursor', files: ['.cursor/mcp.json'], hint: 'In the project, or Cursor Settings, MCP.' },
]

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
    <main>
      <div className="mx-auto flex max-w-[1200px] flex-col gap-12 px-4 pt-8 pb-16 sm:px-6 sm:pt-12">
        <div className="flex flex-col gap-8">
          <div>
            <h1 className="text-[32px] leading-[1.15] font-semibold tracking-[-0.025em] sm:text-[40px]">
              The AI drafts. You decide.
            </h1>
            <p className="mt-4 max-w-[68ch] text-base text-ink-2">
              Every weekly update follows the same three steps, and nothing is sent before the last one.
            </p>
          </div>
          <ol className="grid grid-cols-1 rounded-card border border-border bg-surface shadow-card max-md:divide-y max-md:divide-border md:grid-cols-3 md:divide-x md:divide-border">
            {STEPS.map(([title, text], index) => (
              <li key={title} className="flex gap-3 p-5 sm:p-6">
                <span
                  aria-hidden
                  className="flex size-7 shrink-0 items-center justify-center rounded-full bg-ink text-sm font-semibold text-white"
                >
                  {index + 1}
                </span>
                <div>
                  <h2 className="text-lg leading-7 font-semibold">{title}</h2>
                  <p className="mt-1 text-[15px] text-ink-2">{text}</p>
                </div>
              </li>
            ))}
          </ol>
          <Button variant="primary" onClick={onTryDemo} className="sm:self-start">
            Try the live demo
          </Button>
        </div>

        <section aria-labelledby="benefits">
          <h2 id="benefits" className="text-xl font-semibold tracking-[-0.01em]">
            What you get
          </h2>
          <ul className="mt-5 grid grid-cols-1 gap-4 sm:grid-cols-2">
            {BENEFITS.map(([title, text]) => (
              <li key={title} className="rounded-card border border-border bg-surface p-5 shadow-card sm:p-6">
                <h3 className="text-base font-semibold">{title}</h3>
                <p className="mt-1 text-[15px] text-ink-2">{text}</p>
              </li>
            ))}
          </ul>
        </section>
      </div>

      <section aria-labelledby="engineers" className="border-t border-border bg-section">
        <div className="mx-auto flex max-w-[1200px] flex-col gap-12 px-4 py-12 sm:px-6 sm:py-16">
          <div>
            <h2 id="engineers" className="text-[28px] leading-9 font-semibold tracking-[-0.02em]">
              For engineers
            </h2>
            <p className="mt-2 max-w-[68ch] text-base text-ink-2">
              An MCP server that splits every write into preview, human approval, and confirm. Preview stores the exact
              row and message and returns a token. Confirm runs only that stored plan.
            </p>
          </div>

          <Topic title="Architecture">
            <Prose>
              Tools call services, services call four ports, and adapters implement the ports. Swapping the tracker does
              not change the tools.
            </Prose>
            <ol className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4 lg:gap-8">
              {ARCHITECTURE.map(([layer, items], index) => (
                <li key={layer} className="relative rounded-card border border-border bg-surface p-4">
                  <h4 className="text-sm font-semibold">{layer}</h4>
                  <ul className="mt-2 flex flex-col gap-1">
                    {items.map((item) => (
                      <li key={item}>
                        <Code>{item}</Code>
                      </li>
                    ))}
                  </ul>
                  {index < ARCHITECTURE.length - 1 && (
                    <Icon name="arrow" className="absolute top-1/2 -right-6 -translate-y-1/2 text-ink-2 max-lg:hidden" />
                  )}
                </li>
              ))}
            </ol>
          </Topic>

          <Topic title="Install">
            <CodeBlock title="From the repository root" text={INSTALL} />
          </Topic>

          <Topic title="Connect your AI client">
            <Prose>
              Add one of these to your client&apos;s MCP config and replace the absolute paths with your own. The client
              starts the server for you.
            </Prose>
            <div className="grid grid-cols-1 gap-8 lg:grid-cols-2 lg:gap-6">
              <CodeBlock title="Demo mode" text={DEMO_CONFIG}>
                Sample data, no API keys. Leave <Code>STATUS_MODE</Code> unset, or set it to <Code>demo</Code>.
              </CodeBlock>
              <CodeBlock title="GitHub Issues tracker" text={GITHUB_CONFIG}>
                Live mode, reading issues through GitHub&apos;s free REST API. Public repos need no{' '}
                <Code>GITHUB_TOKEN</Code> (60 requests/hour limit). Posting still needs your own Sheets and Slack values
                from <Code>.env.example</Code>, and live mode does not start without them.
              </CodeBlock>
            </div>
            <h4 className="mt-2 text-sm font-semibold">Where the config goes</h4>
            <Rows>
              {CONFIG_FILES.map(({ client, files, hint }) => (
                <Row key={client} name={client}>
                  {files.map((file) => (
                    <div key={file}>
                      <Code>{file}</Code>
                    </div>
                  ))}
                  <p className="text-ink-2">{hint}</p>
                </Row>
              ))}
            </Rows>
          </Topic>

          {REFERENCE.map(({ title, items }) => (
            <Topic key={title} title={title}>
              <Rows>
                {items.map(([name, description]) => (
                  <Row key={name} name={<Code>{name}</Code>}>
                    {description}
                  </Row>
                ))}
              </Rows>
            </Topic>
          ))}

          <Topic title="Quality and latency">
            <Prose>241 offline tests. They use no network and no API keys.</Prose>
            <LatencyTable />
          </Topic>
        </div>
      </section>
    </main>
  )
}

function Topic({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="flex min-w-0 flex-col gap-4">
      <h3 className="text-lg font-semibold tracking-[-0.01em]">{title}</h3>
      {children}
    </section>
  )
}

function Prose({ children }: { children: ReactNode }) {
  return <p className="max-w-[72ch] text-[15px] text-ink-2">{children}</p>
}

function Code({ children }: { children: ReactNode }) {
  return <code className="font-mono text-[13px] [overflow-wrap:anywhere] text-ink">{children}</code>
}

function Rows({ children }: { children: ReactNode }) {
  return <dl className="divide-y divide-border rounded-card border border-border bg-surface">{children}</dl>
}

function Row({ name, children }: { name: ReactNode; children: ReactNode }) {
  return (
    <div className="grid gap-x-6 gap-y-1 px-4 py-3 text-sm md:grid-cols-[220px_1fr]">
      <dt className="font-medium">{name}</dt>
      <dd className="min-w-0">{children}</dd>
    </div>
  )
}

function CodeBlock({ title, text, children }: { title: string; text: string; children?: ReactNode }) {
  return (
    <div className="flex min-w-0 flex-col gap-2">
      <div className="flex min-h-10 items-center justify-between gap-2">
        <h4 className="text-sm font-semibold">{title}</h4>
        <CopyButton text={text} label={title} />
      </div>
      {children && <p className="max-w-[72ch] text-sm text-ink-2 lg:min-h-[63px]">{children}</p>}
      <pre
        tabIndex={0}
        role="region"
        aria-label={`${title} code`}
        className="scroll-thin overflow-x-auto rounded-card border border-border bg-surface p-4 font-mono text-[13px] leading-5"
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
    <div className="flex items-center gap-3">
      <span aria-live="polite" className="text-sm text-ink-2">
        {message}
      </span>
      <Button onClick={() => void copy()}>
        Copy<span className="sr-only"> {label}</span>
      </Button>
    </div>
  )
}

function LatencyTable() {
  return (
    <div className="max-w-[640px]">
      <table
        aria-describedby="latency-note"
        className="w-full border-separate border-spacing-0 rounded-card border border-border bg-surface text-left text-sm tabular-nums"
      >
        <thead>
          <tr className="text-ink-2">
            <th scope="col" className="px-4 py-2.5 font-medium">
              Call
            </th>
            <th scope="col" className="px-2 py-2.5 text-right font-medium whitespace-nowrap">
              p50 ms
            </th>
            <th scope="col" className="px-4 py-2.5 text-right font-medium whitespace-nowrap">
              p95 ms
            </th>
          </tr>
        </thead>
        <tbody className="[&_td]:border-t [&_td]:border-border [&_th]:border-t [&_th]:border-border">
          {LATENCY.map(([call, p50, p95]) => (
            <tr key={call}>
              <th scope="row" className="px-4 py-2.5 font-normal">
                <Code>{call}</Code>
              </th>
              <td className="px-2 py-2.5 text-right">{p50}</td>
              <td className="px-4 py-2.5 text-right">{p95}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p id="latency-note" className="mt-3 text-sm text-ink-2">
        In-process demo server latency, with no network and no model. This is not human time saved.
      </p>
    </div>
  )
}
