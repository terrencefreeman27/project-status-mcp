# Architecture

This document is the design for the whole server. The code answers "where are we?" and can preview and confirm a weekly update. Demo mode uses sample data. Live mode reads Jira or GitHub Issues, appends to Google Sheets, posts to Slack, and stores approval plans in SQLite.

The server lets an assistant answer "where are we?" for a project and prepare the weekly status update. It reads work from a tracker. It does not log that update or post it to chat until a person has approved a preview. The preview is a stored plan. Confirm runs that plan and no other.

The server is a local MCP process (stdio). Secrets stay in a `.env` file on the machine. Demo mode is the default and needs no accounts.

The Python package is the official MCP SDK, `mcp` 2.x. The server class is `MCPServer` (`from mcp.server import MCPServer`). Version 1 called that class FastMCP; the old import path is gone. Tool names, descriptions, and argument schemas come from the function name, the docstring, and the type hints. Expected failures raise `ToolError` so the model sees the message. Anything else is a crash: the model gets a generic failure, and the traceback stays in the server log.

Pydantic comes with the SDK. Domain objects that cross the tool boundary are pydantic models, so the schema the model sees and the object the code sees are the same thing. There is no second, hand-written schema. `Settings` is a plain dataclass because it never leaves the process.

## Chosen shape

Each piece of state has one owner. Each task has one function. The assistant sees four tools, three read-only resources, and two prompts. It does not see the tracker, Sheets, or Slack.

| Owner | What it alone is allowed to do |
| --- | --- |
| `config.load_settings` | Read the environment and `.env`. |
| `domain.snapshot.build_snapshot` | Turn work items into counts and lists. |
| `rendering.update.render_status_update` | Turn a snapshot into the row and the chat text. |
| `ports.Tracker` implementation | Hold the tracker client and map vendor statuses to `WorkState`. |
| `ports.StatusLog` implementation | Hold the spreadsheet client and append a finished row. |
| `ports.Chat` implementation | Hold the chat client and post finished text. |
| `approval.ApprovalStore` | Create tokens and move plans through their states. |
| `services.read` | Answer "which projects?", "where are we?", and "which plans are stored?". |
| `prompts` | Hold the words of the MCP prompts. |
| `services.update` | Build a plan, or run a plan already stored. |
| `wiring.build_app` | Choose demo or live implementations and read the clock. |

Nothing else reads `os.environ`. Nothing else calls `datetime.now`. Adapters do not count. They do not change the stored plan. The Sheets adapter quote-prefixes formula-like cells, and the Slack adapter escapes `&`, `<`, and `>` at send time. MCP tool functions do not call adapters. They call the service functions, and the service functions call the ports.

A plan is complete before it is stored. It already contains the counts, the row, the chat text, the spreadsheet id, and the channel id. Confirm does not read the tracker again, does not render again, and does not take a channel or a note as an argument. Changing the note means running the preview again, which makes a new plan.

```mermaid
flowchart LR
  assistant[Assistant]
  tools[Four MCP tools]
  readFn[services.read]
  updateFn[services.update]
  snapshot[build_snapshot]
  render[render_status_update]
  store[ApprovalStore]
  tracker[Tracker]
  log[StatusLog]
  chat[Chat]

  assistant --> tools
  tools --> readFn
  tools --> updateFn
  readFn --> tracker
  readFn --> snapshot
  updateFn --> tracker
  updateFn --> snapshot
  updateFn --> render
  updateFn --> store
  updateFn --> log
  updateFn --> chat
```

Who is called on the two write steps:

| | Preview | Confirm |
| --- | --- | --- |
| Tracker | Read the working set | Not called |
| `build_snapshot` and `render_status_update` | Called once | Not called |
| `StatusLog.destination_id` / `Chat.destination_id` | Read, so the plan records where it will write | Not called |
| `StatusLog.append` / `Chat.post` | Not called | Called with the stored payload |
| `ApprovalStore` | `put` | `recall`, then `claim`, then `complete` or `close_partial` |

Preview is allowed to ask an adapter for its destination id. It is not allowed to append or post. The preview step's tests pass a log and a chat whose write methods raise, and assert that preview still returns a plan.

## Shapes that were set aside

### Tools that mirror the vendor APIs

