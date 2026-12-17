import { useEffect, useMemo, useRef } from 'react'
import {
  Background,
  BackgroundVariant,
  Handle,
  Position,
  ReactFlow,
  ReactFlowProvider,
  useReactFlow,
  type Edge,
  type Node,
  type NodeProps,
} from '@xyflow/react'
import type { TraceStep } from '../api'
import {
  COLUMNS,
  FAMILY_COLOR,
  GRAPH_EDGES,
  GRAPH_NODES,
  edgeId,
  litPath,
  type Family,
} from '../graph'

const COLUMN_GAP = 272
const ROW_GAP = 84
const NODE_WIDTH = 212

type LayerData = {
  title: string
  subtitle: string
  family: Family
  state: 'idle' | 'current' | 'ok' | 'error'
}
type LayerNode = Node<LayerData, 'layer'>
type ColumnNode = Node<{ title: string }, 'column'>

function LayerNodeView({ data }: NodeProps<LayerNode>) {
  const color = FAMILY_COLOR[data.family]
  const lit = data.state !== 'idle'
  return (
    <div
      className="relative flex items-center gap-2 overflow-hidden rounded-lg border bg-surface py-2 pr-3 pl-4 shadow-card"
      style={{ width: NODE_WIDTH, borderColor: lit ? color : '#E2E8F0' }}
    >
      <span aria-hidden className="absolute inset-y-0 left-0 w-[3px]" style={{ background: color }} />
      <Handle type="target" position={Position.Left} isConnectable={false} />
      <div className="min-w-0 flex-1">
        <div className="truncate text-[14px] leading-5 font-semibold text-ink">{data.title}</div>
        <div className="truncate font-mono text-[12px] leading-4 text-ink-muted">{data.subtitle}</div>
      </div>
      {data.state === 'ok' && (
        <span
          className="flex h-4 w-4 shrink-0 items-center justify-center rounded-full text-[12px] leading-none text-white"
          style={{ background: color }}
          role="img"
          aria-label="done"
        >
          ✓
        </span>
      )}
      {data.state === 'error' && (
        <span className="shrink-0 rounded-full bg-[#FFE4E6] px-1.5 font-mono text-[12px] leading-4 text-[#9F1239]">
          error
        </span>
      )}
      <Handle type="source" position={Position.Right} isConnectable={false} />
    </div>
  )
}

function ColumnNodeView({ data }: NodeProps<ColumnNode>) {
  return (
    <div
      className="text-[12px] font-medium tracking-wide text-ink-muted uppercase"
      style={{ width: NODE_WIDTH }}
    >
      {data.title}
    </div>
  )
}

const nodeTypes = { layer: LayerNodeView, column: ColumnNodeView }

function FitOnResize({ target }: { target: React.RefObject<HTMLDivElement | null> }) {
  const { fitView } = useReactFlow()
  useEffect(() => {
    const element = target.current
    if (!element) return
    const observer = new ResizeObserver(() => {
      void fitView({ padding: 0.06 })
    })
    observer.observe(element)
    return () => observer.disconnect()
  }, [fitView, target])
  return null
}

interface GraphProps {
  steps: TraceStep[]
  revealed: number
}

function GraphCanvas({ steps, revealed }: GraphProps) {
  const wrapper = useRef<HTMLDivElement>(null)
  const lit = useMemo(() => litPath(steps, revealed), [steps, revealed])
  const finished = revealed >= steps.length

  const nodes = useMemo<Array<LayerNode | ColumnNode>>(() => {
    const columns: ColumnNode[] = COLUMNS.map((title, index) => ({
      id: `column.${index}`,
      type: 'column',
      position: { x: index * COLUMN_GAP, y: 0 },
      data: { title },
      draggable: false,
      selectable: false,
      focusable: false,
    }))
    const layers: LayerNode[] = GRAPH_NODES.map((def) => {
      const status = lit.nodes.get(def.id)
      let state: LayerData['state'] = 'idle'
      if (status === 'error') state = 'error'
      else if (status === 'ok') state = !finished && lit.current === def.id ? 'current' : 'ok'
      return {
        id: def.id,
        type: 'layer',
        position: { x: def.column * COLUMN_GAP, y: 32 + def.row * ROW_GAP },
        data: { title: def.title, subtitle: def.subtitle, family: def.family, state },
        draggable: false,
        selectable: false,
        focusable: false,
      }
    })
    return [...columns, ...layers]
  }, [lit, finished])

  const edges = useMemo<Edge[]>(
    () =>
      GRAPH_EDGES.map(([source, target]) => {
        const id = edgeId(source, target)
        const active = lit.edges.has(id)
        const family = GRAPH_NODES.find((node) => node.id === target)?.family ?? 'service'
        return {
          id,
          source,
          target,
          focusable: false,
          selectable: false,
          zIndex: active ? 1 : 0,
          style: {
            stroke: active ? FAMILY_COLOR[family] : '#CBD5E1',
            strokeWidth: active ? 2 : 1.5,
          },
        }
      }),
    [lit],
  )

  return (
    <div ref={wrapper} className="h-full w-full">
      <ReactFlow
        nodes={nodes}
        edges={edges}
        nodeTypes={nodeTypes}
        fitView
        fitViewOptions={{ padding: 0.06 }}
        minZoom={0.2}
        nodesDraggable={false}
        nodesConnectable={false}
        nodesFocusable={false}
        edgesFocusable={false}
        elementsSelectable={false}
        panOnDrag={false}
        panOnScroll={false}
        zoomOnScroll={false}
        zoomOnPinch={false}
        zoomOnDoubleClick={false}
        preventScrolling={false}
        aria-label="Hexagonal path: tools, services, ports, adapters"
      >
        <Background variant={BackgroundVariant.Dots} gap={16} size={1} color="#CBD5E1" bgColor="#F8FAFC" />
        <FitOnResize target={wrapper} />
      </ReactFlow>
    </div>
  )
}

export default function Graph(props: GraphProps) {
  return (
    <ReactFlowProvider>
      <GraphCanvas {...props} />
    </ReactFlowProvider>
  )
}
