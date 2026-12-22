import type { TraceStep } from './api'

// Node ids match src/project_status/tracing.py and api/index.py.

type Family = 'tool' | 'service' | 'tracker' | 'log' | 'chat' | 'store'

export const FAMILY_COLOR: Record<Family, string> = {
  tool: '#4F46E5',
  service: '#94A3B8',
  tracker: '#2563EB',
  log: '#059669',
  chat: '#7C3AED',
  store: '#D97706',
}

interface GraphNode {
  id: string
  title: string
  subtitle: string
  family: Family
}

export const GRAPH_COLUMNS: Array<{ title: string; nodes: GraphNode[] }> = [
  {
    title: 'Tools',
    nodes: [
      { id: 'tool.list_projects', title: 'List projects', subtitle: 'list_projects', family: 'tool' },
      { id: 'tool.get_project_status', title: 'Get project status', subtitle: 'get_project_status', family: 'tool' },
      { id: 'tool.preview_status_update', title: 'Preview update', subtitle: 'preview_status_update', family: 'tool' },
      { id: 'tool.confirm_action', title: 'Confirm action', subtitle: 'confirm_action', family: 'tool' },
    ],
  },
  {
    title: 'Services',
    nodes: [
      { id: 'service.read', title: 'read', subtitle: 'services/read.py', family: 'service' },
      { id: 'service.update', title: 'update', subtitle: 'services/update.py', family: 'service' },
    ],
  },
  {
    title: 'Ports',
    nodes: [
      { id: 'port.tracker', title: 'Tracker', subtitle: 'ports/tracker.py', family: 'tracker' },
      { id: 'port.status_log', title: 'StatusLog', subtitle: 'ports/status_log.py', family: 'log' },
      { id: 'port.chat', title: 'Chat', subtitle: 'ports/chat.py', family: 'chat' },
      { id: 'port.approvals', title: 'ApprovalStore', subtitle: 'approval/store.py', family: 'store' },
    ],
  },
  {
    title: 'Adapters',
    nodes: [
      { id: 'adapter.demo_tracker', title: 'Demo Tracker', subtitle: 'demo/tracker.py', family: 'tracker' },
      { id: 'adapter.demo_sheets', title: 'Demo Sheets', subtitle: 'demo/status_log.py', family: 'log' },
      { id: 'adapter.demo_slack', title: 'Demo Slack', subtitle: 'demo/chat.py', family: 'chat' },
      { id: 'adapter.approval_store', title: 'Approval Store', subtitle: 'approval/memory.py', family: 'store' },
    ],
  },
]

/** Every node the trace touched. An error on any visit wins. */
export function visitedNodes(steps: TraceStep[]): Map<string, 'ok' | 'error'> {
  const visited = new Map<string, 'ok' | 'error'>()
  for (const { node_id, status } of steps) {
    if (visited.get(node_id) !== 'error') visited.set(node_id, status)
  }
  return visited
}