Modules would be `jira.py`, `sheets.py`, and `slack.py`. The tools would look like `jira_search`, `sheets_append`, and `slack_post`, each with its own preview token.

The assistant would be the one that counts tickets, lays out the row, and writes the message. Two runs of the same question could report different numbers. Approving the sheet and approving the chat would be two decisions, so the row and the message could disagree. Adding Asana would add tools and change the prompt, not just the code behind a port. The "update" would have no owner; it would live in the chat transcript.

### One session object that holds everything

A `ProjectSession` would own the three clients, a cache of the last fetch, and the last preview. Tools would be `where_are_we`, `draft_update`, and `approve`. Callers would know very little, which is attractive.

The session would be three owners at once: credentials, cached items, and the pending plan. A refresh and a draft could both write the cache, so the numbers that got approved would depend on which one ran last. Counting could not be tested without the clients. Replacing Slack with Teams would mean editing the session.

Reads as MCP resources (`status://project/{key}`) were also set aside for the main path. The assistants this is for call tools reliably; a resource cannot carry the preview token. The resources that exist now list projects and stored plans, beside the tools and not instead of them. A resource that mirrors `get_project_status` can be added later. It must call the same service function, not a second copy of the counting rules.

## MCP tools

Four tools. Reads do the work immediately. The two write tools are a pair: preview stores a plan, confirm runs that plan.

Hints (`ToolAnnotations`) tell a well-behaved client how to treat a tool. They are not the safety mechanism. The approval store is.

| Tool | Kind | Hints |
| --- | --- | --- |
| `list_projects` | Read | `read_only_hint=True`, `open_world_hint=True` |
| `get_project_status` | Read | `read_only_hint=True`, `open_world_hint=True` |
| `preview_status_update` | Stores a plan. Does not log or post. | `read_only_hint=False`, `destructive_hint=False`, `idempotent_hint=False`, `open_world_hint=True` |
| `confirm_action` | Writes the stored plan. | `read_only_hint=False`, `destructive_hint=False`, `idempotent_hint=True`, `open_world_hint=True` |

`open_world_hint` is true because live mode talks to outside systems. Demo mode does not, and the hint cannot change per mode. `confirm_action` is idempotent because a second call with the same token does not write again. `destructive_hint` stays false: the writes append a row and post a message; they do not delete.

Server instructions:

> Answers where a project stands, and prepares the weekly status update. `list_projects` and `get_project_status` only read. To log or post an update, call `preview_status_update`, show the returned plan to the person, and call `confirm_action` only after they approve that token. Never invent counts. Never post or log without `confirm_action`. If confirm says the preview is already being applied, call `confirm_action` again with the same token. Do not start a second preview. The `status://` resources only read. A pending token listed there is not an approval.

### `list_projects`

No inputs.

Returns a list of `Project`: `key`, `name`, `url`.

In live mode this is the allowlist from `JIRA_PROJECT_KEYS` or `GITHUB_REPOS`, not every project the account can see. An unknown key later fails with `project_not_found` and tells the model to call `list_projects`.

### `get_project_status`

| Input | Type | Default | Meaning |
| --- | --- | --- | --- |
| `project_key` | string | required | Project key, such as `PORTAL`. |
| `week_of` | date | today, in `STATUS_TIMEZONE` | Any civil date in the week you want. The server snaps it to that week's Monday–Sunday. |

Returns a `StatusSnapshot`.

### `preview_status_update`

| Input | Type | Default | Meaning |
| --- | --- | --- | --- |
| `project_key` | string | required | Project to summarize. |
| `post_to_log` | bool | `true` | Include the spreadsheet row in the plan. |
| `post_to_chat` | bool | `true` | Include the chat message in the plan. |
| `week_of` | date | today, in `STATUS_TIMEZONE` | Same meaning as on the read tool. |
| `note` | string | none | Optional sentence from the person or the assistant. It is not a source of counts. Max 500 characters after flattening. |

Both destinations false is `no_destination` and stores nothing.

Returns a `Preview`: `approval_token`, `expires_at`, and the `ActionPlan` (snapshot, row, message, destination ids). The token is how confirm finds the plan. It is not itself a secret like an API key, but it is the capability to write, so the server does not put it in logs.

### `confirm_action`

