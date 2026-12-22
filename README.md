# Project status

An assistant can say where a project stands, and it can prepare the weekly status update. The update is not written anywhere until a person has seen the exact plan and approved it. The same four tools run on sample data with no accounts, or against Jira or GitHub Issues, Google Sheets, and Slack.

```mermaid
flowchart LR
  subgraph tools [Tools]
    listProjects[list_projects]
    getStatus[get_project_status]
    preview[preview_status_update]
    confirm[confirm_action]
  end
  subgraph services [Services]
    readSvc[read]
    updateSvc[preview and confirm]
  end
  subgraph ports [Ports]
    tracker[Tracker]
    log[StatusLog]
    chat[Chat]
    store[ApprovalStore]
  end
  subgraph adapters [Adapters]
    demo[Demo memory]
    jira[Jira]
    github[GitHub Issues]
    sheets[Google Sheets]
    slack[Slack]
    sqlite[SQLite]
  end
  listProjects --> readSvc
  getStatus --> readSvc
  preview --> updateSvc
  confirm --> updateSvc
  readSvc --> tracker
  updateSvc --> tracker
  updateSvc --> log
  updateSvc --> chat
  updateSvc --> store
  tracker --> demo
  tracker --> jira
  tracker --> github
  log --> demo
  log --> sheets
  chat --> demo
  chat --> slack
  store --> demo
  store --> sqlite
```

Demo mode uses the memory adapters. Live mode uses Jira or GitHub Issues, Sheets, Slack, and the SQLite store. The tools do not change.

## The four tools

| Tool | What it does |
| --- | --- |
| `list_projects` | Names the projects this server may report on. |
| `get_project_status` | Counts and lists one project for one Monday-to-Sunday week. |
| `preview_status_update` | Builds the spreadsheet row and the chat text, stores that plan, and returns a token. It does not write. |
| `confirm_action` | Runs the stored plan, or returns the result already stored. The only argument is the token. |

Reads do not need approval. A write is always preview, then confirm.

## Resources and prompts

Resources only read. Each returns JSON with sorted keys, so the same state gives the same text.

| Resource | What it returns |
| --- | --- |
| `status://projects` | The projects, sorted by key. |
| `status://approvals` | Every stored plan, oldest first: token, phase, project, week, expiry, and the outcome once it is finished. |
| `status://audit/{token}` | The stored plan and result for one token. An unknown token is an error. |

A pending token in `status://approvals` is waiting for a person. Listing it does not approve it.

| Prompt | What it asks for |
| --- | --- |
| `weekly-status-brief` | A summary, then a preview, then a stop until a person approves. |
| `blocker-escalation` | A draft message about blocked and overdue items. Nothing is posted. |

Both take `project_key` and an optional `week_of` (`YYYY-MM-DD`).

## Preview and confirm

Preview reads the tracker once and stores the finished row, the finished message, the spreadsheet id, and the channel id. Confirm does not read the tracker again and does not accept a new note or a new channel. Approving the token approves that plan and no other.

A second confirm with the same token returns the same result and does not write again. If the sheet write succeeds and the chat post is unclear, the plan is closed as partial. The missing half is a new preview, not a replay of the old message. If Slack or the sheet refuses before accepting the write, and nothing has been written yet, the plan is released and the same token can be confirmed again after the setup is fixed.

In live mode the plan is stored in SQLite before the write. If the process stops while a confirm is in progress, the next startup marks that plan partial and does not run it. Check the sheet and the channel, then start a new preview if you still need the update.

## Demo mode quickstart

Target: about two minutes from a fresh checkout to the first answer. That duration has not been measured.

From the repository root:

```bash
python3 -m venv .venv
.venv/bin/pip install -e .
```

On Windows, use `py -3 -m venv .venv` and `.venv\Scripts\pip install -e .`.

Leave `STATUS_MODE` unset, or set it to `demo`. Demo mode needs no API keys. The client starts the server. You do not type into the server process yourself. It speaks MCP over stdin and stdout.

Use the Python inside the virtual environment, by absolute path, so a desktop app can find it. Replace both paths below.

