import type { SceneCell, SceneStairPoint, SceneStairRoute } from '../types/playback'

export interface AgentMotion {
  agentId?: number
  from: number | null
  to: number | null
  kind: 'hold' | 'move' | 'buffer' | 'stair-step' | 'stair' | 'appear' | 'disappear'
  routeId?: string
  reverse?: boolean
}

function distanceSquared(a: SceneCell, b: SceneCell): number {
  const dx = a.x - b.x
  const dy = a.y - b.y
  const dz = a.displayZ - b.displayZ
  return dx * dx + dy * dy + dz * dz
}

function distanceToPointSquared(cell: SceneCell, point: SceneStairPoint): number {
  const dx = cell.x - point.x
  const dy = cell.y - point.y
  const dz = cell.displayZ - point.z
  return dx * dx + dy * dy + dz * dz
}

function routeAnchorDistanceSquared(cell: SceneCell, route: SceneStairRoute): number {
  let minimumZDelta = Number.POSITIVE_INFINITY
  for (const point of route.points) {
    minimumZDelta = Math.min(minimumZDelta, Math.abs(cell.displayZ - point.z))
  }
  let best = Number.POSITIVE_INFINITY
  for (const point of route.points) {
    if (Math.abs(Math.abs(cell.displayZ - point.z) - minimumZDelta) > 1e-5) continue
    best = Math.min(best, distanceToPointSquared(cell, point))
  }
  return best
}

function bestStairRoute(
  source: SceneCell,
  target: SceneCell,
  stairRoutes: readonly SceneStairRoute[],
  maximumDistanceSquared: number,
): SceneStairRoute | null {
  let best: SceneStairRoute | null = null
  let bestScore = Number.POSITIVE_INFINITY
  for (const route of stairRoutes) {
    if (route.points.length < 2) continue
    const sourceDistance = routeAnchorDistanceSquared(source, route)
    const targetDistance = routeAnchorDistanceSquared(target, route)
    if (
      sourceDistance > maximumDistanceSquared
      || targetDistance > maximumDistanceSquared
    ) continue
    const score = sourceDistance + targetDistance
    if (score < bestScore) {
      best = route
      bestScore = score
    }
  }
  return best
}

export function matchTrackedAgentFrames(
  previous: readonly [number, number | null, number][],
  next: readonly [number, number | null, number][],
  cells: readonly SceneCell[],
  stairRoutes: readonly SceneStairRoute[] = [],
  maxStairEndpointDistance = 6.4,
  maxDirectStairDistance = 1.6,
): AgentMotion[] {
  const previousById = new Map(previous.map((record) => [record[0], record]))
  const nextById = new Map(next.map((record) => [record[0], record]))
  const agentIds = [...new Set([...previousById.keys(), ...nextById.keys()])]
    .sort((a, b) => a - b)
  const maximumStairSquared = maxStairEndpointDistance * maxStairEndpointDistance
  const maximumDirectStairSquared = maxDirectStairDistance * maxDirectStairDistance
  const motions: AgentMotion[] = []

  for (const agentId of agentIds) {
    const before = previousById.get(agentId)
    const after = nextById.get(agentId)
    const fromIndex = before ? before[1] ?? before[2] : null
    const toIndex = after ? after[1] ?? after[2] : null
    if (fromIndex === null) {
      if (toIndex !== null) motions.push({ agentId, from: null, to: toIndex, kind: 'appear' })
      continue
    }
    if (toIndex === null) {
      motions.push({ agentId, from: fromIndex, to: null, kind: 'disappear' })
      continue
    }
    if (fromIndex === toIndex) {
      motions.push({
        agentId,
        from: fromIndex,
        to: toIndex,
        kind: after?.[1] === null ? 'buffer' : 'hold',
      })
      continue
    }
    const source = cells[fromIndex]
    const target = cells[toIndex]
    if (!source || !target) continue
    if (source.floorId === target.floorId) {
      motions.push({
        agentId,
        from: fromIndex,
        to: toIndex,
        kind: source.isStair || target.isStair ? 'stair-step' : 'move',
      })
      continue
    }
    if (
      (source.isStair || target.isStair)
      && distanceSquared(source, target) <= maximumDirectStairSquared
    ) {
      motions.push({
        agentId,
        from: fromIndex,
        to: toIndex,
        kind: 'stair-step',
      })
      continue
    }
    const route = bestStairRoute(source, target, stairRoutes, maximumStairSquared)
    motions.push({
      agentId,
      from: fromIndex,
      to: toIndex,
      kind: route ? 'stair' : 'move',
      routeId: route?.id,
      reverse: source.displayZ > target.displayZ,
    })
  }
  return motions
}

