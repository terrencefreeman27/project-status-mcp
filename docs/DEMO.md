# Demo script

Target length: about a minute, once the server is connected. That duration has not been measured.

Demo mode. No API keys. Nothing is sent to Jira, Google, or Slack. The week is Monday through Sunday. The sample dates move with today, so the counts below stay the same next month. The week-ending date is whatever Sunday that week is. "Due today" follows `STATUS_TIMEZONE`, which defaults to UTC.

Say these prompts in order. Wait until each answer is on screen before you say the next one.

## 1. Which projects

> List the projects you can report on.

You should see two projects:

- Northwind Portal, key `PORTAL`
- Harbor Billing, key `BILL`

## 2. Where PORTAL stands

> Where is Northwind Portal this week?

You should see this shape. The week-ending date is the Sunday of the current week.

- To do: 3. In progress: 1. Blocked: 2. Done this week: 1. Open: 6.
- Blockers: `PORTAL-16` is waiting on legal. `PORTAL-21`, "Homepage banner is stuck", is blocked and has no reason.
- Done this week includes `PORTAL-12`, "Pick the typeface".
- `PORTAL-19`, "Renew the TLS certificate", is due today.
- The to-do count includes a ticket whose title is blank. That ticket is not listed on its own. It is only part of the count of 3.
- `PORTAL-7` is an older done item. It does not appear.

## 3. Preview, and stop

> Preview this week's status for PORTAL. Note: Legal is the holdup. Do not post it yet.

You should see the plan, including this chat text, and an approval token. The sheet and the channel are `demo-sheet` and `demo-channel`. Nothing has been written yet.

```text
Status for Northwind Portal (PORTAL)
Week ending <this Sunday>
To do: 3 | In progress: 1 | Blocked: 2 | Done this week: 1 | Open: 6
Blockers: PORTAL-16: Waiting on legal; PORTAL-21: Homepage banner is stuck
Note: Legal is the holdup.
```

Read it. If the note or the counts are wrong, do not approve. Ask for a new preview.

## 4. Approve

> I approve that preview. Confirm it.

You should see outcome `completed`. The log result is `appended row 1 on sheet demo-sheet`. The chat result is `posted message 1 to demo-channel`. The message is the text from the plan, not a new draft.

## 5. Confirm again

> Confirm the same token again.

You should see the same result. There is no second row and no second message.

# Web demo

A browser page that runs the same four tools on the same sample data, with no MCP client. It shows the path each call takes (Tools → Services → Ports → Adapters), the approval state of each token, the demo sheet, and the demo channel. It also lets you trigger three failure modes and watch the real `confirm_action` decide the outcome.

The bridge is `api/index.py` (FastAPI). It refuses to start unless `STATUS_MODE=demo`, it reads no other setting, and it does not import the Jira, Sheets, or Slack adapters. It keeps no state between requests: each response carries a `session` (plans, sheet rows, chat messages, approval events) that the page sends back on the next call. The page is `web/` (React, Vite, TypeScript, Tailwind, React Flow). Visual rules are in `DESIGN.md`.

## Run it locally

From the repository root, in two terminals:

```bash
# 1. The bridge, on port 8000
python3 -m venv .venv
.venv/bin/pip install -e ".[web]"
STATUS_MODE=demo .venv/bin/uvicorn index:app --app-dir api --port 8000
```

```bash
# 2. The page, on port 5173. Vite proxies /api to 127.0.0.1:8000.
npm --prefix web install
npm --prefix web run dev
```

Open http://localhost:5173.

Checks:

```bash
.venv/bin/pip install -e ".[dev]"
.venv/bin/pytest
npm --prefix web run lint
npm --prefix web run build
```

## Script

1. **Preview Status Update.** The graph lights `preview_status_update → update → Tracker, StatusLog, Chat, ApprovalStore`. StatusLog and Chat are only asked for their destination ids. The Workbench shows the frozen row, the Slack text, the token, and the expiry. The Approval Store panel shows the token as `pending`. The sheet and the channel are still empty.
2. **Confirm Action.** One row appears in Status Log and one message in `#project-status`. The token moves `pending → executing → completed`.
3. **Re-confirm Token.** The graph lights only `ApprovalStore.recall`. The result is the stored one, and the row and message counts do not change.
4. **Failure mode: Slack Error or Mid-Confirm Crash**, then Preview and Confirm. The row lands, the chat post fails, and the result is `partial` with a detail that says the post may have landed. A re-confirm returns the same partial result. Nothing is re-run.
5. **Failure mode: Sheets Error**, then Preview and Confirm. The sheet refuses before writing. The token shows `released` and goes back to `pending`. Switch to **Normal** and press **Confirm Action** again: the same token completes.

## Deploy (Vercel)

`vercel.json` builds `web/` into `web/dist` and rewrites `/api/*` to `api/index.py`, which Vercel's Python runtime runs with `requirements.txt`. Set `STATUS_MODE=demo` in the Vercel project's environment variables. Without it the function refuses to start. Do not add any Jira, Google, or Slack variables to that project.
