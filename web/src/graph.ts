import type { Layer, TraceStep } from './api'

// Node ids match src/project_status/tracing.py and api/index.py.

export type Family = 'tool' | 'service' | 'tracker' | 'log' | 'chat' | 'store'

export const FAMILY_COLOR: Record<Family, string> = {
  tool: '#4F46E5',
  service: '#0F172A',
  tracker: '#2563EB',
  log: '#059669',
  chat: '#7C3AED',
  store: '#D97706',
}

export interface GraphNodeDef {
  id: string
  title: string
  subtitle: string
  family: Family
  column: number
  row: number
}

export const COLUMNS = ['Tools', 'Services', 'Ports', 'Adapters']

export const GRAPH_NODES: GraphNodeDef[] = [
  { id: 'tool.list_projects', title: 'List projects', subtitle: 'list_projects', family: 'tool', column: 0, row: 0 },
  { id: 'tool.get_project_status', title: 'Get project status', subtitle: 'get_project_status', family: 'tool', column: 0, row: 1 },
  { id: 'tool.preview_status_update', title: 'Preview update', subtitle: 'preview_status_update', family: 'tool', column: 0, row: 2 },
  { id: 'tool.confirm_action', title: 'Confirm action', subtitle: 'confirm_action', family: 'tool', column: 0, row: 3 },
  { id: 'service.read', title: 'read', subtitle: 'services/read.py', family: 'service', column: 1, row: 0.5 },
  { id: 'service.update', title: 'update', subtitle: 'services/update.py', family: 'service', column: 1, row: 2.5 },
  { id: 'port.tracker', title: 'Tracker', subtitle: 'ports/tracker.py', family: 'tracker', column: 2, row: 0 },
  { id: 'port.status_log', title: 'StatusLog', subtitle: 'ports/status_log.py', family: 'log', column: 2, row: 1 },
  { id: 'port.chat', title: 'Chat', subtitle: 'ports/chat.py', family: 'chat', column: 2, row: 2 },
  { id: 'port.approvals', title: 'ApprovalStore', subtitle: 'approval/store.py', family: 'store', column: 2, row: 3 },
  { id: 'adapter.demo_tracker', title: 'Demo Tracker', subtitle: 'demo/tracker.py', family: 'tracker', column: 3, row: 0 },
  { id: 'adapter.demo_sheets', title: 'Demo Sheets', subtitle: 'demo/status_log.py', family: 'log', column: 3, row: 1 },
  { id: 'adapter.demo_slack', title: 'Demo Slack', subtitle: 'demo/chat.py', family: 'chat', column: 3, row: 2 },
  { id: 'adapter.approval_store', title: 'Approval Store', subtitle: 'approval/memory.py', family: 'store', column: 3, row: 3 },
]

export const GRAPH_EDGES: Array<[string, string]> = [
  ['tool.list_projects', 'service.read'],
  ['tool.get_project_status', 'service.read'],
  ['tool.preview_status_update', 'service.update'],
  ['tool.confirm_action', 'service.update'],
  ['service.read', 'port.tracker'],
  ['service.update', 'port.tracker'],
  ['service.update', 'port.status_log'],
  ['service.update', 'port.chat'],
  ['service.update', 'port.approvals'],
  ['port.tracker', 'adapter.demo_tracker'],
  ['port.status_log', 'adapter.demo_sheets'],
  ['port.chat', 'adapter.demo_slack'],
  ['port.approvals', 'adapter.approval_store'],
]

const FAMILY_BY_ID = new Map(GRAPH_NODES.map((node) => [node.id, node.family]))

export function familyOf(nodeId: string): Family {
  return FAMILY_BY_ID.get(nodeId) ?? 'service'
}

export function layerColor(step: { layer: Layer; node_id: string }): string {
  return FAMILY_COLOR[familyOf(step.node_id)]
}

export const edgeId = (source: string, target: string) => `${source}->${target}`

export interface LitPath {
  nodes: Map<string, 'ok' | 'error'>
  edges: Set<string>
  current: string | null
}

/** Nodes and edges touched by the first `count` steps, in trace order. */
export function litPath(steps: TraceStep[], count: number): LitPath {
  const nodes = new Map<string, 'ok' | 'error'>()
  const edges = new Set<string>()
  let tool: string | null = null
  let service: string | null = null
  let port: string | null = null
  const shown = steps.slice(0, count)
  for (const step of shown) {
    const previous = nodes.get(step.node_id)
    nodes.set(step.node_id, previous === 'error' || step.status === 'error' ? 'error' : 'ok')
    if (step.layer === 'tool') tool = step.node_id
    if (step.layer === 'service') {
      service = step.node_id
      if (tool) edges.add(edgeId(tool, service))
    }
    if (step.layer === 'port') {
      port = step.node_id
      if (service) edges.add(edgeId(service, port))
    }
    if (step.layer === 'adapter' && port) edges.add(edgeId(port, step.node_id))
  }
  return { nodes, edges, current: shown.at(-1)?.node_id ?? null }
}
