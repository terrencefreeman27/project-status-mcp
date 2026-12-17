# DESIGN.md — project-status-mcp live demo

Standalone identity: **Crisp Light Ops Studio**. A light SaaS operations control plane. It does not follow the portfolio's dark schematic look.

References: React Flow (hairline graph, left-to-right pipeline, mono subtitles), Inngest (expandable run rows + step waterfall), Resend (mono payload logs, vertical status timeline), Linear (hairline split-pane workbench). Take structure from them, not their dark themes or glow.

## Tokens

| Token | Value | Use |
|---|---|---|
| `canvas` | `#F8FAFC` | App and graph background |
| `canvas-dot` | `#CBD5E1` | Graph dot grid (16px gap, 1px dots) |
| `surface` | `#FFFFFF` | Cards, panels, nodes |
| `border` | `#E2E8F0` | 1px hairlines everywhere |
| `shadow` | `0 1px 2px rgba(15,23,42,0.04)` | Cards and nodes only |
| `radius` | `8px` | Cards, nodes, inputs; pills are fully rounded |
| `ink` | `#0F172A` | Primary text |
| `ink-2` | `#475569` | Secondary text |
| `ink-muted` | `#64748B` | Labels, timestamps, mono subtitles (min size 12px) |
| `code-bg` / `code-fg` | `#0F172A` / `#E2E8F0` | JSON inspector drawer **only**. No other dark surface. |

### Layer colors
Used as a 3px left accent strip on nodes, small badges, and active edges. Never as fills larger than a badge, never with glow.

| Layer | Color |
|---|---|
| Tools / MCP | Indigo `#4F46E5` |
| Tracker (Jira / Demo) | Blue `#2563EB` |
| StatusLog (Google Sheets) | Emerald `#059669` |
| Chat (Slack) | Violet `#7C3AED` |
| ApprovalStore (SQLite / memory) | Amber `#D97706` |

Inactive edges: `#CBD5E1`, 1.5px. Active edge: layer color of the target node, 2px.

### Approval pills (bg / text)
These match the store's real phases (`approval/memory.py`) plus two derived events.

| Pill | bg / text | Meaning |
|---|---|---|
| `pending` | `#FEF3C7` / `#92400E` | Stored, not yet confirmed |
| `executing` | `#E0E7FF` / `#3730A3` | Claimed, writes running |
| `completed` | `#D1FAE5` / `#065F46` | All writes succeeded |
| `partial` | `#FFE4E6` / `#9F1239` | A write may have landed; never re-run |
| `released` (event) | `#E0F2FE` / `#075985` | executing → pending, nothing written |
| `expired` (derived) | `#F1F5F9` / `#475569` | Past `expires_at` |

All pill and text pairs must meet WCAG AA (4.5:1) on their background.

## Type
- UI: **Inter** 400/500/600. Sizes: 12 label, 14 body, 16 panel title, 20 page title. Line height 1.5.
- Mono: **JetBrains Mono** 400/500 for tool names, module subtitles (`services/update.py`), approval tokens, timestamps, sheet cells, and JSON.
- Load both from Google Fonts or `@fontsource` (free).

## Spacing and layout
- 4px base scale: 4, 8, 12, 16, 24, 32.
- Panel padding 16px; gaps between panels 16px; page gutter 24px (16px under 640px).
- Desktop (≥1280px): top bar, then graph canvas (left, ~60%) beside the workbench (right, ~40%), then a full-width inspector row.
- Mobile (390px): one column in this order: top bar, workbench, graph (horizontally fitted with `fitView`, not scrolled), inspector panels. No horizontal page overflow.

## Components
- **Node:** surface card, 1px border, 3px left strip in layer color, title in Inter 14/600, mono subtitle 12px `ink-muted`. Active: border becomes layer color. Done: small check badge.
- **Button:** primary `ink` bg with white text; secondary white with border. 32px tall, 8px radius.
- **Select:** white, 1px border, 32px tall.
- **Badge** `DEMO MODE · 0 API KEYS`: mono 12px, `#EEF2FF` / `#3730A3`.
- **Trace row:** collapsed row shows tool name (mono), status pill, total ms, time. Expanded shows a step waterfall (bars colored by layer) and the dark JSON drawer.
- **Timeline:** vertical 1px line with a pill per transition, mono timestamp at right.

## Motion
- Only the active path animates: nodes and edges light up in trace order, about 150ms per step.
- No glow, no bouncing, no looping animation at rest.
- Under `prefers-reduced-motion: reduce`, show the final lit path at once with no animation.

## Accessibility
- Visible focus ring on every control: 2px `#4F46E5` outline, 2px offset.
- Every select and icon button has an accessible label.
- Status is never color-only: pills always carry their text.
