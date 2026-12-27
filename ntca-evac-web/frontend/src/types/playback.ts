export interface SceneFloor {
  id: string
  name: string
  z: number
}

export interface SceneRegion {
  id: string
  label: string
  roomId: number | null
  cellCount: number
}

export interface SceneCell {
  index: number
  key: string
  regionId: string
  regionIndex: number
  floorId: string
  c: number
  r: number
  x: number
  y: number
  z: number
  displayZ: number
  isStair: boolean
}

export interface SceneObstacle {
  key: string
  regionId: string
  floorId: string
  c: number
  r: number
  x: number
  y: number
  z: number
}

export interface SceneNode {
  id: string
  label: string
  type: 'exit' | 'shared' | 'other' | string
  x: number
  y: number
  z: number
  floorId: string
  cellIndex: number | null
}

export interface SceneDoor {
  id: number
  nodeId: number
  width: number
  fromRoom: number
  toRoom: number | null
  isExit: boolean
  floorId: string
  center: SceneStairPoint
  endpoints: [SceneStairPoint, SceneStairPoint]
}

export interface SceneVerticalEndpoint {
  nodeId: string
  floorId: string
  x: number
  y: number
  z: number
}

export interface SceneVerticalConnector {
  id: string
  label: string
  type: 'stair'
  distance: number
  from: SceneVerticalEndpoint
  to: SceneVerticalEndpoint
}

export interface SceneStairPoint {
  x: number
  y: number
  z: number
}

export interface SceneStairRoute {
  id: string
  label: string
  points: SceneStairPoint[]
  cellIndices: number[]
  flightIds?: string[]
  landingId?: string | null
}

export interface SceneStairFlight {
  id: string
  label: string
  nodeId: number
  zMin: number
  zMax: number
  lowEdge: [SceneStairPoint, SceneStairPoint]
  highEdge: [SceneStairPoint, SceneStairPoint]
  stepCount: number
  nominalRiser: number | null
  nominalTread: number | null
  resolvedRiser: number
  resolvedTread: number
}

export interface SceneStairLanding {
  id: string
  label: string
  nodeIds: number[]
  z: number
  triangles: [SceneStairPoint, SceneStairPoint, SceneStairPoint][]
}

export interface ScenePayload {
  schema: 'ntca.web-scene'
  version: string
  name: string
  gridSize: number
  floors: SceneFloor[]
  regions: SceneRegion[]
  cells: SceneCell[]
  obstacles: SceneObstacle[]
  nodes: SceneNode[]
  doors: SceneDoor[]
  verticalConnectors: SceneVerticalConnector[]
  stairRoutes: SceneStairRoute[]
  stairFlights: SceneStairFlight[]
  stairLandings: SceneStairLanding[]
  stairGeometry: 'pathfinder-source' | 'source-grid' | 'synthetic'
  bounds: {
    minX: number
    maxX: number
    minY: number
    maxY: number
    minZ: number
    maxZ: number
  }
  stats: {
    floors: number
    regions: number
    cells: number
    obstacles: number
    nodes: number
    doors: number
    edges: number
    verticalConnectors: number
    stairs: number
    stairSegments: number
    stairRoutes: number
    stairFlights: number
    stairLandings: number
    disabledElevators: number
  }
  evacuationPolicy: {
    elevators: 'disabled'
    disabledEdgeCount: number
  }
}

export interface PlaybackFrame {
  step: number
  occupied: number[]
  active: number
  evacuated: number
  buffered: number
  transfers: number
  exits: number
  regionOccupancy: [number, number][]
  agentCells: [number, number | null, number][]
}

export interface PlaybackEvent {
  type: 'first-exit' | 'peak-buffer' | 'complete' | string
  step: number
  label: string
}

export interface PlaybackPayload {
  schema: 'ntca.playback'
  version: string
  sceneVersion: string
  engine: string
  trackingMode: 'occupancy-derived' | 'engine-native' | string
  seed: number
  secondsPerStep: number
  initialCount: number
  steps: number
  evacTimeSteps: number
  evacTimeSeconds: number | null
  complete: boolean
  frames: PlaybackFrame[]
  events: PlaybackEvent[]
  summary: Record<string, number>
}

export interface RunStatus {
  id: string
  status: 'queued' | 'running' | 'completed' | 'failed'
  created_at: string
  started_at: string | null
  completed_at: string | null
  error: string | null
  result_url: string | null
}
