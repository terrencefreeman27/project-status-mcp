# Spec: Product-first redesign

## Goal
Make https://project-status-mcp.vercel.app clear and visually impressive to non-technical visitors (recruiters, hiring managers, program leads) within 5 seconds: an AI drafts the weekly update, a person approves it, only then is it sent. Engineers still get the full technical view, one toggle away.

## Who uses it
Non-technical reviewers first; engineers second, through **Under the hood** and **For engineers**.

## Taste references
Notion (warm, calm, plain-English) and Raycast (crisp, tactile, hairline borders, polished segmented controls). This spec replaces the "Crisp Light Ops Studio" look in `DESIGN.md` for the web demo. Where they differ, this spec wins.

## Visual direction
- Canvas `#FBFBFA` (sections may use `#F7F6F3`). Cards `#FFFFFF`, 1px `#E6E6E3` border, 12px radius, shadow `0 1px 2px rgba(0,0,0,0.04), 0 4px 12px rgba(0,0,0,0.04)`.
- Text: `#1F2328` primary, `#57606A` secondary. Inter. Hero 32–40px, section titles 18–20px, body 14–16px. **Nothing under 12px.** Mono (JetBrains Mono) only inside Under the hood, code blocks, and tokens.
- Status pills, friendly colors with text (never color alone): To do (neutral gray), In progress (blue), Blocked (rose/amber), Done (green). All pairs WCAG AA.
- Segmented tab control `Live Demo | How It Works` and project switcher `Northwind Portal | Harbor Billing`: Raycast-style pill track (`#F1F0EE`) with a white raised active segment.
- Buttons: primary dark `#1F2328` with white text, 36–40px tall, subtle shadow, hover lift/darken 150ms; secondary white with hairline border.
- **Under the hood** panel: dark slate `#0F172A`, text `#E2E8F0`, layer accents from old DESIGN.md (indigo tools, blue tracker, emerald sheets, violet Slack, amber approvals) as small markers only.
- Generous spacing (24–48px section gaps), 24px page gutter (16px under 640px). No glow, no looping motion; respect `prefers-reduced-motion`.
- Focus ring 2px `#4F46E5`, 2px offset, on every control.

## Live Demo tab
**Top bar:** wordmark `project-status-mcp`, segmented tabs, and an **Under the hood** toggle button (`aria-pressed`, off by default).

**Hero:** headline *"Weekly project updates, drafted by AI — approved by you."* Subhead: *"It reads this week's status from Jira or GitHub and prepares your Google Sheet row and Slack update. Nothing is posted until you click Approve."* Small badge: *"Demo mode · Sample data · No sign-in required"*.

**Step 1 · This week's status.** Numbered card with the project switcher and a **Refresh status** button. On load and on project switch or refresh, call `POST /api/demo/get-status` with `{project_key, session}`. Show the week (`result.period.start` → `end`) and four stat tiles: Done this week (`counts.done_in_period`), In progress, To do, Blocked. List blockers in plain English: `"<title>" — <blocked_reason>`, or "No reason given" when `blocked_reason` is null. (PORTAL sample: To do 3, In progress 1, Blocked 2, Done 1; blockers "Legal copy for the footer — Waiting on legal" and "Homepage banner is stuck — No reason given".)

**Step 2 · Preview.** Primary button **Preview weekly update** calls `POST /api/demo/preview` with `{project_key, session}`. No manager-note input: the bridge always previews with `note=None`, so an input would do nothing. Do not change the API.

**Destination previews (centerpiece).** Two polished cards, side by side at ≥1024px, stacked below. Before any preview they show a calm empty state ("Preview the update to see exactly what will be sent").
- **Slack card:** looks like a Slack message: channel header `#demo-channel` (or the real `message.channel_id`), bot avatar, name "Project Status" with an APP tag, time. Body is `plan.actions[kind=post_chat_message].message.text` exactly, rendered line by line (Slack `*bold*` may be styled). Status pill: **Draft — not sent yet** → **Posted to #<channel>** after confirm.
- **Google Sheets card:** looks like a spreadsheet tab "Status Log", with column letters and friendly column titles mapped from `state.sheet.headers` (week_ending, project_key, project_name, todo, in_progress, blocked, done_in_period, open_count, blocker_summary, note, source_as_of). Shows `state.sheet.rows`, then the pending row built from `plan.actions[kind=append_status_row].row`, highlighted, with pill **Pending approval**. After confirm, the table shows `state.sheet.rows` from the confirm response and the new row carries **Logged**. The table may scroll horizontally inside its card; the page never does. Show the most useful columns first on narrow screens.

