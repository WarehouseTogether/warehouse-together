import type { HandsetFlowEdge, HandsetProcessFlow } from './api'

export const FLOW_COLUMN_WIDTH = 270
export const FLOW_ROW_HEIGHT = 110

/**
 * The column of each node of a derived handset flow, reading left to right:
 * the number of steps from the start. Ends are pushed to the last column.
 */
export function rankHandsetFlow(flow: HandsetProcessFlow): Map<string, number> {
  const outgoing = new Map<string, string[]>()
  const hasIncoming = new Set<string>()
  for (const edge of flow.edges) {
    outgoing.set(edge.from, [...(outgoing.get(edge.from) || []), edge.to])
    if (edge.from !== edge.to) hasIncoming.add(edge.to)
  }

  const rank = new Map<string, number>()
  const walk = (root: string) => {
    if (rank.has(root)) return
    rank.set(root, 0)
    const queue = [root]
    while (queue.length) {
      const current = queue.shift() as string
      for (const next of outgoing.get(current) || []) {
        if (rank.has(next)) continue
        rank.set(next, (rank.get(current) as number) + 1)
        queue.push(next)
      }
    }
  }

  const ids = flow.nodes.map(node => node.id)
  if (ids.includes('start')) walk('start')
  ids.filter(id => !hasIncoming.has(id)).forEach(walk)
  ids.forEach(walk)

  const lastColumn = Math.max(0, ...rank.values()) + 1
  for (const node of flow.nodes) {
    if (node.kind === 'exit' || node.kind === 'unknown') rank.set(node.id, lastColumn)
  }
  return rank
}

/**
 * Edges that clutter the diagram: a way out of the process, a stage that repeats itself,
 * or a step back to an earlier column (usually the operator pressing back).
 */
export type FlowEdgeRole = 'exit' | 'loop' | 'back'

export function flowEdgeRole(edge: HandsetFlowEdge, rank: Map<string, number>): FlowEdgeRole | null {
  if (edge.kind === 'exit') return 'exit'
  if (edge.from === edge.to) return 'loop'
  if (edge.kind === 'transition' && (rank.get(edge.to) ?? 0) < (rank.get(edge.from) ?? 0)) return 'back'
  return null
}

type NodeSize = { width: number; height: number }

const FLOW_ROW_GAP = 36

/**
 * Places each node in its column from rankHandsetFlow, keeping source order down the column.
 * Columns are centred on the same horizontal line, and nodes are centred within their column.
 */
export function layoutHandsetFlow(
  flow: HandsetProcessFlow,
  sizeOf: (node: HandsetProcessFlow['nodes'][number]) => NodeSize = () => ({
    width: 200,
    height: FLOW_ROW_HEIGHT - FLOW_ROW_GAP,
  })
): Record<string, { x: number; y: number }> {
  const rank = rankHandsetFlow(flow)
  const columns = new Map<number, HandsetProcessFlow['nodes']>()
  for (const node of flow.nodes) {
    const column = rank.get(node.id) as number
    columns.set(column, [...(columns.get(column) || []), node])
  }

  const columnWidth = Math.max(0, ...flow.nodes.map(node => sizeOf(node).width))
  const positions: Record<string, { x: number; y: number }> = {}
  for (const [column, members] of columns) {
    const sizes = members.map(sizeOf)
    const total = sizes.reduce((sum, size) => sum + size.height, 0) + FLOW_ROW_GAP * (members.length - 1)
    let y = -total / 2
    members.forEach((node, index) => {
      positions[node.id] = { x: column * FLOW_COLUMN_WIDTH + (columnWidth - sizes[index].width) / 2, y }
      y += sizes[index].height + FLOW_ROW_GAP
    })
  }
  return positions
}
