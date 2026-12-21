import { Fragment, useEffect, useMemo, useRef, useSyncExternalStore } from 'react'
import {
  Background,
  BackgroundVariant,
  Handle,
  Position,
  ReactFlow,
  ReactFlowProvider,
  useNodesInitialized,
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
  type GraphNodeDef,
  type LitPath,
} from '../graph'

const COLUMN_GAP = 272
const ROW_GAP = 84
const NODE_WIDTH = 212
// At least 16px between the outermost nodes and the canvas edge.
const FIT_VIEW = { padding: '24px' } as const
const IDLE_BORDER = '#E2E8F0'
const IDLE_EDGE = '#CBD5E1'
// Text color of the `partial` pill in DESIGN.md, already used by the error badge.
const ERROR_COLOR = '#9F1239'
const NARROW_QUERY = '(max-width: 639px)'

type NodeState = 'idle' | 'current' | 'ok' | 'error'
type LayerData = {
  title: string
  subtitle: string
  family: Family
  state: NodeState
}
type LayerNode = Node<LayerData, 'layer'>
type ColumnNode = Node<{ title: string }, 'column'>

function nodeState(id: string, lit: LitPath, finished: boolean): NodeState {
  const status = lit.nodes.get(id)
  if (status === 'error') return 'error'
  if (status === 'ok') return !finished && lit.current === id ? 'current' : 'ok'
  return 'idle'
}

function borderColor(data: LayerData): string {
  if (data.state === 'error') return ERROR_COLOR
  return data.state === 'idle' ? IDLE_BORDER : FAMILY_COLOR[data.family]
}

function edgeColor(lit: LitPath, source: string, target: string, family: Family): string {
  if (!lit.edges.has(edgeId(source, target))) return IDLE_EDGE
  return lit.nodes.get(target) === 'error' ? ERROR_COLOR : FAMILY_COLOR[family]
}

function StateBadge({ data }: { data: LayerData }) {
  if (data.state === 'ok') {
    return (
      <span
        className="flex h-4 w-4 shrink-0 items-center justify-center rounded-full text-[12px] leading-none text-white"
        style={{ background: FAMILY_COLOR[data.family] }}
        role="img"
        aria-label="done"
      >
        ✓
      </span>
    )
  }
  if (data.state === 'error') {
    return (
      <span className="shrink-0 rounded-full bg-[#FFE4E6] px-1.5 font-mono text-[12px] leading-4 text-[#9F1239]">
        error
      </span>
    )
  }
  return null
}

interface NodeCardProps {
  data: LayerData
  width?: number
  /** Narrow cards: the title wraps on its own row and the badge sits beside the subtitle. */
  stacked?: boolean
  children?: React.ReactNode
}

function NodeCard({ data, width, stacked = false, children }: NodeCardProps) {
  return (
    <div
      className="relative flex min-w-0 items-center gap-2 overflow-hidden rounded-lg border bg-surface py-2 pr-3 pl-4 shadow-card"
      style={{ width, borderColor: borderColor(data) }}
    >
      <span aria-hidden className="absolute inset-y-0 left-0 w-[3px]" style={{ background: FAMILY_COLOR[data.family] }} />
      <div className="min-w-0 flex-1">
        <div className={`text-[14px] leading-5 font-semibold text-ink ${stacked ? 'break-words' : 'truncate'}`}>
          {data.title}
        </div>
        <div className="flex items-center gap-2">
          <div className="min-w-0 flex-1 truncate font-mono text-[12px] leading-4 text-ink-muted" title={data.subtitle}>
            {data.subtitle}
          </div>
          {stacked && <StateBadge data={data} />}
        </div>
      </div>
      {!stacked && <StateBadge data={data} />}
      {children}
    </div>
  )
}

