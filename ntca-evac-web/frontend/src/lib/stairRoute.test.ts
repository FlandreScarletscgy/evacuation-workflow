import { describe, expect, it } from 'vitest'
import type { SceneCell, SceneStairRoute } from '../types/playback'
import { stairRouteSegmentPoints } from './stairRoute'

const route: SceneStairRoute = {
  id: 'stair-route-platform',
  label: '平台折返楼梯',
  cellIndices: [],
  points: [
    { x: 0, y: 0, z: 1.5 },
    { x: 0, y: 1, z: 1.5 },
    { x: 2, y: 1, z: 1.5 },
    { x: 2, y: 2, z: 1.67 },
    { x: 2, y: 3, z: 1.83 },
  ],
}

function cell(index: number, x: number, y: number, displayZ: number): SceneCell {
  return {
    index,
    key: `${index}`,
    regionId: 'room:stair',
    regionIndex: 0,
    floorId: displayZ > 1.5 ? 'f2' : 'f1',
    c: index,
    r: 0,
    x,
    y,
    z: displayZ,
    displayZ,
    isStair: true,
  }
}

describe('stairRouteSegmentPoints', () => {
  it('does not traverse the opposite end of a same-height landing while descending', () => {
    const points = stairRouteSegmentPoints(
      route,
      cell(1, 2, 3, 1.83),
      cell(2, 2, 1.1, 1.5),
    )

    expect(points).toEqual([
      { x: 2, y: 3, z: 1.83 },
      { x: 2, y: 2, z: 1.67 },
      { x: 2, y: 1, z: 1.5 },
    ])
    expect(points).not.toContainEqual({ x: 0, y: 1, z: 1.5 })
  })

  it('keeps the complete ordered route when cells are at opposite ends', () => {
    expect(stairRouteSegmentPoints(
      route,
      cell(1, 0, 0, 1.5),
      cell(2, 2, 3, 1.83),
    )).toEqual(route.points)
  })

  it('uses the adjacent physical cells directly when both map to one route anchor', () => {
    expect(stairRouteSegmentPoints(
      route,
      cell(1, 3, 1.2, 1.67),
      cell(2, 3, 0.8, 1.5),
    )).toEqual([])
  })
})
