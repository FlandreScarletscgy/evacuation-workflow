import * as THREE from 'three'
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js'
import { mergeGeometries } from 'three/examples/jsm/utils/BufferGeometryUtils.js'
import {
  matchOccupancyFrames,
  matchTrackedAgentFrames,
  type AgentMotion,
} from './frameMatcher'
import { stairRouteSegmentPoints } from './stairRoute'
import type {
  PlaybackFrame,
  SceneCell,
  SceneDoor,
  SceneFloor,
  ScenePayload,
  SceneStairFlight,
  SceneStairLanding,
  SceneStairPoint,
  SceneStairRoute,
  SceneVerticalConnector,
  SceneVerticalEndpoint,
} from '../types/playback'

interface FloorVisual {
  floor: SceneFloor
  group: THREE.Group
}

const BLOCK_COLORS = ['#405965', '#4b6570', '#455f6b', '#526b73', '#3e5662', '#4d6068']
const AGENT_MOVING = new THREE.Color('#ff641c')
const AGENT_EXITING = new THREE.Color('#54e6a5')

function smoothstep(value: number): number {
  const clamped = THREE.MathUtils.clamp(value, 0, 1)
  return clamped * clamped * (3 - 2 * clamped)
}

export class TwinScene {
  private readonly renderer: THREE.WebGLRenderer
  private readonly scene = new THREE.Scene()
  private readonly camera = new THREE.PerspectiveCamera(35, 1, 0.05, 2000)
  private readonly controls: OrbitControls
  private readonly buildingRoot = new THREE.Group()
  private readonly doorRoot = new THREE.Group()
  private readonly verticalRoot = new THREE.Group()
  private readonly dynamicRoot = new THREE.Group()
  private readonly resizeObserver: ResizeObserver
  private readonly tempObject = new THREE.Object3D()
  private readonly floorVisuals = new Map<string, FloorVisual>()

  private scenePayload: ScenePayload | null = null
  private agentMesh: THREE.InstancedMesh | null = null
  private exitingAgentMesh: THREE.InstancedMesh | null = null
  private cells: SceneCell[] = []
  private motions: AgentMotion[] = []
  private motionKey = ''
  private currentFrom: PlaybackFrame | null = null
  private currentTo: PlaybackFrame | null = null
  private currentAlpha = 0
  private selectedFloor = 'all'
  private exploded = true
  private animationId = 0