| Input | Type | Meaning |
| --- | --- | --- |
| `approval_token` | string | The token from the preview. No other fields. Extra fields cannot change the plan. |

Returns a `ConfirmResult`: the token, an outcome of `completed` or `partial`, and one result per action that was attempted (`kind`, `ok`, `detail`).

A repeat call for a finished token returns the same result and does not write. There is no argument for a new note, a new channel, or fresh counts.

## MCP resources and prompts

| Resource | Service function | JSON |
| --- | --- | --- |
| `status://projects` | `read.list_projects` | `Project` objects, sorted by key |
| `status://approvals` | `read.list_approvals` | `token`, `phase`, `project_key`, `week_start`, `week_end`, `expires_at`, `outcome`, sorted by `created_at` then token |
| `status://audit/{token}` | `read.get_approval` | `token`, `phase`, `plan`, `result` |

Resources use `ApprovalStore.list_records` and `get_record`, which only read. They do not claim, expire, or close a plan. `phase` is the stored phase, so an expired plan that was never confirmed still reads `pending`. Compare `expires_at`. Keys are sorted and times are ISO-8601, so the same state gives the same text.

An unknown token is `plan_not_found` with JSON-RPC code `-32602`. Other expected failures become `ResourceError` with the same `code: message` text the tools use. A SQLite row that no longer parses is left out of the list, counted in the server log without its contents, and is an error when read by token.

`status://approvals` shows pending tokens, and a token is the capability to write. The client on this stdio connection already receives tokens from preview, but the list also includes plans from earlier sessions on the same database. The server instructions say a listed token is not an approval. That is guidance to the model, not a lock.

`weekly-status-brief` and `blocker-escalation` return one user message each. The text is in `prompts.py`. The first tells the assistant to stop after the preview until a person approves. The second tells it to draft only. A prompt does not read the tracker.

## Domain types

Vendor field names stop at the adapter. The rest of the program uses these types (`src/project_status/domain/models.py`).

`WorkState` is the closed set `todo`, `in_progress`, `blocked`, `done`. The Jira adapter will own the table from site status names into this set. A status that is not in the table is an error, not a silent `todo`.

`Project`: `key`, `name`, `url`.

`WorkItem`: `id`, `key`, `project_key`, `title`, `state`, `assignee`, `updated_at`, `due_on`, `blocked_reason`, `url`. Timestamps are timezone-aware. A naive timestamp is rejected on the model. `due_on` is a civil date. `blocked_reason` may be empty; the renderer then uses the title.

`Period`: inclusive `start` and `end` dates. `contains(day)` is the only range check. The week is Monday through Sunday, from `iso_week_containing` in `domain/snapshot.py`. There is no second definition of a week.

`Counts`: `todo`, `in_progress`, `blocked`, `done_in_period`, and `open_count`. `open_count` is the sum of the three open states. It is filled in after those numbers are coerced to integers, and a different number is rejected, so the published total cannot drift.

`StatusSnapshot`: `project`, `period`, `as_of`, `counts`, `blockers`, `completed`, `due_or_overdue`. This is the answer to "where are we?". It is larger than the chat message on purpose. The message is the announcement. The snapshot is what the assistant uses for follow-up questions, so there is no separate search tool in this version.

Counting rules, all in `build_snapshot`:

- The tracker is asked for a working set: every open item, plus items completed during the period. It is not asked for the historical done pile.
- An item whose `project_key` does not match the project is an error.
- Open items are counted in their state.
- A `done` item counts only when the local date of `updated_at`, in the configured zone, falls inside the period. A done item from another week is dropped, so a too-wide query cannot inflate "done this week".
- `blockers` is every `blocked` item, sorted by key.
- `completed` is the done items that fell in the period, sorted by key.
- `due_or_overdue` is every open item with a `due_on` on or before the period's end, sorted by due date then key. Later due dates stay in the open counts and off this list.
- The zone decides the local date. The snapshot stores `as_of` as the same instant it was given.

`StatusLogRow` is the finished spreadsheet row. Columns, in order, from `STATUS_LOG_HEADERS` and `status_log_cells`:

`week_ending`, `project_key`, `project_name`, `todo`, `in_progress`, `blocked`, `done_in_period`, `open_count`, `blocker_summary`, `note`, `source_as_of`.

