// Shapes returned by api/index.py. Every call returns {result, error, trace, state, session}.

export type Layer = 'tool' | 'service' | 'port' | 'adapter'

export interface TraceStep {
  layer: Layer
  node_id: string
  label: string
  start_ms: number
  duration_ms: number
  status: 'ok' | 'error'
  detail: string
}

export type PlanPhase = 'pending' | 'executing' | 'completed' | 'partial' | 'expired'
export type EventPhase = 'pending' | 'executing' | 'completed' | 'partial' | 'released'

export interface ActionResult {
  kind: string
  ok: boolean
  detail: string
}

export interface ConfirmResult {
  approval_token: string
  outcome: 'completed' | 'partial'
  results: ActionResult[]
}

export interface PlanState {
  token: string
  project_key: string
  phase: PlanPhase
  created_at: string
  expires_at: string
  result: ConfirmResult | null
}

export interface ApprovalEvent {
  token: string
  phase: EventPhase
  at: string
}

export interface ChatMessage {
  channel_id: string
  text: string
}

export interface DemoState {
  plans: PlanState[]
  sheet: { headers: string[]; rows: string[][] }
  messages: ChatMessage[]
  events: ApprovalEvent[]
}

export interface Project {
  key: string
  name: string
  url: string | null
}

export interface Counts {
  todo: number
  in_progress: number
  blocked: number
  done_in_period: number
  open_count: number
}

export interface WorkItem {
  key: string
  title: string
  blocked_reason: string | null
}

export interface Snapshot {
  project: Project
  period: { start: string; end: string }
  counts: Counts
  blockers: WorkItem[]
}

export interface Preview {
  approval_token: string
  expires_at: string
  plan: {
    project_key: string
    snapshot: Snapshot
    actions: Array<
      | { kind: 'append_status_row'; spreadsheet_id: string; row: Record<string, string | number> }
      | { kind: 'post_chat_message'; message: ChatMessage }
    >
  }
}

export interface ApiError {
  code: string
  message: string
}

export interface DemoResponse<R = unknown> {
  result: R | null
  error: ApiError | null
  trace: TraceStep[]
  state: DemoState
  session: unknown
}

export type FailureMode = 'normal' | 'slack_error' | 'mid_confirm_crash' | 'sheets_error'

export const FAILURE_MODES: Record<FailureMode, string> = {
  normal: 'Normal',
  slack_error: 'Slack error',
  mid_confirm_crash: 'Mid-confirm crash',
  sheets_error: 'Sheets error',
}

export type Endpoint = 'list-projects' | 'get-status' | 'preview' | 'confirm' | 'reset'

export const EMPTY_STATE: DemoState = {
  plans: [],
  sheet: { headers: [], rows: [] },
  messages: [],
  events: [],
}

async function parse<R>(response: Response): Promise<DemoResponse<R>> {
  if (!response.ok) {
    throw new Error(`HTTP ${response.status}`)
  }
  return (await response.json()) as DemoResponse<R>
}

export async function call<R>(
  endpoint: Endpoint,
  body: Record<string, unknown>,
): Promise<DemoResponse<R>> {
  return parse<R>(
    await fetch(`/api/demo/${endpoint}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    }),
  )
}