**Step 3 · Approve.** Once a preview is pending, show a callout: *"Nothing has been posted yet. Approving sends this exact message and row — nothing can change after preview."* with primary **Approve & send update** (calls `POST /api/demo/confirm` with `{approval_token, session}`, `failure_mode` normal unless changed under the hood) and secondary **Reset demo** (`POST /api/demo/reset`).

**After confirm:** green success state *"Sent to Slack and logged in Google Sheets"*. Offer **Approve again** (re-sends the same token) and show the result plainly, e.g. *"Already sent — approving again did not post or log anything twice."* plus the row and message counts, which must not increase. If a failure mode produces `partial` or an error, say so plainly (e.g. "The sheet was updated but Slack failed; it will not be retried automatically") using the returned result/error.

## Under the hood (off by default)
Toggled from the top bar. Opens a dark slate panel (below the workflow, or a side drawer at ≥1280px) containing:
- **Simulate a problem** select (moved out of the main view): Normal, Slack error, Mid-confirm crash, Sheets error. Same `failure_mode` values as today.
- Live architecture trace of the latest call: four columns Tools → Services → Ports → Adapters, nodes from `web/src/graph.ts`, highlighting `trace[].node_id` from the latest response.
- MCP call log of this session, newest first: tool name (`list_projects`, `get_project_status`, `preview_status_update`, `confirm_action`), status, ms, approval token(s) with their phase from `state.plans`, approval events from `state.events`, and expandable raw request/response JSON. Include a **List projects** button here so `list_projects` can be seen.
Tool names, Ports/Adapters, tokens, and JSON appear only here (and in For engineers).

## How It Works tab
Keep hash routing: `#how-it-works` opens it, `#demo`/no hash opens Live Demo, back/forward work, demo state survives switching.
**For everyone (top):**
- Plain-English 3-step explainer: 1. Read status from Jira or GitHub → 2. Preview the exact Slack post and Sheet row → 3. Approve once to send.
- Four benefit cards: **No surprises** (the preview is frozen; approval sends exactly that), **No accidental double-posts** (approving twice, or a retry after a glitch, never writes twice), **Swappable tools** (Jira or GitHub today; Asana, Smartsheet, or Teams later), **Safe to try** (demo mode needs no accounts or API keys).
- **Try the live demo** button returns to Live Demo.
**For engineers (bottom, clearly labeled "For engineers"):**
- Architecture flow Tools → Services → Ports (`Tracker`, `StatusLog`, `Chat`, `ApprovalStore`) → Adapters.
- Install steps and the two config blocks already in `HowItWorks.tsx` (Demo mode, GitHub Issues tracker), byte-identical to `README.md`, each with a working **Copy** button and "Copied" feedback; where each config goes (Claude Desktop, Claude Code, Cursor).
- Tools / resources / prompts reference (4 / 3 / 2) with README descriptions.
- Quality and latency: 241 offline tests; latency table from `docs/TIMING.md` with exact values (`preview + confirm` p50 1.72 ms / p95 1.95 ms), captioned as in-process demo server latency, not human time saved.

## Out of scope
No changes to `api/`, `src/`, `tests/`, `vercel.json`. No new dependencies unless unavoidable (`@xyflow/react` may stay for the trace or be replaced by a simple CSS layout). No merge to `main`, no deploy.

## Acceptance criteria
1. `.venv/bin/pytest` passes 241; `npm --prefix web run lint` and `npm --prefix web run build` exit 0.
2. At 1440px and 390px: `document.documentElement.scrollWidth <= innerWidth`, no visible text under 12px, visible focus ring on every control reached by Tab.
3. Default load (Live Demo): Under the hood is closed; hero headline, badge, project switcher, and status tiles for Northwind Portal are visible; Slack and Sheets preview cards are visible in their empty state; the visible page text contains no raw JSON and none of `Ports`, `Adapters`, `list_projects`, `preview_status_update`, `confirm_action`.
4. Clicking **Preview weekly update** fills the Slack card with the exact preview message text and adds the highlighted pending row to the Sheets card, both marked Draft / Pending approval; `state.sheet.rows` is still empty.
5. Clicking **Approve & send update** changes both cards to Posted / Logged and the Sheets card shows the new row from the server. Clicking **Approve again** leaves the row count and message count unchanged.
6. Toggling **Under the hood** shows the dark panel with the latest tool name, approval token, architecture trace, and expandable JSON.
7. `#how-it-works` opens How It Works with the plain-English steps and four benefit cards above a "For engineers" section; Copy buttons copy the exact block text. Returning to Live Demo keeps the demo state (e.g. the confirmed row is still shown).