`week_ending` is `period.end`. `source_as_of` is the snapshot's `as_of` in ISO-8601. `note` and `blocker_summary` are single-line strings. `note` is at most 500 characters. Those checks live on the model. The renderer flattens the person's note, and the project name and key, so a newline cannot forge another line. `status_log_cells` is the only function that turns a row into cell values. Text that starts with `=`, `+`, `-`, or `@` is prefixed with a quote so a spreadsheet does not treat it as a formula.

`ChatMessage`: `channel_id` and `text`. The text is the multi-line announcement. The channel is fixed when the plan is built.

`AppendStatusRow`: `kind = "append_status_row"`, `spreadsheet_id`, `row`.

`PostChatMessage`: `kind = "post_chat_message"`, `message`.

`ActionPlan`: `project_key`, `snapshot`, `actions` (one or more), `created_at`, `expires_at`. The project key matches the snapshot. `expires_at` is after `created_at`. The plan does not contain the token. The store keeps token to plan.

`Preview`: `approval_token`, `expires_at`, `plan`.

`ConfirmResult`: `approval_token`, `outcome` (`completed` or `partial`), `results`.

### The words of an update

`render_status_update(snapshot, note=...)` is the only writer of the row and the chat text. The template:

```text
Status for {name} ({key})
Week ending {week_ending}
To do: {todo} | In progress: {in_progress} | Blocked: {blocked} | Done this week: {done_in_period} | Open: {open_count}
Blockers: {blocker_summary}
Note: {note or "—"}
```

Every number comes from the snapshot. The blocker summary is `none`, or `{key}: {blocked_reason or title}` for each blocker, joined with `"; "` in key order. The note is stripped, internal whitespace including newlines becomes a single space, then it is checked against 500 characters. An empty note is stored as an empty cell and shown in chat as `—`, so a reader can see the line was not dropped. The note cannot replace the counts line.

Actions in a plan are ordered log first, then chat. A chat message is not sent if the log write has not returned.

## Adapter interfaces

The ports are `Tracker`, `StatusLog`, and `Chat` (`src/project_status/ports/`). A new vendor is a new implementation of one port. The tools, the snapshot rules, and the plan shape stay put.

`Tracker.list_projects()` returns the projects this server may report on.

`Tracker.list_work_items(project_key, period)` returns the working set for that period. Unknown key raises `ProjectNotFound`. Network or HTTP failure raises `UpstreamError` with the service name and status code, not the response body.

`StatusLog.destination_id()` is the spreadsheet id this process writes to. `StatusLog.append(spreadsheet_id, row)` appends that row only when the id matches. A mismatch raises `DestinationMismatch` before any request is sent. The method returns a short receipt, such as a row number.

`Chat.destination_id()` is the channel id. `Chat.post(message)` posts `message.text` only when `message.channel_id` matches. A different channel raises `DestinationMismatch` before any request. Slack also raises `DestinationMismatch` when it refuses the message before accepting it. The receipt is short and safe to show, such as a message timestamp.

The demo package implements the three ports in memory. The Jira package implements the tracker port against Jira Cloud `POST /rest/api/3/search/jql` (enhanced search, `nextPageToken` pages). The GitHub package implements the same port against `GET /repos/{owner}/{repo}/issues` (`Link` header pages). The Sheets package implements the status-log port against Sheets v4. The Slack package posts the stored text with `chat.postMessage`.

The Jira adapter maps `statusCategory.key` (`new`, `indeterminate`, `done`) and treats a status name in `JIRA_BLOCKED_STATUSES` or a flagged issue as blocked. The Flagged field id is resolved once from `GET /rest/api/3/field`. Done-in-period follows `resolutiondate`. The Sheets adapter appends `status_log_cells` to the `SHEETS_TAB_NAME` tab with `valueInputOption=RAW`. The Slack adapter escapes `&`, `<`, and `>` in the stored text, then posts that text with link and media unfurls off.

The GitHub adapter makes one search for open issues and one for closed issues updated since the week began, then keeps those whose `closed_at` falls in the week. Pull requests are dropped. A closed issue is done. An open one is blocked, in progress, or to do by its labels, in that order. `milestone.due_on` is read as its UTC date, because GitHub stores the chosen day as a morning UTC instant. The next page is followed only on `api.github.com`, so the token goes nowhere else. More than 20 pages is an error, not a short count. `list_projects` makes no request, because GitHub allows 60 an hour without a token.

