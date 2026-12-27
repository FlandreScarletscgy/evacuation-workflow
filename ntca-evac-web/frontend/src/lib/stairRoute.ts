import type { SceneCell, SceneStairPoint, SceneStairRoute } from '../types/playback'

function anchorDistanceSquared(cell: SceneCell, point: SceneStairPoint): number {
  const dx = cell.x - point.x
  const dy = cell.y - point.y
  const dz = cell.displayZ - point.z
  return dx * dx + dy * dy + dz * dz
}

/**
 * Return only the ordered part of a full stair route that lies between two
 * physical cells.  Height-only clipping is ambiguous on a half-floor landing,
 * because both ends of the landing have the same z value.
 */
export function stairRouteSegmentPoints(
  route: SceneStairRoute,
  from: SceneCell,
  to: SceneCell,
): SceneStairPoint[] {
  if (!route.points.length) return []

  let bestStart = 0
  let bestEnd = 0
  let bestScore = Number.POSITIVE_INFINITY
  let bestSpan = Number.POSITIVE_INFINITY

  for (let start = 0; start < route.points.length; start += 1) {
    const sourceDistance = anchorDistanceSquared(from, route.points[start])
    for (let end = 0; end < route.points.length; end += 1) {
      const score = sourceDistance + anchorDistanceSquared(to, route.points[end])
      const span = Math.abs(end - start)
      if (
        score < bestScore - 1e-9
        || (Math.abs(score - bestScore) <= 1e-9 && span < bestSpan)
      ) {
        bestStart = start
        bestEnd = end
        bestScore = score
        bestSpan = span
      }
    }
  }

  if (bestStart === bestEnd) return []
  if (bestStart <= bestEnd) {
    return route.points.slice(bestStart, bestEnd + 1)
  }
  return route.points.slice(bestEnd, bestStart + 1).reverse()
}