export function matchOccupancyFrames(
  previous: readonly number[],
  next: readonly number[],
  cells: readonly SceneCell[],
  maxDistance = 1.6,
  stairRoutes: readonly SceneStairRoute[] = [],
  maxStairEndpointDistance = maxDistance * 4,
): AgentMotion[] {
  const nextSet = new Set(next)
  const usedPrevious = new Set<number>()
  const usedNext = new Set<number>()
  const motions: AgentMotion[] = []

  for (const index of previous) {
    if (!nextSet.has(index)) continue
    usedPrevious.add(index)
    usedNext.add(index)
    motions.push({ from: index, to: index, kind: 'hold' })
  }

  const remainingPrevious = previous.filter((index) => !usedPrevious.has(index))
  const remainingNext = next.filter((index) => !usedNext.has(index))
  const maximumSquared = maxDistance * maxDistance

  for (const targetIndex of remainingNext) {
    const target = cells[targetIndex]
    if (!target) continue
    let bestSource: number | null = null
    let bestDistance = Number.POSITIVE_INFINITY
    for (const sourceIndex of remainingPrevious) {
      if (usedPrevious.has(sourceIndex)) continue
      const source = cells[sourceIndex]
      if (!source || source.floorId !== target.floorId) continue
      const distance = distanceSquared(source, target)
      if (distance <= maximumSquared && distance < bestDistance) {
        bestDistance = distance
        bestSource = sourceIndex
      }
    }
    if (bestSource === null) continue
    usedPrevious.add(bestSource)
    usedNext.add(targetIndex)
    const source = cells[bestSource]
    motions.push({
      from: bestSource,
      to: targetIndex,
      kind: source.isStair || target.isStair ? 'stair-step' : 'move',
    })
  }

  const maximumStairSquared = maxStairEndpointDistance * maxStairEndpointDistance
  while (true) {
    let best: {
      sourceIndex: number
      targetIndex: number
      route: SceneStairRoute
      score: number
    } | null = null
    for (const sourceIndex of remainingPrevious) {
      if (usedPrevious.has(sourceIndex)) continue
      const source = cells[sourceIndex]
      if (!source) continue
      for (const targetIndex of remainingNext) {
        if (usedNext.has(targetIndex)) continue
        const target = cells[targetIndex]
        if (!target || source.floorId === target.floorId) continue
        const route = bestStairRoute(
          source,
          target,
          stairRoutes,
          maximumStairSquared,
        )
        if (!route) continue
        const score = routeAnchorDistanceSquared(source, route)
          + routeAnchorDistanceSquared(target, route)
        if (!best || score < best.score) {
          best = { sourceIndex, targetIndex, route, score }
        }
      }
    }
    if (!best) break
    usedPrevious.add(best.sourceIndex)
    usedNext.add(best.targetIndex)
    const source = cells[best.sourceIndex]
    const target = cells[best.targetIndex]
    motions.push({
      from: best.sourceIndex,
      to: best.targetIndex,
      kind: 'stair',
      routeId: best.route.id,
      reverse: source.displayZ > target.displayZ,
    })
  }

  for (const targetIndex of remainingNext) {
    if (!usedNext.has(targetIndex)) {
      motions.push({ from: null, to: targetIndex, kind: 'appear' })
    }
  }

  for (const sourceIndex of remainingPrevious) {
    if (!usedPrevious.has(sourceIndex)) {
      motions.push({ from: sourceIndex, to: null, kind: 'disappear' })
    }
  }
  return motions
}