## Preview and approve

`ApprovalStore` is the only object that keeps plans. The interface is `src/project_status/approval/store.py`. Demo mode uses `InMemoryApprovalStore`, which forgets everything when the process stops. Live mode uses `SqliteApprovalStore` at `STATUS_DB_PATH` (default `./data/approvals.sqlite3`). The `data/` directory is gitignored. One server process should open that file.

`put` stores a plan and returns a new token from `secrets.token_urlsafe(32)`. Callers do not invent tokens. The deadline is `plan.expires_at`, chosen at preview from the clock plus `STATUS_APPROVAL_TTL_SECONDS` (default 1800). Changing the environment later does not extend a token already issued.

States: `pending`, `executing`, `completed`, `partial`.

| From | Operation | To | What a caller sees |
| --- | --- | --- | --- |
| new | `put` | `pending` | Token and plan |
| `pending`, not expired | `claim` | `executing` | The plan |
| `pending`, expired | `claim` | stays `pending` | `PlanExpired`. Nothing is written. |
| `executing` | `claim` | stays `executing` | `PlanInProgress` |
| `completed` or `partial` | `claim` | unchanged | `PlanClosed` |
| unknown token | `claim` or `recall` | — | `recall` returns `None`. `claim` raises `PlanNotFound`. |
| `completed` or `partial` | `recall` | unchanged | The stored `ConfirmResult` |
| `executing` | `complete` | `completed` | — |
| `executing` | `close_partial` | `partial` | — |
| `executing` | `release` | `pending` | Only when no write was attempted |

`confirm_action` does this and nothing else:

1. `recall`. If a result is stored, return it. Do not call the log or the chat.
2. `claim`. On `PlanExpired`, `PlanNotFound`, or `PlanInProgress`, raise. The messages are fixed: expired and unknown both say to run the preview again and that nothing was written; in progress says to call `confirm_action` again with the same token and not to start a new preview.
3. Run the stored actions in order. Log, then chat. Pass the stored spreadsheet id and the stored message. Do not rebuild them.
4. If an action returns, record its receipt, then continue.
5. If nothing could have been written yet, `release` the plan and raise. That covers a wrong channel or spreadsheet, a Slack refusal before the message is accepted, a configuration or sign-in failure before the request, and a Sheets header read that fails. Confirm can be tried again. The error names the service and the status code, or the setting to fix, and does not include a body or a token.
6. A POST that may have landed, and any other exception after a write was attempted, closes the plan as partial. The detail says the attempt may have landed and names the sheet or channel to check. It does not include the exception text. If storing that result fails, the plan is still closed as partial instead of being left executing. `plan_in_progress` then means a confirm is actually running.
7. If `claim` raises `PlanClosed`, recall again and return the stored result when there is one. That covers a confirm that finishes between the first recall and the claim.
8. If the log succeeded and a later action fails, the detail says the row is already written. A chat failure may have landed, so the detail does not claim the post did not happen. A `DestinationMismatch` on that later action includes the mismatch message and says the chat post was not sent. A chat-only retry is a new preview.
9. If every action returned, `complete` and return outcome `completed`.

`UpstreamError` is built from a service name and an HTTP status code only. Confirm does not paste that text into the result.

`claim` is the single-flight lock. Two confirms at once: one runs, the other gets `PlanInProgress`. In SQLite that lock is one statement: `UPDATE ... WHERE state = 'pending' AND expires_at > ?`. A second caller changes zero rows.

The SQLite store records `executing` when `claim` commits, which is before the sheet or chat write. A finished result is stored in the same file and is returned after a restart, including after `expires_at` has passed. Opening the file marks every plan still `executing` as `partial`, with a result that says the write may have landed and names the sheet or channel from the stored plan. That plan is not run again. The person checks the sheet and the channel before starting a new preview.

## Errors

`StatusError` subclasses (`src/project_status/errors.py`) are the failures we expect. Each has a stable `code`. The message names what to do next and does not include secrets, approval tokens, request headers, or upstream response bodies.