  constructor(private readonly canvas: HTMLCanvasElement) {
    this.renderer = new THREE.WebGLRenderer({
      canvas,
      antialias: true,
      alpha: false,
      powerPreference: 'high-performance',
    })
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio, 1.8))
    this.renderer.outputColorSpace = THREE.SRGBColorSpace
    this.renderer.toneMapping = THREE.ACESFilmicToneMapping
    this.renderer.toneMappingExposure = 1.16
    this.renderer.setClearColor('#08131b', 1)

    this.scene.fog = new THREE.FogExp2('#08131b', 0.0028)
    this.scene.add(this.buildingRoot, this.doorRoot, this.verticalRoot, this.dynamicRoot)
    this.scene.add(new THREE.HemisphereLight('#d9edf2', '#1c3039', 2.7))
    const keyLight = new THREE.DirectionalLight('#e7f1f3', 3.4)
    keyLight.position.set(24, 38, 20)
    this.scene.add(keyLight)
    const rimLight = new THREE.DirectionalLight('#5faad0', 0.9)
    rimLight.position.set(-26, 16, -22)
    this.scene.add(rimLight)

    this.camera.position.set(22, 24, 30)
    this.controls = new OrbitControls(this.camera, this.canvas)
    this.controls.enableDamping = true
    this.controls.dampingFactor = 0.075
    this.controls.screenSpacePanning = true
    this.controls.minDistance = 4
    this.controls.maxDistance = 180
    this.controls.maxPolarAngle = Math.PI * 0.49

    this.resizeObserver = new ResizeObserver(() => this.resize())
    this.resizeObserver.observe(this.canvas)
    this.resize()
    this.renderLoop()
  }

  load(payload: ScenePayload): void {
    this.clearBuilding()
    this.scenePayload = payload
    this.cells = payload.cells
    this.createFloors(payload)
    this.createAgents()
    this.applyFloorState()
    this.resetCamera()
  }

  setPlayback(from: PlaybackFrame, to: PlaybackFrame, alpha: number): void {
    this.currentFrom = from
    this.currentTo = to
    this.currentAlpha = THREE.MathUtils.clamp(alpha, 0, 1)
    const key = `${from.step}:${to.step}`
    if (key !== this.motionKey) {
      const maxDistance = (this.scenePayload?.gridSize ?? 0.5) * 3.2
      this.motions = from.agentCells && to.agentCells
        ? matchTrackedAgentFrames(
            from.agentCells,
            to.agentCells,
            this.cells,
            this.scenePayload?.stairRoutes ?? [],
            maxDistance * 4,
            maxDistance,
          )
        : matchOccupancyFrames(
            from.occupied,
            to.occupied,
            this.cells,
            maxDistance,
            this.scenePayload?.stairRoutes ?? [],
          )
      this.motionKey = key
    }
    this.updateAgentInstances()
  }

  setFloor(floorId: string): void {
    this.selectedFloor = floorId || 'all'
    this.applyFloorState()
    this.updateAgentInstances()
  }

  setExploded(enabled: boolean): void {
    this.exploded = enabled
    this.applyFloorState()
    this.updateAgentInstances()
  }

  resetCamera(): void {
    const payload = this.scenePayload
    if (!payload) return
    const bounds = new THREE.Box3()
    for (const root of [this.buildingRoot, this.doorRoot, this.verticalRoot]) {
      root.updateWorldMatrix(true, true)
      bounds.expandByObject(root)
    }
    if (bounds.isEmpty()) return

    const center = bounds.getCenter(new THREE.Vector3())
    const direction = new THREE.Vector3(0.7, 0.56, 0.78).normalize()
    const right = new THREE.Vector3().crossVectors(this.camera.up, direction).normalize()
    const viewUp = new THREE.Vector3().crossVectors(direction, right).normalize()
    const verticalTan = Math.tan(THREE.MathUtils.degToRad(this.camera.fov) / 2)
    const horizontalTan = verticalTan * Math.max(0.2, this.camera.aspect)
    let distance = 1
    for (const x of [bounds.min.x, bounds.max.x]) {
      for (const y of [bounds.min.y, bounds.max.y]) {
        for (const z of [bounds.min.z, bounds.max.z]) {
          const relative = new THREE.Vector3(x, y, z).sub(center)
          const depthOffset = relative.dot(direction)
          distance = Math.max(
            distance,
            depthOffset + Math.abs(relative.dot(right)) / horizontalTan,
            depthOffset + Math.abs(relative.dot(viewUp)) / verticalTan,
          )
        }
      }
    }
    distance *= 1.06
    const size = bounds.getSize(new THREE.Vector3())
    this.controls.target.copy(center)
    this.camera.position.copy(center).addScaledVector(direction, distance)
    this.camera.near = Math.max(0.05, distance / 1000)
    this.camera.far = distance + size.length() * 6
    this.controls.maxDistance = Math.max(180, distance * 3)
    this.camera.updateProjectionMatrix()
    this.controls.update()
  }

  dispose(): void {
    cancelAnimationFrame(this.animationId)
    this.resizeObserver.disconnect()
    this.controls.dispose()
    this.clearBuilding()
    this.renderer.dispose()
  }

  private createFloors(payload: ScenePayload): void {
    const gridSize = payload.gridSize
    const blockColors = this.createBlockColors(payload)
    for (const floor of payload.floors) {
      const group = new THREE.Group()
      group.name = `floor:${floor.id}`
      const cells = payload.cells.filter(
        (cell) => cell.floorId === floor.id
          && !(
            (payload.stairGeometry === 'source-grid'
              || payload.stairGeometry === 'pathfinder-source')
            && cell.isStair
          ),
      )
      const geometry = new THREE.BoxGeometry(gridSize, 0.1, gridSize)
      const material = new THREE.MeshStandardMaterial({
        color: '#ffffff',
        roughness: 0.88,
        metalness: 0.04,
        emissive: '#10242d',
        emissiveIntensity: 0.18,
      })
      const cellMesh = new THREE.InstancedMesh(geometry, material, cells.length)
      cellMesh.instanceMatrix.setUsage(THREE.StaticDrawUsage)
      for (let index = 0; index < cells.length; index += 1) {
        const cell = cells[index]
        this.tempObject.position.set(cell.x, cell.z, -cell.y)
        this.tempObject.scale.set(1, 1, 1)
        this.tempObject.rotation.set(0, 0, 0)
        this.tempObject.updateMatrix()
        cellMesh.setMatrixAt(index, this.tempObject.matrix)
        cellMesh.setColorAt(
          index,
          blockColors.get(cell.regionIndex) ?? new THREE.Color(BLOCK_COLORS[0]),
        )
      }
      if (cellMesh.instanceColor) cellMesh.instanceColor.needsUpdate = true
      group.add(cellMesh)
      group.add(this.createBoundaryLines(cells, gridSize))
      this.createObstacles(group, payload, floor, gridSize)
      this.createExitBeacons(group, payload, floor)
      this.buildingRoot.add(group)
      this.floorVisuals.set(floor.id, { floor, group })
    }
  }

  private createBlockColors(payload: ScenePayload): Map<number, THREE.Color> {
    const adjacency = new Map<number, Set<number>>()
    for (let index = 0; index < payload.regions.length; index += 1) {
      adjacency.set(index, new Set())
    }
    const byPosition = new Map(
      payload.cells.map((cell) => [`${cell.floorId}:${cell.c},${cell.r}`, cell]),
    )
    for (const cell of payload.cells) {
      for (const [dc, dr] of [[1, 0], [0, 1]]) {
        const neighbor = byPosition.get(`${cell.floorId}:${cell.c + dc},${cell.r + dr}`)
        if (!neighbor || neighbor.regionIndex === cell.regionIndex) continue
        adjacency.get(cell.regionIndex)?.add(neighbor.regionIndex)
        adjacency.get(neighbor.regionIndex)?.add(cell.regionIndex)
      }
    }

    const assignments = new Map<number, number>()
    const order = [...adjacency.keys()].sort((first, second) => (
      (adjacency.get(second)?.size ?? 0) - (adjacency.get(first)?.size ?? 0)
      || first - second
    ))
    for (const regionIndex of order) {
      const used = new Set(
        [...(adjacency.get(regionIndex) ?? [])]
          .map((neighbor) => assignments.get(neighbor))
          .filter((value): value is number => value !== undefined),
      )
      const available = BLOCK_COLORS.findIndex((_, index) => !used.has(index))
      assignments.set(
        regionIndex,
        available >= 0 ? available : regionIndex % BLOCK_COLORS.length,
      )
    }
    return new Map(
      [...assignments].map(([regionIndex, colorIndex]) => [
        regionIndex,
        new THREE.Color(BLOCK_COLORS[colorIndex]),
      ]),
    )
  }

  private createBoundaryLines(cells: SceneCell[], gridSize: number): THREE.Group {
    const byPosition = new Map(cells.map((cell) => [`${cell.c},${cell.r}`, cell]))
    const edges = new Set<string>()
    const outerPositions: number[] = []
    const blockPositions: number[] = []
    const half = gridSize / 2
    const addEdge = (
      x1: number,
      z1: number,
      x2: number,
      z2: number,
      height: number,
      outer: boolean,
    ) => {
      const forward = `${x1.toFixed(3)},${z1.toFixed(3)}:${x2.toFixed(3)},${z2.toFixed(3)}`
      const reverse = `${x2.toFixed(3)},${z2.toFixed(3)}:${x1.toFixed(3)},${z1.toFixed(3)}`
      if (edges.has(forward) || edges.has(reverse)) return
      edges.add(forward)
      ;(outer ? outerPositions : blockPositions).push(x1, height, z1, x2, height, z2)
    }
    for (const cell of cells) {
      const height = cell.z + 0.065
      const west = byPosition.get(`${cell.c - 1},${cell.r}`)
      const east = byPosition.get(`${cell.c + 1},${cell.r}`)
      const south = byPosition.get(`${cell.c},${cell.r - 1}`)
      const north = byPosition.get(`${cell.c},${cell.r + 1}`)
      if (!west) {
        addEdge(cell.x - half, -cell.y - half, cell.x - half, -cell.y + half, height, true)
      } else if (west.regionId !== cell.regionId) {
        addEdge(cell.x - half, -cell.y - half, cell.x - half, -cell.y + half, height, false)
      }
      if (!east) {
        addEdge(cell.x + half, -cell.y - half, cell.x + half, -cell.y + half, height, true)
      } else if (east.regionId !== cell.regionId) {
        addEdge(cell.x + half, -cell.y - half, cell.x + half, -cell.y + half, height, false)
      }
      if (!south) {
        addEdge(cell.x - half, -cell.y + half, cell.x + half, -cell.y + half, height, true)
      } else if (south.regionId !== cell.regionId) {
        addEdge(cell.x - half, -cell.y + half, cell.x + half, -cell.y + half, height, false)
      }
      if (!north) {
        addEdge(cell.x - half, -cell.y - half, cell.x + half, -cell.y - half, height, true)
      } else if (north.regionId !== cell.regionId) {
        addEdge(cell.x - half, -cell.y - half, cell.x + half, -cell.y - half, height, false)
      }
    }
    const group = new THREE.Group()
    const addLines = (positions: number[], color: string, opacity: number, name: string) => {
      if (!positions.length) return
      const geometry = new THREE.BufferGeometry()
      geometry.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3))
      const lines = new THREE.LineSegments(
        geometry,
        new THREE.LineBasicMaterial({ color, transparent: true, opacity }),
      )
      lines.name = name
      group.add(lines)
    }
    addLines(blockPositions, '#9db8c0', 0.62, 'block-boundaries')
    addLines(outerPositions, '#d0e1e5', 0.78, 'floor-outline')
    return group
  }

  private createObstacles(
    group: THREE.Group,
    payload: ScenePayload,
    floor: SceneFloor,
    gridSize: number,
  ): void {
    const obstacles = payload.obstacles.filter((cell) => cell.floorId === floor.id)
    if (!obstacles.length) return
    const height = Math.min(0.34, gridSize * 0.68)
    const mesh = new THREE.InstancedMesh(
      new THREE.BoxGeometry(gridSize * 1.01, height, gridSize * 1.01),
      new THREE.MeshStandardMaterial({
        color: '#293f49',
        emissive: '#10232b',
        emissiveIntensity: 0.18,
        roughness: 0.86,
        metalness: 0.04,
      }),
      obstacles.length,
    )
    for (let index = 0; index < obstacles.length; index += 1) {
      const obstacle = obstacles[index]
      this.tempObject.position.set(obstacle.x, obstacle.z + height / 2, -obstacle.y)
      this.tempObject.scale.set(1, 1, 1)
      this.tempObject.rotation.set(0, 0, 0)
      this.tempObject.updateMatrix()
      mesh.setMatrixAt(index, this.tempObject.matrix)
    }
    group.add(mesh)
  }

  private createExitBeacons(
    group: THREE.Group,
    payload: ScenePayload,
    floor: SceneFloor,
  ): void {
    const exits = payload.nodes.filter(
      (node) => node.type === 'exit' && node.floorId === floor.id,
    )
    for (const exit of exits) {
      const beacon = new THREE.Group()
      const ringMaterial = new THREE.MeshBasicMaterial({ color: '#47e9a3' })
      ringMaterial.fog = false
      const ring = new THREE.Mesh(
        new THREE.TorusGeometry(0.25, 0.035, 8, 28),
        ringMaterial,
      )
      ring.rotation.x = Math.PI / 2
      const beamMaterial = new THREE.MeshBasicMaterial({
        color: '#47e9a3',
        transparent: true,
        opacity: 0.38,
        blending: THREE.AdditiveBlending,
        depthWrite: false,
      })
      beamMaterial.fog = false
      const beam = new THREE.Mesh(
        new THREE.CylinderGeometry(0.035, 0.08, 1.45, 10, 1, true),
        beamMaterial,
      )
      ring.position.y = 0.08
      beam.position.y = 0.75
      beacon.position.set(exit.x, exit.z, -exit.y)
      beacon.add(ring, beam)
      group.add(beacon)
    }
  }

  private rebuildDoors(): void {
    for (const child of [...this.doorRoot.children]) {
      this.disposeObject(child)
      this.doorRoot.remove(child)
    }
    const payload = this.scenePayload
    if (!payload) return
    const visibleDoors = (payload.doors ?? []).filter(
      (door) => this.isDoorVisible(door, payload),
    )
    const interior = visibleDoors.filter((door) => !door.isExit)
    if (interior.length) {
      this.doorRoot.add(this.createDoorMarkers(interior, '#86b3bc'))
    }
  }

  private isDoorVisible(door: SceneDoor, payload: ScenePayload): boolean {
    if (this.selectedFloor === 'all') return true
    const selected = payload.floors.find((floor) => floor.id === this.selectedFloor)
    if (!selected) return false
    if (door.floorId === selected.id) return true
    const nearestOtherDistance = Math.min(
      ...payload.floors
        .filter((floor) => floor.id !== selected.id)
        .map((floor) => Math.abs(floor.z - selected.z)),
      Number.POSITIVE_INFINITY,
    )
    return Math.abs(door.center.z - selected.z) <= nearestOtherDistance / 2 + 1e-5
  }

  private createDoorMarkers(
    doors: SceneDoor[],
    color: string,
  ): THREE.Group {
    const group = new THREE.Group()
    group.name = 'interior-door-markers'
    const markers: [THREE.Vector3, THREE.Vector3][] = []
    for (const door of doors) {
      const first = this.stairPointPosition(door.endpoints[0], 0.071)
      const second = this.stairPointPosition(door.endpoints[1], 0.071)
      const direction = second.clone().sub(first)
      direction.y = 0
      if (direction.lengthSq() <= 1e-8) continue
      direction.normalize()
      const perpendicular = new THREE.Vector3(-direction.z, 0, direction.x)

      const markerLift = new THREE.Vector3(0, 0.018, 0)
      const markerFirst = first.clone().add(markerLift)
      const markerSecond = second.clone().add(markerLift)
      const tick = perpendicular.multiplyScalar(0.11)
      markers.push(
        [markerFirst, markerSecond],
        [markerFirst.clone().sub(tick), markerFirst.clone().add(tick)],
        [markerSecond.clone().sub(tick), markerSecond.clone().add(tick)],
      )
    }

    if (markers.length) {
      group.add(this.createDoorSegmentMesh(
        markers,
        color,
        0.012,
        0.035,
        0.9,
        'interior-door-thresholds',
      ))
    }
    return group
  }

  private createDoorSegmentMesh(
    segments: [THREE.Vector3, THREE.Vector3][],
    color: string,
    height: number,
    depth: number,
    opacity: number,
    name: string,
  ): THREE.InstancedMesh {
    const mesh = new THREE.InstancedMesh(
      new THREE.BoxGeometry(1, 1, 1),
      new THREE.MeshBasicMaterial({
        color,
        transparent: opacity < 1,
        opacity,
      }),
      segments.length,
    )
    const xAxis = new THREE.Vector3(1, 0, 0)
    for (let index = 0; index < segments.length; index += 1) {
      const [start, end] = segments[index]
      const direction = end.clone().sub(start)
      const length = Math.max(1e-5, direction.length())
      this.tempObject.position.copy(start).add(end).multiplyScalar(0.5)
      this.tempObject.quaternion.setFromUnitVectors(xAxis, direction.normalize())
      this.tempObject.scale.set(length, height, depth)
      this.tempObject.updateMatrix()
      mesh.setMatrixAt(index, this.tempObject.matrix)
    }
    mesh.instanceMatrix.needsUpdate = true
    mesh.name = name
    return mesh
  }

  private rebuildVerticalConnectors(): void {
    for (const child of [...this.verticalRoot.children]) {
      this.disposeObject(child)
      this.verticalRoot.remove(child)
    }
    const payload = this.scenePayload
    if (!payload) return
    if (payload.stairGeometry === 'pathfinder-source') {
      this.verticalRoot.visible = true
      this.verticalRoot.add(this.createPathfinderStairs(payload))
      return
    }
    if (payload.stairGeometry === 'source-grid') {
      this.verticalRoot.visible = true
      this.verticalRoot.add(this.createSourceGridStairs(payload))
      return
    }
    this.verticalRoot.visible = this.selectedFloor === 'all'
    if (this.selectedFloor !== 'all') return
    for (const connector of payload.verticalConnectors) {
      this.verticalRoot.add(this.createStaircase(connector))
    }
  }

  private createPathfinderStairs(payload: ScenePayload): THREE.Group {
    const group = new THREE.Group()
    group.name = 'pathfinder-source-stairs'
    for (const flight of payload.stairFlights) {
      if (!this.isFlightVisible(flight, payload)) continue
      group.add(this.createPathfinderFlight(flight))
    }
    for (const landing of payload.stairLandings) {
      if (!this.isLandingVisible(landing, payload)) continue
      group.add(this.createPathfinderLanding(landing))
    }
    return group
  }

  private isFlightVisible(flight: SceneStairFlight, payload: ScenePayload): boolean {
    if (this.selectedFloor === 'all') return true
    const middle = (flight.zMin + flight.zMax) / 2
    const nearest = payload.floors.reduce((best, floor) => (
      Math.abs(floor.z - middle) < Math.abs(best.z - middle) ? floor : best
    ))
    return nearest.id === this.selectedFloor
  }

  private isLandingVisible(landing: SceneStairLanding, payload: ScenePayload): boolean {
    if (this.selectedFloor === 'all') return true
    const selected = payload.floors.find((floor) => floor.id === this.selectedFloor)
    if (!selected) return false
    const otherDistances = payload.floors
      .filter((floor) => floor.id !== selected.id)
      .map((floor) => Math.abs(floor.z - selected.z))
    const halfSpan = Math.min(...otherDistances, Number.POSITIVE_INFINITY) / 2
    return Math.abs(landing.z - selected.z) <= halfSpan + 1e-5
  }

  private createPathfinderFlight(flight: SceneStairFlight): THREE.Group {
    const group = new THREE.Group()
    group.name = flight.label
    const lowCenter = this.midpoint(flight.lowEdge[0], flight.lowEdge[1])
    const highCenter = this.midpoint(flight.highEdge[0], flight.highEdge[1])
    const lowPosition = this.stairPointPosition(lowCenter, 0)
    const highPosition = this.stairPointPosition(highCenter, 0)
    const horizontal = new THREE.Vector3(
      highPosition.x - lowPosition.x,
      0,
      highPosition.z - lowPosition.z,
    )
    const run = Math.max(0.05, horizontal.length())
    const width = Math.max(0.4, (
      this.sourceDistance(flight.lowEdge[0], flight.lowEdge[1])
      + this.sourceDistance(flight.highEdge[0], flight.highEdge[1])
    ) / 2)
    const count = Math.max(1, flight.stepCount)
    const stepRise = Math.max(0.035, (flight.zMax - flight.zMin) / count)
    const stepDepth = Math.max(0.08, run / count)
    const angle = Math.atan2(horizontal.x, horizontal.z)
    const steps = new THREE.InstancedMesh(
      new THREE.BoxGeometry(width * 0.98, stepRise * 1.02, stepDepth * 1.025),
      new THREE.MeshStandardMaterial({
        color: '#73a7b1',
        emissive: '#16363f',
        emissiveIntensity: 0.22,
        roughness: 0.8,
        metalness: 0.04,
      }),
      count,
    )
    steps.instanceMatrix.setUsage(THREE.StaticDrawUsage)
    for (let index = 0; index < count; index += 1) {
      const progress = (index + 0.5) / count
      const topZ = THREE.MathUtils.lerp(
        flight.zMin,
        flight.zMax,
        (index + 1) / count,
      )
      this.tempObject.position.set(
        THREE.MathUtils.lerp(lowCenter.x, highCenter.x, progress),
        topZ - stepRise / 2 + this.displayOffsetAtZ(topZ),
        -THREE.MathUtils.lerp(lowCenter.y, highCenter.y, progress),
      )
      this.tempObject.rotation.set(0, angle, 0)
      this.tempObject.scale.set(1, 1, 1)
      this.tempObject.updateMatrix()
      steps.setMatrixAt(index, this.tempObject.matrix)
    }
    group.add(steps)
    this.addPathfinderRails(group, flight)
    return group
  }

  private createPathfinderLanding(landing: SceneStairLanding): THREE.Mesh {
    const positions: number[] = []
    for (const triangle of landing.triangles) {
      for (const point of triangle) {
        positions.push(
          point.x,
          point.z + 0.035 + this.displayOffsetAtZ(point.z),
          -point.y,
        )
      }
    }
    const geometry = new THREE.BufferGeometry()
    geometry.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3))
    geometry.computeVertexNormals()
    const mesh = new THREE.Mesh(
      geometry,
      new THREE.MeshStandardMaterial({
        color: '#5e8a94',
        emissive: '#15343d',
        emissiveIntensity: 0.2,
        roughness: 0.82,
        metalness: 0.04,
        side: THREE.DoubleSide,
      }),
    )
    mesh.name = landing.label
    return mesh
  }

  private addPathfinderRails(group: THREE.Group, flight: SceneStairFlight): void {
    const count = Math.max(1, flight.stepCount)
    const railMaterial = new THREE.MeshStandardMaterial({
      color: '#79bbc5',
      emissive: '#1b4650',
      emissiveIntensity: 0.28,
      roughness: 0.66,
      metalness: 0.12,
    })
    for (const side of [0, 1] as const) {
      const points: THREE.Vector3[] = []
      for (let index = 0; index <= count; index += 1) {
        const progress = index / count
        const z = THREE.MathUtils.lerp(flight.zMin, flight.zMax, progress)
        points.push(new THREE.Vector3(
          THREE.MathUtils.lerp(flight.lowEdge[side].x, flight.highEdge[side].x, progress),
          z + 0.64 + this.displayOffsetAtZ(z),
          -THREE.MathUtils.lerp(flight.lowEdge[side].y, flight.highEdge[side].y, progress),
        ))
      }
      const curve = new THREE.CatmullRomCurve3(points)
      group.add(new THREE.Mesh(
        new THREE.TubeGeometry(curve, Math.max(8, count * 2), 0.022, 6, false),
        railMaterial,
      ))
      const postIndices = new Set([0, count, Math.round(count / 3), Math.round(count * 2 / 3)])
      for (const index of [...postIndices].sort((a, b) => a - b)) {
        const progress = index / count
        const z = THREE.MathUtils.lerp(flight.zMin, flight.zMax, progress)
        const base = new THREE.Vector3(
          THREE.MathUtils.lerp(flight.lowEdge[side].x, flight.highEdge[side].x, progress),
          z + 0.04 + this.displayOffsetAtZ(z),
          -THREE.MathUtils.lerp(flight.lowEdge[side].y, flight.highEdge[side].y, progress),
        )
        group.add(this.createRailPost(base, points[index], railMaterial))
      }
    }
  }

  private createRailPost(
    start: THREE.Vector3,
    end: THREE.Vector3,
    material: THREE.Material,
  ): THREE.Mesh {
    const direction = end.clone().sub(start)
    const length = Math.max(0.01, direction.length())
    const post = new THREE.Mesh(
      new THREE.CylinderGeometry(0.018, 0.018, length, 6),
      material,
    )
    post.position.copy(start).add(end).multiplyScalar(0.5)
    post.quaternion.setFromUnitVectors(
      new THREE.Vector3(0, 1, 0),
      direction.normalize(),
    )
    return post
  }

  private midpoint(first: SceneStairPoint, second: SceneStairPoint): SceneStairPoint {
    return {
      x: (first.x + second.x) / 2,
      y: (first.y + second.y) / 2,
      z: (first.z + second.z) / 2,
    }
  }

  private sourceDistance(first: SceneStairPoint, second: SceneStairPoint): number {
    return Math.hypot(first.x - second.x, first.y - second.y, first.z - second.z)
  }

  private createSourceGridStairs(payload: ScenePayload): THREE.Group {
    const group = new THREE.Group()
    group.name = 'pathfinder-stairs'
    const stairCells = payload.cells.filter(
      (cell) => cell.isStair
        && (this.selectedFloor === 'all' || cell.floorId === this.selectedFloor),
    )
    if (!stairCells.length) return group

    const middleZ = (
      Math.min(...payload.floors.map((floor) => floor.z))
      + Math.max(...payload.floors.map((floor) => floor.z))
    ) / 2
    const geometry = new THREE.BoxGeometry(
      payload.gridSize * 1.01,
      1,
      payload.gridSize * 1.01,
    )
    const material = new THREE.MeshStandardMaterial({
      color: '#ffffff',
      emissive: '#17363f',
      emissiveIntensity: 0.22,
      roughness: 0.78,
      metalness: 0.05,
      vertexColors: true,
    })
    const mesh = new THREE.InstancedMesh(geometry, material, stairCells.length)
    mesh.instanceMatrix.setUsage(THREE.StaticDrawUsage)
    const stepColor = new THREE.Color('#73a7b1')
    const landingColor = new THREE.Color('#5e8a94')
    for (let index = 0; index < stairCells.length; index += 1) {
      const cell = stairCells[index]
      const isLanding = Math.abs(cell.z - middleZ) <= 1e-4
      const height = isLanding ? 0.14 : Math.min(0.46, payload.gridSize * 0.9)
      const top = cell.z + 0.045 + this.displayOffsetAtZ(cell.z)
      this.tempObject.position.set(cell.x, top - height / 2, -cell.y)
      this.tempObject.scale.set(1, height, 1)
      this.tempObject.rotation.set(0, 0, 0)
      this.tempObject.updateMatrix()
      mesh.setMatrixAt(index, this.tempObject.matrix)
      mesh.setColorAt(index, isLanding ? landingColor : stepColor)
    }
    if (mesh.instanceColor) mesh.instanceColor.needsUpdate = true
    group.add(mesh)

    if (this.selectedFloor === 'all') {
      for (const route of payload.stairRoutes) {
        this.addStairRails(group, route, payload.gridSize * 0.72)
      }
    }
    return group
  }

  private addStairRails(
    group: THREE.Group,
    route: SceneStairRoute,
    halfWidth: number,
  ): void {
    if (route.points.length < 2) return
    for (const side of [-1, 1]) {
      const positions = route.points.map((point, index) => {
        const previous = route.points[Math.max(0, index - 1)]
        const next = route.points[Math.min(route.points.length - 1, index + 1)]
        const dx = next.x - previous.x
        const dy = next.y - previous.y
        const length = Math.max(1e-6, Math.hypot(dx, dy))
        return this.stairPointPosition({
          x: point.x + (-dy / length) * halfWidth * side,
          y: point.y + (dx / length) * halfWidth * side,
          z: point.z,
        }, 0.5)
      })
      group.add(new THREE.Line(
        new THREE.BufferGeometry().setFromPoints(positions),
        new THREE.LineBasicMaterial({
          color: '#79bbc5',
          transparent: true,
          opacity: 0.64,
        }),
      ))
    }
  }

  private createStaircase(connector: SceneVerticalConnector): THREE.Group {
    const group = new THREE.Group()
    group.name = connector.label
    const start = this.verticalEndpointPosition(connector.from)
    const end = this.verticalEndpointPosition(connector.to)
    const horizontal = new THREE.Vector3(end.x - start.x, 0, end.z - start.z)
    const horizontalDistance = Math.max(horizontal.length(), 0.4)
    const rise = end.y - start.y
    const stepCount = THREE.MathUtils.clamp(Math.round(Math.abs(rise) / 0.18), 12, 28)
    const stepDepth = Math.max(0.2, horizontalDistance / stepCount + 0.055)
    const stairWidth = 0.9
    const stepHeight = 0.105
    const angle = Math.atan2(horizontal.x, horizontal.z)
    const steps = new THREE.InstancedMesh(
      new THREE.BoxGeometry(stairWidth, stepHeight, stepDepth),
      new THREE.MeshStandardMaterial({
        color: '#73a7b1',
        emissive: '#16363f',
        emissiveIntensity: 0.22,
        roughness: 0.8,
        metalness: 0.04,
      }),
      stepCount,
    )
    for (let index = 0; index < stepCount; index += 1) {
      const progress = (index + 0.5) / stepCount
      this.tempObject.position.set(
        THREE.MathUtils.lerp(start.x, end.x, progress),
        start.y + rise * ((index + 1) / stepCount),
        THREE.MathUtils.lerp(start.z, end.z, progress),
      )
      this.tempObject.rotation.set(0, angle, 0)
      this.tempObject.scale.set(1, 1, 1)
      this.tempObject.updateMatrix()
      steps.setMatrixAt(index, this.tempObject.matrix)
    }
    group.add(steps)

    const direction = horizontal.normalize()
    const perpendicular = new THREE.Vector3(-direction.z, 0, direction.x)
      .multiplyScalar(stairWidth * 0.54)
    for (const side of [-1, 1]) {
      const offset = perpendicular.clone().multiplyScalar(side)
      const railStart = start.clone().add(offset).add(new THREE.Vector3(0, 0.38, 0))
      const railEnd = end.clone().add(offset).add(new THREE.Vector3(0, 0.38, 0))
      const geometry = new THREE.BufferGeometry().setFromPoints([railStart, railEnd])
      group.add(new THREE.Line(
        geometry,
        new THREE.LineBasicMaterial({
          color: '#79bbc5',
          transparent: true,
          opacity: 0.66,
        }),
      ))
    }
    group.add(this.createConnectorLanding(start, '#73a7b1'))
    group.add(this.createConnectorLanding(end, '#73a7b1'))
    return group
  }

  private createConnectorLanding(position: THREE.Vector3, color: string): THREE.Mesh {
    const landing = new THREE.Mesh(
      new THREE.TorusGeometry(0.34, 0.035, 8, 32),
      new THREE.MeshBasicMaterial({
        color,
        transparent: true,
        opacity: 0.88,
      }),
    )
    landing.position.copy(position)
    landing.rotation.x = Math.PI / 2
    return landing
  }

  private verticalEndpointPosition(endpoint: SceneVerticalEndpoint): THREE.Vector3 {
    return new THREE.Vector3(
      endpoint.x,
      endpoint.z + 0.12 + this.displayOffsetAtZ(endpoint.z),
      -endpoint.y,
    )
  }

  private createAgents(): void {
    this.disposeAgents()
    const torso = new THREE.CylinderGeometry(0.22, 0.14, 1.16, 8, 1, false)
    torso.translate(0, 0.29, 0)
    const head = new THREE.SphereGeometry(0.17, 10, 7)
    head.translate(0, 1.04, 0)
    const geometry = mergeGeometries([torso, head])
    torso.dispose()
    head.dispose()
    if (!geometry) throw new Error('Unable to create instanced evacuation figure')
    const material = new THREE.MeshStandardMaterial({
      color: AGENT_MOVING,
      emissive: '#231812',
      emissiveIntensity: 0.24,
      roughness: 0.68,
      metalness: 0,
    })
    material.fog = false
    const exitingMaterial = new THREE.MeshStandardMaterial({
      color: AGENT_EXITING,
      emissive: '#133c2c',
      emissiveIntensity: 0.28,
      roughness: 0.64,
      metalness: 0,
      transparent: true,
      opacity: 1,
      depthWrite: false,
    })
    exitingMaterial.fog = false
    this.agentMesh = new THREE.InstancedMesh(geometry, material, 2000)
    this.exitingAgentMesh = new THREE.InstancedMesh(geometry, exitingMaterial, 2000)
    this.agentMesh.instanceMatrix.setUsage(THREE.DynamicDrawUsage)
    this.exitingAgentMesh.instanceMatrix.setUsage(THREE.DynamicDrawUsage)
    this.agentMesh.frustumCulled = false
    this.exitingAgentMesh.frustumCulled = false
    this.agentMesh.count = 0
    this.exitingAgentMesh.count = 0
    this.exitingAgentMesh.renderOrder = 2
    this.dynamicRoot.add(this.agentMesh, this.exitingAgentMesh)
  }

  private updateAgentInstances(): void {
    const mesh = this.agentMesh
    const exitingMesh = this.exitingAgentMesh
    if (!mesh || !exitingMesh || !this.currentFrom || !this.currentTo) return
    const alpha = smoothstep(this.currentAlpha)
    let visibleIndex = 0
    let exitingIndex = 0
    for (const motion of this.motions) {
      const from = motion.from === null ? null : this.cells[motion.from]
      const to = motion.to === null ? null : this.cells[motion.to]
      const reference = to ?? from
      if (!reference) continue
      if (this.selectedFloor !== 'all') {
        const touchesSelectedFloor = from?.floorId === this.selectedFloor
          || to?.floorId === this.selectedFloor
        if (!touchesSelectedFloor) continue
      }

      const fromPosition = this.cellPosition(from ?? reference)
      const toPosition = this.cellPosition(to ?? reference)
      let position = fromPosition.lerp(toPosition, alpha)
      if (motion.kind === 'stair' && from && to) {
        position = this.stairMotionPosition(motion, from, to, alpha)
      } else if (motion.kind === 'stair-step' && from && to) {
        position = this.stairStepPosition(from, to, alpha)
      }
      let scale = 1
      if (motion.kind === 'appear') scale = Math.max(0.05, alpha)
      if (motion.kind === 'buffer' && motion.agentId !== undefined) {
        const angle = motion.agentId * 2.399963229728653
        position.x += Math.cos(angle) * 0.055
        position.z += Math.sin(angle) * 0.055
      }
      this.tempObject.position.copy(position)
      this.tempObject.rotation.set(0, 0, 0)
      this.tempObject.scale.setScalar(scale)
      this.tempObject.updateMatrix()
      if (motion.kind === 'disappear') {
        exitingMesh.setMatrixAt(exitingIndex, this.tempObject.matrix)
        exitingIndex += 1
      } else {
        mesh.setMatrixAt(visibleIndex, this.tempObject.matrix)
        visibleIndex += 1
      }
    }
    mesh.count = visibleIndex
    exitingMesh.count = exitingIndex
    mesh.instanceMatrix.needsUpdate = true
    exitingMesh.instanceMatrix.needsUpdate = true
    const fadeProgress = smoothstep(Math.min(1, this.currentAlpha / 0.7))
    ;(exitingMesh.material as THREE.MeshStandardMaterial).opacity = 1 - fadeProgress
  }

  private cellPosition(cell: SceneCell): THREE.Vector3 {
    const z = cell.displayZ ?? cell.z
    return new THREE.Vector3(
      cell.x,
      z + 0.34 + this.displayOffsetAtZ(z),
      -cell.y,
    )
  }

  private stairStepPosition(
    from: SceneCell,
    to: SceneCell,
    alpha: number,
  ): THREE.Vector3 {
    const start = this.cellPosition(from)
    const end = this.cellPosition(to)
    const position = start.clone().lerp(end, alpha)
    const liftProgress = smoothstep(THREE.MathUtils.clamp((alpha - 0.12) / 0.76, 0, 1))
    position.y = THREE.MathUtils.lerp(start.y, end.y, liftProgress)
    return position
  }

  private stairPointPosition(point: SceneStairPoint, lift = 0.34): THREE.Vector3 {
    return new THREE.Vector3(
      point.x,
      point.z + lift + this.displayOffsetAtZ(point.z),
      -point.y,
    )
  }

  private stairMotionPosition(
    motion: AgentMotion,
    from: SceneCell,
    to: SceneCell,
    alpha: number,
  ): THREE.Vector3 {
    const route = this.scenePayload?.stairRoutes.find(
      (candidate) => candidate.id === motion.routeId,
    )
    if (!route) return this.cellPosition(from).lerp(this.cellPosition(to), alpha)
    const routePoints = stairRouteSegmentPoints(route, from, to)
    const points = [
      this.cellPosition(from),
      ...routePoints.map((point) => this.stairPointPosition(point)),
      this.cellPosition(to),
    ]
    const deduplicated = points.filter(
      (point, index) => index === 0 || point.distanceToSquared(points[index - 1]) > 1e-6,
    )
    return this.interpolatePolyline(deduplicated, alpha)
  }

  private interpolatePolyline(points: THREE.Vector3[], alpha: number): THREE.Vector3 {
    if (!points.length) return new THREE.Vector3()
    if (points.length === 1) return points[0].clone()
    const lengths: number[] = []
    let total = 0
    for (let index = 1; index < points.length; index += 1) {
      const length = points[index - 1].distanceTo(points[index])
      lengths.push(length)
      total += length
    }
    if (total <= 1e-6) return points[points.length - 1].clone()
    let remaining = THREE.MathUtils.clamp(alpha, 0, 1) * total
    for (let index = 0; index < lengths.length; index += 1) {
      const length = lengths[index]
      if (remaining <= length || index === lengths.length - 1) {
        return points[index].clone().lerp(
          points[index + 1],
          length <= 1e-6 ? 1 : remaining / length,
        )
      }
      remaining -= length
    }
    return points[points.length - 1].clone()
  }

  private displayOffsetAtZ(z: number): number {
    const payload = this.scenePayload
    if (!this.exploded || this.selectedFloor !== 'all' || !payload) return 0
    const floors = [...payload.floors].sort((a, b) => a.z - b.z)
    if (!floors.length || z <= floors[0].z) return 0
    for (let index = 1; index < floors.length; index += 1) {
      const lower = floors[index - 1]
      const upper = floors[index]
      if (z > upper.z) continue
      const span = Math.max(1e-6, upper.z - lower.z)
      const progress = THREE.MathUtils.clamp((z - lower.z) / span, 0, 1)
      return THREE.MathUtils.lerp((index - 1) * 1.65, index * 1.65, progress)
    }
    return Math.max(0, floors.length - 1) * 1.65
  }

  private floorOffset(floorId: string): number {
    if (!this.exploded || this.selectedFloor !== 'all' || !this.scenePayload) return 0
    const index = this.scenePayload.floors.findIndex((floor) => floor.id === floorId)
    return Math.max(0, index) * 1.65
  }

  private applyFloorState(): void {
    for (const [floorId, visual] of this.floorVisuals) {
      visual.group.visible = this.selectedFloor === 'all' || this.selectedFloor === floorId
      visual.group.position.y = this.floorOffset(floorId)
    }
    this.rebuildDoors()
    this.rebuildVerticalConnectors()
  }

  private resize(): void {
    const width = Math.max(1, this.canvas.clientWidth)
    const height = Math.max(1, this.canvas.clientHeight)
    this.renderer.setSize(width, height, false)
    this.camera.aspect = width / height
    this.camera.updateProjectionMatrix()
  }

  private renderLoop = (): void => {
    this.controls.update()
    this.renderer.render(this.scene, this.camera)
    this.animationId = requestAnimationFrame(this.renderLoop)
  }

  private clearBuilding(): void {
    this.floorVisuals.clear()
    this.motionKey = ''
    this.motions = []
    for (const child of [...this.buildingRoot.children]) {
      this.disposeObject(child)
      this.buildingRoot.remove(child)
    }
    for (const child of [...this.verticalRoot.children]) {
      this.disposeObject(child)
      this.verticalRoot.remove(child)
    }
    for (const child of [...this.doorRoot.children]) {
      this.disposeObject(child)
      this.doorRoot.remove(child)
    }
    this.disposeAgents()
  }

  private disposeAgents(): void {
    const geometry = this.agentMesh?.geometry ?? this.exitingAgentMesh?.geometry
    for (const mesh of [this.agentMesh, this.exitingAgentMesh]) {
      if (!mesh) continue
      this.dynamicRoot.remove(mesh)
      if (Array.isArray(mesh.material)) {
        mesh.material.forEach((material) => material.dispose())
      } else {
        mesh.material.dispose()
      }
    }
    geometry?.dispose()
    this.agentMesh = null
    this.exitingAgentMesh = null
  }

  private disposeObject(object: THREE.Object3D): void {
    object.traverse((child) => {
      const mesh = child as THREE.Mesh
      mesh.geometry?.dispose()
      if (Array.isArray(mesh.material)) {
        mesh.material.forEach((material) => material.dispose())
      } else {
        mesh.material?.dispose()
      }
    })
  }
}