function LayerNodeView({ data }: NodeProps<LayerNode>) {
  return (
    <NodeCard data={data} width={NODE_WIDTH}>
      <Handle type="target" position={Position.Left} isConnectable={false} />
      <Handle type="source" position={Position.Right} isConnectable={false} />
    </NodeCard>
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

/** Refit once nodes are measured and whenever the canvas changes size. */
function FitView({ target }: { target: React.RefObject<HTMLDivElement | null> }) {
  const { fitView } = useReactFlow()
  const measured = useNodesInitialized()
  useEffect(() => {
    const element = target.current
    if (!element || !measured) return
    let frame = 0
    const refit = () => {
      cancelAnimationFrame(frame)
      frame = requestAnimationFrame(() => void fitView(FIT_VIEW))
    }
    const observer = new ResizeObserver(refit)
    observer.observe(element)
    refit()
    return () => {
      cancelAnimationFrame(frame)
      observer.disconnect()
    }
  }, [fitView, measured, target])
  return null
}

function subscribeNarrow(onChange: () => void) {
  const query = window.matchMedia(NARROW_QUERY)
  query.addEventListener('change', onChange)
  return () => query.removeEventListener('change', onChange)
}

function useNarrow(): boolean {
  return useSyncExternalStore(subscribeNarrow, () => window.matchMedia(NARROW_QUERY).matches)
}

interface GraphProps {
  steps: TraceStep[]
  revealed: number
}

interface LitProps {
  lit: LitPath
  finished: boolean
}

function FlowCanvas({ lit, finished }: LitProps) {
  const wrapper = useRef<HTMLDivElement>(null)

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
    const layers: LayerNode[] = GRAPH_NODES.map((def) => ({
      id: def.id,
      type: 'layer',
      position: { x: def.column * COLUMN_GAP, y: 32 + def.row * ROW_GAP },
      data: { title: def.title, subtitle: def.subtitle, family: def.family, state: nodeState(def.id, lit, finished) },
      draggable: false,
      selectable: false,
      focusable: false,
    }))
    return [...columns, ...layers]
  }, [lit, finished])

  const edges = useMemo<Edge[]>(
    () =>
      GRAPH_EDGES.map(([source, target]) => {
        const active = lit.edges.has(edgeId(source, target))
        const family = GRAPH_NODES.find((node) => node.id === target)?.family ?? 'service'
        return {
          id: edgeId(source, target),
          source,
          target,
          focusable: false,
          selectable: false,
          zIndex: active ? 1 : 0,
          style: {
            stroke: edgeColor(lit, source, target, family),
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
        fitViewOptions={FIT_VIEW}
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
        <Background variant={BackgroundVariant.Dots} gap={16} size={1} color={IDLE_EDGE} bgColor="#F8FAFC" />
        <FitView target={wrapper} />
      </ReactFlow>
    </div>
  )
}

const byColumn = (column: number) => GRAPH_NODES.filter((node) => node.column === column)

function cardData(def: GraphNodeDef, { lit, finished }: LitProps): LayerData {
  return { title: def.title, subtitle: def.subtitle, family: def.family, state: nodeState(def.id, lit, finished) }
}

function BandTitle({ children }: { children: React.ReactNode }) {
  return <h3 className="text-[12px] font-medium tracking-wide text-ink-muted uppercase">{children}</h3>
}

/** Under 640px: the same path, stacked top to bottom at full text size. */
function StackedGraph(props: LitProps) {
  const ports = byColumn(2)
  const adapters = byColumn(3)
  return (
    <div className="flex flex-col gap-4 p-4" role="group" aria-label="Hexagonal path: tools, services, ports, adapters">
      {[0, 1].map((column) => (
        <div key={column} className="flex flex-col gap-2">
          <BandTitle>{COLUMNS[column]}</BandTitle>
          <div className="grid grid-cols-2 gap-2">
            {byColumn(column).map((def) => (
              <NodeCard key={def.id} data={cardData(def, props)} stacked />
            ))}
          </div>
        </div>
      ))}
      <div className="flex flex-col gap-2">
        <div className="grid grid-cols-[1fr_16px_1fr] gap-x-2">
          <BandTitle>{COLUMNS[2]}</BandTitle>
          <span />
          <BandTitle>{COLUMNS[3]}</BandTitle>
        </div>
        <div className="grid grid-cols-[1fr_16px_1fr] items-center gap-x-2 gap-y-2">
          {ports.map((port) => {
            const adapter = adapters.find((def) => def.row === port.row)
            if (!adapter) return null
            const active = props.lit.edges.has(edgeId(port.id, adapter.id))
            return (
              <Fragment key={port.id}>
                <NodeCard data={cardData(port, props)} stacked />
                <span
                  aria-hidden
                  className="block"
                  style={{
                    height: active ? 2 : 1.5,
                    background: edgeColor(props.lit, port.id, adapter.id, adapter.family),
                  }}
                />
                <NodeCard data={cardData(adapter, props)} stacked />
              </Fragment>
            )
          })}
        </div>
      </div>
    </div>
  )
}

function GraphCanvas({ steps, revealed }: GraphProps) {
  const lit = useMemo(() => litPath(steps, revealed), [steps, revealed])
  const finished = revealed >= steps.length
  const narrow = useNarrow()
  return narrow ? <StackedGraph lit={lit} finished={finished} /> : <FlowCanvas lit={lit} finished={finished} />
}

export default function Graph(props: GraphProps) {
  return (
    <ReactFlowProvider>
      <GraphCanvas {...props} />
    </ReactFlowProvider>
  )
}