| Code | Type | When |
| --- | --- | --- |
| `project_not_found` | `ProjectNotFound` | The key is not in the allowlist or the demo set. |
| `no_destination` | `NoDestination` | Preview was asked to log nowhere and post nowhere. |
| `plan_not_found` | `PlanNotFound` | The token is unknown. |
| `plan_expired` | `PlanExpired` | The deadline passed before confirm. |
| `plan_in_progress` | `PlanInProgress` | Confirm is already running for this token. |
| `plan_closed` | `PlanClosed` | A store operation did not match the state. The service recalls before it claims, so a finished token normally returns the old result instead of this error. |
| `destination_mismatch` | `DestinationMismatch` | The plan names a spreadsheet or channel this process is not bound to. |
| `upstream_error` | `UpstreamError` | Jira, GitHub, Sheets, or Slack failed. The message has the service name and, when we have one, the status code. |
| `config_error` | `ConfigError` | The environment is missing a live setting, or a value is invalid. The message lists variable names. |

When the tools are registered, `StatusError` becomes `ToolError(str(exc))` at that boundary. The model sees `code: message`. A partial confirm is not an error. It is a returned `ConfirmResult`, because a raised `ToolError` would drop the structured result.

`confirm_action` rejects any argument other than `approval_token` with the sentence `confirm_action accepts only approval_token.` The rejected values are not repeated. A project key that is not an uppercase key of at most 20 characters is not copied into an error or a log line. Any other unexpected exception stays out of the client message. The server log gets the traceback. Adapter code must not put tokens or response bodies on those exceptions either.

Input that fails the schema (a bad date, a note that is too long once it is a tool argument) is rejected by the SDK before the function runs. That is the one validator for tool arguments. Domain validators are for objects the program builds itself.

## Config and secrets

`load_settings` is the only reader. It loads a `.env` file from the working directory when the caller does not pass a mapping. Real environment variables win over the file (`override=False`). Tests pass a mapping and do not touch the process environment or a developer `.env`.

| Variable | Default | Used for |
| --- | --- | --- |
| `STATUS_MODE` | `demo` | `demo` or `live`. |
| `STATUS_TRACKER` | `jira` | `jira` or `github`. Used in live mode only. |
| `STATUS_TIMEZONE` | `UTC` | Which civil day a timestamp falls on. IANA name. |
| `STATUS_APPROVAL_TTL_SECONDS` | `1800` | Lifetime of a new preview. Whole number, greater than zero. |
| `STATUS_DB_PATH` | `./data/approvals.sqlite3` | Optional. Live approval plans. Demo mode does not open it. |
| `JIRA_BASE_URL` | empty | Site, such as `https://example.atlassian.net`. |
| `JIRA_EMAIL` | empty | Account email for the API token. |
| `JIRA_API_TOKEN` | empty | Jira Cloud API token. |
| `JIRA_PROJECT_KEYS` | empty | Comma-separated allowlist. The Jira tracker requires one or more. |
| `JIRA_BLOCKED_STATUSES` | `Blocked` | Optional comma-separated status names that mean blocked. |
| `GITHUB_REPOS` | empty | Comma-separated `owner/repo` allowlist. The GitHub tracker requires one or more. |
| `GITHUB_TOKEN` | empty | Optional. Sent as a bearer token when set. |
| `GITHUB_BLOCKED_LABELS` | `blocked` | Optional comma-separated labels that mean blocked. |
| `GITHUB_IN_PROGRESS_LABELS` | `in-progress,in progress` | Optional comma-separated labels that mean in progress. |
| `GOOGLE_SERVICE_ACCOUNT_FILE` | empty | Path to the service-account JSON. The JSON is not pasted into the environment. |
| `SHEETS_SPREADSHEET_ID` | empty | The one spreadsheet. |
| `SHEETS_TAB_NAME` | `Status Log` | Optional tab that receives the rows. |
| `SLACK_BOT_TOKEN` | empty | Bot token. |
| `SLACK_CHANNEL_ID` | empty | The one channel. |

