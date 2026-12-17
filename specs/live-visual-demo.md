# Spec: live visual demo

**Goal.** A $0 web demo on Vercel that runs the real `project_status` services in demo mode. A visitor runs the 4 tools, watches the hexagonal path (Tools → Services → Ports → Adapters) light up from real backend traces, sees approval state change, and triggers real failure recovery.

**Who.** Hiring managers, engineering managers, and recruiters arriving from the portfolio's Demo link. No sign-in, no setup.

**Taste references.** [React Flow dark mode](https://reactflow.dev/examples/styling/dark-mode) (hairline graph, adapted to light), [React Flow Turbo Flow](https://reactflow.dev/examples/styling/turbo-flow) (merging pipeline, mono subtitles, no glow), [Inngest](https://www.inngest.com/) (run rows + waterfall), [Resend](https://resend.com/) (mono payloads, status timeline), [Linear](https://linear.app/) (split-pane workbench). Visual rules: `DESIGN.md`.

## Scope
1. **Trace hook (`src/project_status/`).** Optional `TraceRecorder`, default no-op, so existing callers and tests do not change. Records ordered steps `{layer: tool|service|port|adapter, node_id, label, duration_ms, status, detail}` for `list_projects`, `get_project_status`, `preview_status_update`, `confirm_action`. Record at adapter boundaries by wrapping ports; do not change `services/update.py` logic.
2. **Demo bridge (`api/index.py`, FastAPI).** Refuses to start unless `STATUS_MODE=demo`; never imports live adapters or reads Jira/Sheets/Slack env. Endpoints: `GET /api/demo/state`, `POST /api/demo/{list-projects,get-status,preview,confirm,reset}`. Each response returns `{result, trace, state, session}`. `session` is a serialized snapshot (plans + phases, sheet rows, chat messages) that the client sends back on the next call, so preview → confirm → re-confirm survives cold starts.
3. **Failure modes** (wrap demo adapters; the real `confirm_action` decides the outcome):
   - `slack_error`: chat `post` raises `UpstreamError("Slack", 500)` after the sheet row lands → `partial`.
   - `mid_confirm_crash`: chat `post` raises a plain `RuntimeError` after the sheet row lands → `partial`.
   - `sheets_error`: sheet `append` raises `UpstreamError("Google Sheets", 503, before_write=True)` as the first action → plan released to `pending`; switching to Normal and confirming the same token succeeds.
4. **Web (`web/`: React + Vite + TypeScript + Tailwind + `@xyflow/react`) and `vercel.json`** (builds `web/`, routes `/api/*` to `api/index.py`).
   - Top bar: title, `DEMO MODE · 0 API KEYS` badge, project select (`PORTAL` / `BILL`), failure-mode select, Reset.
   - Graph: 4 columns. Tools (4 tool nodes) → Services (`read`, `update`) → Ports (Tracker, StatusLog, Chat, ApprovalStore) → Adapters (Demo Tracker, Demo Sheets, Demo Slack, Approval Store). Mono module subtitles. Lights the traced path in order.
   - Workbench: buttons List Projects, Get Project Status, Preview Status Update, Confirm Action, Re-confirm Token. Shows the frozen preview (sheet row, Slack text, token, expiry) before confirm.
   - Inspector: Trace Runs (expandable rows, waterfall, dark JSON request/response drawer); Status Log sheet table; `#project-status` Slack feed; Approval Store timeline.

## Out of scope
Live credentials or live tokens over HTTP. MCP Resources/Prompts and a GitHub Issues adapter (phase 2). Any change to `main`. Portfolio site changes.

## Acceptance criteria
1. `pytest` passes: all existing tests unchanged, plus new tests for trace order, each endpoint, re-confirm idempotency, the three failure modes, session round-trip, and the bridge refusing non-demo mode.
2. `cd web && npm run build` and `npm run lint` exit 0 with no TypeScript errors.
3. Preview then Confirm in the UI lights the traced nodes/edges, adds 1 row to the sheet panel, 1 message to the Slack panel, and moves the token `pending → executing → completed` in the timeline.
4. Re-confirm returns the stored result; sheet and Slack counts stay the same.
5. Slack Error and Mid-Confirm Crash each end in a visible `partial` pill with the detail text; Sheets Error shows `released` and the same token then confirms to `completed` in Normal mode.
6. At 1440px and 390px the page follows `DESIGN.md`, `document.documentElement.scrollWidth <= innerWidth`, and every control shows a focus ring on Tab.
7. Work is committed on `feat/live-visual-demo` and pushed to `origin/feat/live-visual-demo`; `main` is unchanged.
