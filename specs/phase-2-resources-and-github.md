# Phase 2: MCP Resources, Prompts, GitHub Issues Tracker, and Timing Benchmarks

## Goal & Users
Extend `project-status-mcp` from a tools-only MCP server to full MCP protocol coverage (read-only Resources + Prompts), add a second real $0 `Tracker` adapter backed by GitHub's public REST API, and replace the blank table in `docs/TIMING.md` with reproducible measured benchmark numbers. Used by MCP clients (Claude Desktop, Claude Code, MCP Inspector) and engineering reviewers verifying hexagonal architecture.

## Scope

### 1. MCP Resources (read-only, deterministic JSON)
Register three resources in `src/project_status/server.py` with `mime_type="application/json"`, wired through existing hexagonal services and ports (never mutating state or calling write adapters):
- `status://projects` — returns a deterministic JSON array of projects from `read_services.list_projects(resolved.tracker)`, sorted by `key`.
- `status://approvals` — returns a deterministic JSON array of approval records from `resolved.approvals`, sorted by `created_at` / `token`, containing `token`, `phase` (`pending` | `executing` | `completed` | `partial`), `project_key`, `week_start`, `week_end`, `expires_at`, and `outcome` (if finished).
- `status://audit/{token}` — resource template returning a deterministic JSON audit object for one token (`token`, `phase`, `plan`, `result`). Unknown tokens raise a clean error (`PlanNotFound` / MCP error) without leaking internals.
- Extend `ApprovalStore` protocol (`src/project_status/approval/store.py`) with read-only inspection methods (e.g., `list_records()` and `get_record(token)`) implemented in both `InMemoryApprovalStore` and `SqliteApprovalStore`.

### 2. MCP Prompts
Register two prompts in `src/project_status/server.py`:
- `weekly-status-brief(project_key: str, week_of: str | None = None)` — returns prompt messages directing the assistant to fetch `get_project_status`, summarize counts/blockers/due items without inventing numbers, call `preview_status_update`, and wait for explicit human approval before calling `confirm_action`.
- `blocker-escalation(project_key: str, week_of: str | None = None)` — returns prompt messages directing the assistant to inspect blockers and overdue items via `get_project_status`, list owners and blocker reasons, and draft an escalation message for human review without auto-posting.

### 3. GitHub Issues `Tracker` Adapter ($0 Public REST API)
- Implement `GitHubTracker` in `src/project_status/adapters/github/tracker.py` satisfying the `Tracker` protocol (`list_projects`, `list_work_items`) using `httpx` against `https://api.github.com/repos/{owner}/{repo}/issues`.
- Filter out pull requests (items containing a `"pull_request"` key), follow pagination (`Link` header / page param), include all open issues plus issues closed within `period`, and exclude historical closed issues before `period`.
- Map state + labels to `WorkState`: closed in `period` -> `DONE`; open with blocked label -> `BLOCKED`; open with in-progress label -> `IN_PROGRESS`; other open -> `TODO`. Map `assignee.login` to owner and `milestone.due_on` to due date when present.
- Config & wiring (`config.py`, `wiring.py`, `.env.example`):
  - Add `STATUS_TRACKER` (`jira` | `github`, default `jira`). `STATUS_MODE=demo` remains unchanged and uses `DemoTracker`.
  - Add `GITHUB_REPOS` (comma-separated `owner/repo` entries), optional `GITHUB_TOKEN` (sent as `Authorization: Bearer <token>` when set, redacted via `_presence` in `Settings.__repr__`, not required for public repos), optional `GITHUB_BLOCKED_LABELS` (default `blocked`), optional `GITHUB_IN_PROGRESS_LABELS` (default `in-progress,in progress`).
  - Raise `ProjectNotFound` for unknown keys and `UpstreamError` naming GitHub and HTTP status code (never response body or token) on 401/403/404/429/5xx or network failure.
- Unit-test thoroughly with mocked `httpx` transport/fixtures (zero live network calls in `pytest`).

### 4. Reproducible Timing Benchmark & `docs/TIMING.md`
- Add `scripts/benchmark_timing.py` that runs in `demo` mode against the real server/app wiring (no network), executes a warmup + measured iterations (e.g., 50 iterations) for core tools (`list_projects`, `get_project_status`, `preview_status_update`, `confirm_action`, full preview+confirm cycle) and new resources (`status://projects`, `status://approvals`, `status://audit/{token}`), and prints p50, p95, min, and max latencies in milliseconds.
- Update `docs/TIMING.md` with the real measured numbers from running `scripts/benchmark_timing.py`, recording the exact command, environment (OS, Python version, iteration count), and latency table (noting these are automated in-process demo-mode latencies).

## Out of Scope
- Do not modify `web/` or `api/index.py` demo behavior.
- No paid APIs, no GitHub OAuth, no GraphQL, and no new runtime dependencies outside `pyproject.toml`.

## Acceptance Criteria
1. `pytest` passes 100% (all 177 existing tests plus new tests covering Resources, Prompts, Memory + SQLite approval store record queries, `GitHubTracker` with mocked HTTP, and `STATUS_TRACKER=github` config/wiring).
2. MCP server exposes `status://projects`, `status://approvals`, and `status://audit/{token}` returning valid deterministic JSON; unknown audit token raises a clean error; reading resources never mutates store state.
3. MCP server exposes `weekly-status-brief` and `blocker-escalation` prompts returning structured messages referencing `project_key` and human-approval guardrails.
4. `GitHubTracker` satisfies `Tracker`: filters out PRs, paginates, excludes pre-period closed issues, maps labels/states accurately, works with or without `GITHUB_TOKEN`, redacts `GITHUB_TOKEN` in `Settings.__repr__`, and raises `ProjectNotFound` / `UpstreamError` properly.
5. `python3 scripts/benchmark_timing.py` exits 0 in demo mode and outputs p50/p95 latencies for tools and resources.
6. `docs/TIMING.md` contains real measured numbers, exact command, and environment metadata (no blank/TBD results table).
7. `cd web && npm run lint && npm run build` exits 0 with `web/` and `api/index.py` unchanged.