Empty strings count as missing. Live mode checks every variable for the chosen tracker, Sheets, and Slack before any adapter is constructed and before any network call. One error lists every problem, each by variable name: missing values, a Jira URL that is not `https`, an email that does not look like an email, duplicate project keys, a Slack token that does not start with `xoxb-`, and a Google credential path that is missing or not a JSON object. The error never includes the value. Demo mode does not run these checks, so stray live values are ignored. `repr(Settings)` prints `set` or `missing` for the URL, the email, every token, and the service-account path. It does not print their values. Do not log `Settings`, `os.environ`, or request headers. `JIRA_BLOCKED_STATUSES`, `SHEETS_TAB_NAME`, and `STATUS_DB_PATH` are optional. A complete live configuration builds the chosen tracker, the Sheets log, the Slack chat, and the SQLite approval store. Construction does not call any of those services.

The service-account file is the Google credential. The spreadsheet is shared with that account. One spreadsheet and one channel are bound when the app is built. The plan records those ids so confirm can refuse if the process in front of it is bound to something else.

`.env.example` lists every name. `.gitignore` ignores `.env` and `data/`.

## Demo mode

`STATUS_MODE=demo` is the default. `build_app` constructs `DemoTracker`, `DemoStatusLog`, `DemoChat`, and the in-memory approval store. Live mode runs the settings checks first. If those pass, it builds the chosen tracker, the Sheets log, the Slack chat, and the SQLite store. Construction does not call the network. Confirm still goes through a real preview token, so the habit matches live mode.

Sample dates are offsets from the `as_of` instant of the request, in the timezone passed into `DemoTracker`. They are not hard-coded calendar days, so "done this week" still falls in the current week next month. "Due today" uses that same timezone, which is `STATUS_TIMEZONE` and defaults to UTC. The adapter does not call `datetime.now`.

Northwind Portal (`PORTAL`) is a website rewrite. Harbor Billing (`BILL`) is an invoice migration. Each board has the usual to-do, in-progress, blocked, and done-this-week items. The sample also includes messy records: a blank title, a missing assignee, a blocker with no reason, vendor-style statuses such as `In Review` and `Waiting for legal`, and a done item from an earlier week that the working set leaves out. A status that is not in the demo map raises an error instead of being stored as to-do. The default boards only use mapped statuses.

The demo log and the demo chat keep their rows and messages in memory, and they own those lists. Their destination ids are fixed (`demo-sheet`, `demo-channel`) so a plan stamped with those ids only runs against the demo sinks.

### Web demo bridge

`api/index.py` is a FastAPI bridge for the browser demo (`web/`). It runs only when `STATUS_MODE=demo`, builds the demo adapters itself, and does not import `wiring`, `server`, or any live adapter, so the HTTP surface never holds a live credential or a live token. It calls the same `services.read` and `services.update` functions the tools call. It is stateless: the browser sends back a session (plans with their phases, sheet rows, chat messages) that `InMemoryApprovalStore.restore`, `DemoStatusLog(rows=...)`, and `DemoChat(messages=...)` rebuild on each request.

`project_status.tracing` holds an optional `TraceRecorder`. The default records nothing. `TracedTracker`, `TracedStatusLog`, `TracedChat`, and `TracedApprovalStore` wrap a port, record the port call and the adapter call behind it, and pass arguments, results, and exceptions through unchanged. Failure modes in the bridge wrap the demo adapters, so `confirm_action` alone decides completed, partial, or released.

## How time saved will be measured

The method is `docs/TIMING.md`. That file also has measured server latencies from `scripts/benchmark_timing.py`, which are a different thing. No person's run has been timed, so there is no time-saved number. The protocol:

1. Write the scenario down before timing. One project, one week, and a checklist: the counts match the source, every blocker is named, the spreadsheet row equals the approved plan, the chat text equals the approved plan.
2. Export the working set first. That export is the source of truth, so the board moving mid-run does not change the score.
3. Manual path: the person uses the tracker, the sheet, and the chat directly. One practice run, then five timed runs. The timer starts when the first tool is opened and stops when the row is saved and the message is sent. Record minutes and whether the checklist passed.
4. Assisted path: a fresh assistant session each run, against demo mode or a sandbox project. Same checklist. Five timed runs. The timer starts when the question is sent and stops when `confirm_action` returns `completed`.
5. Report the median minutes of each path, and the checklist pass count out of five. Do not drop a failed run from the record. A failed checklist is a failed run, not a number to average away.