```json
{
  "mcpServers": {
    "project-status": {
      "command": "/absolute/path/to/project-status-mcp/.venv/bin/python",
      "args": ["-m", "project_status"],
      "cwd": "/absolute/path/to/project-status-mcp"
    }
  }
}
```

On Windows the command is `.venv\Scripts\python.exe`.

Put that object in the MCP config for the client you use:

- Claude Desktop: `~/Library/Application Support/Claude/claude_desktop_config.json` on macOS, or `%APPDATA%\Claude\claude_desktop_config.json` on Windows. Restart Claude Desktop after saving.
- Claude Code: `.mcp.json` in the project.
- Cursor: `.cursor/mcp.json` in the project, or Cursor Settings, MCP.

Then follow [docs/DEMO.md](docs/DEMO.md). The script's target length is about a minute. It has not been timed. The sample projects are Northwind Portal (`PORTAL`) and Harbor Billing (`BILL`). Confirm writes to an in-memory sheet and channel, not to Google or Slack. A due date of today follows `STATUS_TIMEZONE`, which defaults to UTC.

### Web demo

A browser version of the same demo runs the real services through a small FastAPI bridge and draws each call's path through the tools, services, ports, and adapters. It needs no keys and refuses to start outside demo mode. Local run commands and the script are in [docs/DEMO.md](docs/DEMO.md#web-demo).

## Live setup

Copy `.env.example` to `.env` in the directory you use as `cwd`. Set `STATUS_MODE=live`. Choose the tracker with `STATUS_TRACKER`, then fill in every value for that tracker, Sheets, and Slack. Startup checks those values and does not call the services. The first real read or confirm does.

One process should use a given `STATUS_DB_PATH`. A second process would treat the first process's in-flight confirm as interrupted.

### Jira

