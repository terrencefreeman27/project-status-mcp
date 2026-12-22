# Spec: How It Works tab

## Goal
Give recruiters and hiring managers context one click away from the live demo: what the server does, how the approval gate works, how to connect it to their own AI client, and the architecture with measured latency. The interactive studio stays the landing screen.

## Who uses it
Visitors to https://project-status-mcp.vercel.app (recruiters, hiring managers, engineers evaluating the project).

## Scope
- **Navigation.** Segmented control in the existing top bar: `Live Demo` | `How It Works`. Implemented as two buttons with `aria-pressed`, or a `role="tablist"` with `role="tab"` + `aria-selected` and matching `role="tabpanel"`. Default is `Live Demo` on a plain load. URL hash syncs both ways: `#how-it-works` opens How It Works, `#demo` or no hash opens Live Demo; browser back/forward works. The page `<title>` may change per view.
- **State.** Switching views must not reset the Live Demo (selected project, failure mode, runs, trace, preview). Keep the demo mounted and hide it, or lift its state.
- **How It Works** is four hairline cards on the `#F8FAFC` canvas, in this order:
  1. **What it solves.** 2–3 plain sentences: an AI assistant can read a tracker and draft a weekly update, but writing straight to Slack and Google Sheets is risky. This server splits every write into preview → human approval → confirm. Preview stores the exact row and message and returns a token; confirm runs only that stored plan, and a second confirm with the same token returns the stored result without writing again.
  2. **How the 3-step flow works.** Three numbered steps: **Read** (`list_projects`, `get_project_status`, no approval needed) → **Preview** (`preview_status_update`: builds the row and chat text, stores the plan, returns a token, writes nothing) → **Confirm** (`confirm_action`: runs the stored plan once; idempotent on retry). One primary button, **Try the live demo**, switches to Live Demo and moves focus to the `Live Demo` control.
  3. **How to use it with your AI.** Short install steps from `README.md` (`python3 -m venv .venv`, `.venv/bin/pip install -e .`), then two config blocks, each with a **Copy** button that copies the exact block text and shows visible + screen-reader feedback ("Copied", via `aria-live`):
     - **Demo mode** (`STATUS_MODE` unset or `demo`, no API keys): the `mcpServers` JSON from `README.md` exactly (command = `/absolute/path/to/project-status-mcp/.venv/bin/python`, args `["-m", "project_status"]`, cwd).
     - **GitHub Issues tracker** (live mode, GitHub REST API is free): the same JSON plus `"env": { "STATUS_MODE": "live", "STATUS_TRACKER": "github", "GITHUB_REPOS": "owner/repo", ... }`. Label it accurately: posting to Google Sheets and Slack in live mode still needs the Sheets and Slack values from `.env.example`; public repos need no `GITHUB_TOKEN` (60 requests/hour limit).
     - Note where the config goes: Claude Desktop `claude_desktop_config.json`, Claude Code `.mcp.json`, Cursor `.cursor/mcp.json`.
     - Compact reference of **4 tools** (`list_projects`, `get_project_status`, `preview_status_update`, `confirm_action`), **3 resources** (`status://projects`, `status://approvals`, `status://audit/{token}`), **2 prompts** (`weekly-status-brief`, `blocker-escalation`), each with the one-line description from `README.md`. Names in JetBrains Mono.
  4. **Architecture & measured latency.** 2–3 sentences on the hexagonal split: tools → services → ports (`Tracker`, `StatusLog`, `Chat`, `ApprovalStore`) → adapters (demo memory, Jira, GitHub Issues, Google Sheets, Slack, SQLite); swapping the tracker does not change the tools. Then the latency table from `docs/TIMING.md` with its exact p50/p95 values: `list_projects` 0.43 / 0.55, `get_project_status` 0.96 / 1.08, `preview_status_update` 1.28 / 1.44, `confirm_action` 0.45 / 0.53, `preview + confirm` 1.72 / 1.95, `status://projects` 0.32 / 0.38, `status://approvals` 0.40 / 0.47, `status://audit/{token}` 0.48 / 0.62 (ms). Caption: in-process, demo-mode server latency, no network, no model; not time saved.

## Design (follow `DESIGN.md`, Crisp Light Ops Studio)
- Cards: `#FFFFFF`, 1px `#E2E8F0`, 8px radius, card shadow, 16px padding; 24px page gutter (16px under 640px).
- Text: Inter; 20 page title, 16 section titles, 14 body, 12 labels. Nothing under 12px. Colors only from the token set.
- Dark `#0F172A` / `#E2E8F0` surface allowed only inside the two config code blocks. Code blocks scroll inside themselves if long; the page never scrolls horizontally.
- Layer colors only as small accents (step numbers, left strips, badges).
- Buttons 32px tall per `DESIGN.md`. Visible 2px `#4F46E5` focus ring on every control.
- Reference and latency tables become stacked rows under 640px rather than overflowing.

## Out of scope
No changes to `api/index.py`, Python code under `src/`, `tests/`, `vercel.json`, or existing Live Demo behavior. No new dependencies unless unavoidable. No merge to `main`, no deploy.

## Acceptance criteria
1. Plain load and `/#demo` show the current Live Demo, unchanged; `/#how-it-works` opens How It Works directly.
2. Clicking/keyboard-activating `How It Works` shows the four sections in the order above with the headings above; the active control is exposed via `aria-pressed` or `aria-selected`.
3. Switching to How It Works and back keeps the demo's state (e.g., a preview token still shown).
4. **Try the live demo** returns to Live Demo and focuses the `Live Demo` control.
5. Each **Copy** button puts the exact displayed block text on the clipboard and shows "Copied".
6. Tool, resource, prompt names and all latency numbers match `README.md` / `docs/TIMING.md` exactly.
7. At 1440px and 390px: no text under 12px, `document.documentElement.scrollWidth <= innerWidth`, Tab reaches every tab/toggle, copy, and jump button with a visible focus ring.
8. `.venv/bin/pytest`, `npm --prefix web run lint`, `npm --prefix web run build` all exit 0.
