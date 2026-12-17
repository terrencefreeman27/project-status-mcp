import type { ApiError, ConfirmResult, Preview, Project, Snapshot } from './api'
import type { PillKind } from './components/ui'

export type Outcome =
  | { tool: 'list_projects'; result: Project[] }
  | { tool: 'get_project_status'; result: Snapshot }
  | { tool: 'preview_status_update'; result: Preview }
  | { tool: 'confirm_action'; result: ConfirmResult }
  | { tool: string; error: ApiError; status: PillKind }

export function statusOf(last: Outcome): PillKind {
  if ('error' in last) return last.status
  if (last.tool === 'confirm_action') return (last.result as ConfirmResult).outcome
  if (last.tool === 'preview_status_update') return 'pending'
  return 'ok'
}