1. Create an API token at [id.atlassian.com](https://id.atlassian.com/manage-profile/security/api-tokens).
2. Set `JIRA_BASE_URL` to the site, such as `https://your-site.atlassian.net`. It must be `https`.
3. Set `JIRA_EMAIL` to the Atlassian account email, and `JIRA_API_TOKEN` to the token.
4. Set `JIRA_PROJECT_KEYS` to the project keys this server may read, separated by commas.
5. Optional: `JIRA_BLOCKED_STATUSES` lists status names that mean blocked. The default is `Blocked`. An issue is also blocked when its Flagged field is set. The field id is looked up by the name Flagged on that site. A resolved issue stays done even if it is flagged. The flag's reason is the option value, except the literal Impediment.

### GitHub Issues

Use this instead of Jira. It reads GitHub's REST API, which is free.

1. Set `STATUS_TRACKER=github`. The Jira values are then not needed.
2. Set `GITHUB_REPOS` to `owner/repo` entries separated by commas. Each repository is a project, and `owner/repo` is its key.
3. Optional: set `GITHUB_TOKEN`. A public repository does not need one, but GitHub allows only 60 requests an hour without it. A status read makes at least two. A private repository needs a token that can read issues.
4. Optional: `GITHUB_BLOCKED_LABELS` and `GITHUB_IN_PROGRESS_LABELS` list the labels that mean blocked and in progress. Case does not matter.

An issue closed this week is done, whatever its labels or close reason. An open issue is blocked, in progress, or to do, in that order. Pull requests are not counted. The due date is the milestone's. A repository with more than 2,000 open issues and pull requests is refused, not counted short.

### Google Sheets

1. In Google Cloud, create or choose a project and enable the Google Sheets API.
2. Create a service account and download its JSON key.
3. Set `GOOGLE_SERVICE_ACCOUNT_FILE` to the path of that file. Do not paste the JSON into `.env`.
4. Share the spreadsheet with the `client_email` inside the file, as an editor.
5. Set `SHEETS_SPREADSHEET_ID` to the id in the sheet URL.
6. Create a tab named `Status Log`, or set `SHEETS_TAB_NAME` to a tab that already exists. The server does not create a missing tab. Leave row 1 empty, or set it to exactly: `week_ending`, `project_key`, `project_name`, `todo`, `in_progress`, `blocked`, `done_in_period`, `open_count`, `blocker_summary`, `note`, `source_as_of`.

### Slack

1. Create a Slack app at [api.slack.com/apps](https://api.slack.com/apps).
2. Add the bot token scope `chat:write`.
3. Install the app to the workspace.
4. Invite the app into the channel that should receive updates.
5. Copy the Bot User OAuth Token (`xoxb-...`) into `SLACK_BOT_TOKEN`.
6. Copy the channel id (`C` followed by letters and numbers) into `SLACK_CHANNEL_ID`. The channel name is not enough.

## Settings

| Variable | Default | Required for live |
| --- | --- | --- |
| `STATUS_MODE` | `demo` | Use `live` for the tracker, Sheets, and Slack. |
| `STATUS_TRACKER` | `jira` | No. `jira` or `github`. Demo mode does not use it. |
| `STATUS_TIMEZONE` | `UTC` | No. IANA name. The week is Monday through Sunday in this zone. "Due today" uses this zone, so the default UTC can differ from a local calendar. |
| `STATUS_APPROVAL_TTL_SECONDS` | `1800` | No. How long a new preview can be confirmed. |
| `STATUS_DB_PATH` | `./data/approvals.sqlite3` | No. Live plans only. Demo does not open this file. |
| `JIRA_BASE_URL` | empty | With `jira`. `https` URL of the site. |
| `JIRA_EMAIL` | empty | With `jira`. |
| `JIRA_API_TOKEN` | empty | With `jira`. |
| `JIRA_PROJECT_KEYS` | empty | With `jira`. Comma-separated allowlist. |
| `JIRA_BLOCKED_STATUSES` | `Blocked` | No. |
| `GITHUB_REPOS` | empty | With `github`. Comma-separated `owner/repo` allowlist. |
| `GITHUB_TOKEN` | empty | No. |
| `GITHUB_BLOCKED_LABELS` | `blocked` | No. |
| `GITHUB_IN_PROGRESS_LABELS` | `in-progress,in progress` | No. |
| `GOOGLE_SERVICE_ACCOUNT_FILE` | empty | Yes. Path to the JSON key. |
| `SHEETS_SPREADSHEET_ID` | empty | Yes. |
| `SHEETS_TAB_NAME` | `Status Log` | No. |
| `SLACK_BOT_TOKEN` | empty | Yes. Must start with `xoxb-`. |
| `SLACK_CHANNEL_ID` | empty | Yes. |

`.env.example` lists the same names. Real environment variables win over the file.

## Adding Asana, Smartsheet, or Teams

Add a new class that implements one port: `Tracker`, `StatusLog`, or `Chat`. Put it under `src/project_status/adapters/`. In `src/project_status/wiring.py`, construct that class on the live branch. `STATUS_TRACKER` and `_live_tracker` show how the two trackers share one port. Leave the four tools and the preview/confirm service as they are. They call the port, not the vendor.

## Testing

```bash
.venv/bin/pip install -e ".[dev]"
.venv/bin/pytest
```

The tests call the tools in process and answer Jira, GitHub, Sheets, and Slack with saved responses. They do not use the network and they do not need keys. A secret planted in a fixture must not appear in an error, a log line, or a tool result.

## Security

Secrets belong in `.env` or in the client's `env` block, not in git. `.gitignore` ignores `.env` and the `data/` directory. The SQLite file holds approval tokens and the text of plans. Do not commit it.

Errors name the setting to fix. They do not include token values, request headers, or response bodies. `repr` of settings says whether a secret is set and does not print it.

Confirm will not take a note, a channel, or a count from the model. Slack text is escaped so a note cannot become an `@channel`, an `@here`, or a mention. Sheets cells are sent as raw text, and text that starts with `=`, `+`, `-`, or `@` is quote-prefixed.

The server is a local stdio process. Do not put it on an open HTTP port. An approval token would then be a bearer credential.

## Timing

`scripts/benchmark_timing.py` times every tool and resource in demo mode. The measured latencies, the command, and the machine are in [docs/TIMING.md](docs/TIMING.md). They are in-process server times, with no model and no network.

No one has timed how many minutes this saves a person. That method is in the same file. Do not quote the latencies as time saved.
