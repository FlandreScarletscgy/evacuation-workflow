import { describe, expect, it } from 'vitest'
import { matchOccupancyFrames, matchTrackedAgentFrames } from './frameMatcher'
import type { SceneCell } from '../types/playback'

const cells = [
  { index: 0, x: 0, y: 0, z: 0, displayZ: 0, floorId: 'f1', isStair: false },
  { index: 1, x: 0.5, y: 0, z: 0, displayZ: 0, floorId: 'f1', isStair: false },
  { index: 2, x: 8, y: 8, z: 3, displayZ: 3, floorId: 'f2', isStair: false },
] as SceneCell[]

describe('matchOccupancyFrames', () => {
  it('keeps occupied cells and matches adjacent movement', () => {
    expect(matchOccupancyFrames([0, 2], [1, 2], cells)).toEqual([
      { from: 2, to: 2, kind: 'hold' },
      { from: 0, to: 1, kind: 'move' },
    ])
  })

  it('fades rather than inventing a cross-floor trajectory', () => {
    expect(matchOccupancyFrames([0], [2], cells)).toEqual([
      { from: null, to: 2, kind: 'appear' },
      { from: 0, to: null, kind: 'disappear' },
    ])
  })

  it('matches a cross-floor transfer only when a stair route is available', () => {
    expect(matchOccupancyFrames([0], [2], cells, 1.6, [{
      id: 'stair-route-1',
      label: '楼梯路径 01',
      points: [
        { x: 0, y: 0, z: 0 },
        { x: 4, y: 4, z: 1.5 },
        { x: 8, y: 8, z: 3 },
      ],
      cellIndices: [],
    }])).toEqual([{
      from: 0,
      to: 2,
      kind: 'stair',
      routeId: 'stair-route-1',
      reverse: false,
    }])
  })

  it('marks movement inside a stair block as a physical stair step', () => {
    const stairCells = [
      { ...cells[0], isStair: true, displayZ: 0.1667 },
      { ...cells[1], isStair: true, displayZ: 0.3333 },
    ]
    expect(matchOccupancyFrames([0], [1], stairCells)).toEqual([{
      from: 0,
      to: 1,
      kind: 'stair-step',
    }])
  })

  it('keeps a stable agent visible on its last physical cell while buffered', () => {
    expect(matchTrackedAgentFrames(
      [[7, 0, 0]],
      [[7, null, 0]],
      cells,
    )).toEqual([{
      agentId: 7,
      from: 0,
      to: 0,
      kind: 'buffer',
    }])
  })

  it('dispatches the same buffered agent into its downstream cell', () => {
    expect(matchTrackedAgentFrames(
      [[7, null, 0]],
      [[7, 1, 1]],
      cells,
    )).toEqual([{
      agentId: 7,
      from: 0,
      to: 1,
      kind: 'move',
    }])
  })

  it('moves directly between adjacent physical stair cells across the floor band', () => {
    const stairCells = [
      {
        ...cells[0],
        isStair: true,
        x: 53.75,
        y: 97.25,
        displayZ: 1.8333,
        floorId: 'f2',
      },
      {
        ...cells[1],
        isStair: true,
        x: 53.75,
        y: 96.25,
        displayZ: 1.5,
        floorId: 'f1',
      },
    ]

    expect(matchTrackedAgentFrames(
      [[7, 0, 0]],
      [[7, 1, 1]],
      stairCells,
      [{
        id: 'stair-route-1',
        label: '楼梯路径 01',
        points: [
          { x: 54.61, y: 96.72, z: 1.5 },
          { x: 54.61, y: 97.46, z: 1.8333 },
        ],
        cellIndices: [0, 1],
      }],
    )).toEqual([{
      agentId: 7,
      from: 0,
      to: 1,
      kind: 'stair-step',
    }])
  })
})
