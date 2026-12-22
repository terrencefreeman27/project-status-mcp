# Timing

Two different things are here. The first is measured. The second is not.

1. **Server latency**: how long the server takes to answer a call. Automated.
2. **Time saved**: how many minutes a person saves on the weekly update. No one has run this yet.

## Server latency

Automated, in-process, demo-mode latencies. Each call goes through an in-process MCP client to the real server, services, and demo adapters. There is no network, no stdio pipe, no model, and no person in these numbers. Live mode adds the time Jira or GitHub, Sheets, and Slack take. Do not quote these as time saved.

```bash
.venv/bin/python scripts/benchmark_timing.py
```

| | |
| --- | --- |
| Date | 2026-12-21 |
| OS | macOS 26.5.1, arm64 |
| Python | 3.14.7 |
| MCP SDK | `mcp` 2.3.0 |
| Iterations | 50 measured, after 10 warmup, for each row |

| Call | p50 ms | p95 ms | min ms | max ms |
| --- | ---: | ---: | ---: | ---: |
| `list_projects` | 0.43 | 0.55 | 0.41 | 0.76 |
| `get_project_status` | 0.96 | 1.08 | 0.94 | 1.38 |
| `preview_status_update` | 1.28 | 1.44 | 1.25 | 3.96 |
| `confirm_action` | 0.45 | 0.53 | 0.44 | 0.62 |
| `preview + confirm` | 1.72 | 1.95 | 1.68 | 2.04 |
| `status://projects` | 0.32 | 0.38 | 0.31 | 0.42 |
| `status://approvals` | 0.40 | 0.47 | 0.39 | 0.77 |
| `status://audit/{token}` | 0.48 | 0.62 | 0.47 | 0.99 |

How to read it:

- Percentiles are nearest rank, so each one is a time that was measured. With 50 iterations, p95 is the third slowest.
- `confirm_action` runs a fresh preview each time. Making that preview is not timed.
- `preview + confirm` is both calls, one after the other, with no pause for approval.
- `status://approvals` and `status://audit/{token}` read a store that holds 10 plans.
- A second run will differ, most of all in the max column.

`--iterations` and `--warmup` change the counts. The script always uses demo mode, whatever the environment says, and exits nonzero if any call fails.

## Time saved

Nothing has been recorded. Do not invent a minute value, and do not drop a run because the checklist failed.

### What you are comparing

One project, one Monday-to-Sunday week, and this checklist:

- The counts match the source you exported.
- Every blocker is named.
- The spreadsheet row equals the approved plan.
- The chat text equals the approved plan.

Write the project, the week, and the checklist down before you start the timer.

### Before you time anything

Export the working set first. That export is the source of truth. If the board changes during a run, the score still uses the export.

Do one practice run of each path. Do not record the practice run.

Then do five manual runs and five assisted runs. Same project, same week, same checklist. A fresh assistant session for each assisted run. Use demo mode, or a sandbox project if you are on live mode. Do not time against a channel where a duplicate post would bother people.

### What to time

Manual path: the timer starts when you open the first tool (tracker, sheet, or chat) and stops when the row is saved and the message is sent.

Assisted path: the timer starts when you send the question and stops when `confirm_action` returns `completed`. If the run ends partial or the checklist fails, stop the timer anyway and record the run as failed.

Record minutes to one decimal place, and pass or fail for the checklist.

### How to score it

Report the median minutes of the five manual runs and the median minutes of the five assisted runs. Report how many of the five passed the checklist on each path. A failed checklist is a failed run. It stays in the median.

Record each run as a row with its path (manual or with the tool), its minutes, and pass or fail. Add the table to this file when there are runs to put in it.