Do not publish a guess. A failed checklist stays in the record.

## Build plan

Each step is a reviewable change. Later steps should not start early.

1. **Architecture and scaffold (this branch).** Domain types, counting rules and tests, ports, the approval-store interface, error types, settings loading, and an MCP server object with no tools. No vendor clients.
2. **Approval store (done).** In-memory `ApprovalStore` and tests for the state table: expiry writes nothing, a second confirm returns the stored result, in-progress does not start a second write, `release` only happens when no write was attempted, `close_partial` does not run the plan again.
3. **Rendering (done).** `render_status_update` turns a snapshot into the row and the chat text. Tests check that every number in the chat text matches the snapshot, the note cannot overwrite the counts line, newlines in the note become spaces, and the cell tuple matches `STATUS_LOG_HEADERS`.
4. **Demo adapters (done).** Sample projects, dates from an injected clock, in-memory log and chat. Tests talk to the ports only.
5. **Read path (done).** `build_app` for demo mode, and `list_projects` / `get_project_status` in `services/read.py`. Still no tool registration. Tests call the service.
6. **Read tools (done).** Register `list_projects` and `get_project_status` on `MCPServer`. Tests go through an in-process MCP client, including an unknown project. Annotations are the read-only ones in the table above.
7. **Preview and confirm (done).** `preview_status_update` and `confirm_action` are registered. Tests go through an in-process MCP client: confirm sends the stored text after the demo data has changed and does not re-read the tracker; an expired token writes nothing; a second confirm does not post again; both destinations false stores nothing; preview does not call `append` or `post`; a chat failure after a successful log returns `partial` and a repeat confirm does not append another row. `release` runs only when no write was attempted.
8. **Startup and `.env` (done).** The process entry loads settings, checks every live variable before any network call, and refuses to build live adapters until they exist. A sentinel secret in a temp `.env` never appears in the error, `repr`, logs, or tool results.
9. **Jira (done).** Tracker implementation, status map, working-set query, allowlist. Tests use saved HTTP fixtures, not a live site.
10. **Sheets (done).** Status-log implementation that appends `status_log_cells` and checks the spreadsheet id and header before sending. Fixture test, no live sheet.
11. **Slack (done).** Chat implementation that posts the stored text, escapes Slack control characters, and checks the channel before sending. Fixture test, no live workspace. Live mode builds Jira, Sheets, and Slack and starts.
12. **Store and docs (done).** SQLite approval store for live mode, the same state tests against both stores, plus restart tests. README, `docs/DEMO.md`, and `docs/TIMING.md`. No person's run has been timed.
13. **Resources, prompts, and GitHub Issues (done).** Read-only store queries, three resources, two prompts, the GitHub tracker behind `STATUS_TRACKER`, and a latency benchmark. Tests use mocked HTTP.

## Possible later

These are out of scope until the plan above is done. They are not started in the scaffold.

- Read back recent status-log rows, so a person can check the write without opening the sheet.
- Fetch one work item by key.
- Asana as another `Tracker`, Smartsheet as another `StatusLog`, Teams as another `Chat`.
- An MCP resource that mirrors `get_project_status` by calling the same service.
- Per-project channel and spreadsheet tab.
- Cap a very long blocker summary in the chat text, and point at the snapshot for the rest.
- OAuth as a particular person, instead of one service account and one bot.
- HTTP transport. Not until the client is authenticated. An approval token on an open port is a bearer capability. Stdio avoids that.
- Unattended or scheduled posts. They would skip the approval this server is built around.

## Decisions

Settled:

- The week is Monday through Sunday. `STATUS_TIMEZONE` chooses the zone and defaults to `UTC`.
- A half-finished plan is closed. Retrying the missing half means a new preview. The old plan is not resumed.
- Google auth is a service-account file path. The spreadsheet is shared with that account.
- Live mode requires every variable for the chosen tracker, Sheets, and Slack at startup. There is no partial live mode.
- A status counts as blocked when its name is in `JIRA_BLOCKED_STATUSES` (default `Blocked`) or the issue is flagged. The Flagged field id is looked up by name once per site.
- Live approval plans are stored in SQLite. Demo plans stay in memory. One process opens the database file.

Still open:

- The repo is still a private draft. It needs a real name before it is published.
