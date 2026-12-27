// canvas.js — 双 Canvas 分层渲染
// 优化策略：
//   - 底层 canvas：静态地图（导航网格/格子），只在地图变化时重绘
//   - 顶层 canvas：拓扑节点、连线预览等动态标注
//   - 导航网格添加视锥剔除，减少无效绘制

export class MapRenderer {
  constructor(canvasContainer) {
    // 创建双层 canvas
    this.container = canvasContainer;
    this.staticCanvas = document.createElement("canvas");
    this.dynamicCanvas = document.createElement("canvas");

    this.staticCanvas.style.position = "absolute";
    this.staticCanvas.style.top = "0";
    this.staticCanvas.style.left = "0";
    this.staticCanvas.style.width = "100%";
    this.staticCanvas.style.height = "100%";
    this.staticCanvas.style.cursor = "grab";

    this.dynamicCanvas.style.position = "absolute";
    this.dynamicCanvas.style.top = "0";
    this.dynamicCanvas.style.left = "0";
    this.dynamicCanvas.style.width = "100%";
    this.dynamicCanvas.style.height = "100%";
    this.dynamicCanvas.style.pointerEvents = "none"; // 让交互穿透到静态层

    // 将 canvas 添加到容器
    this.container.appendChild(this.staticCanvas);
    this.container.appendChild(this.dynamicCanvas);

    // 保持原有 canvas 的引用以兼容交互代码
    this.canvas = this.staticCanvas;

    this.staticCtx = this.staticCanvas.getContext("2d");
    this.dynamicCtx = this.dynamicCanvas.getContext("2d");
    this.ctx = this.dynamicCtx; // 默认 ctx 指向动态层

    // 数据
    this.data = null;
    this.vertMap = new Map();
    this.gridCells = null;
    this.gridSize = 0.5;
    this.distField = null;
    this.maxDistance = 0;
    this.gridCellByKey = new Map();
    this.gridCellsByKey = new Map();
    this.gridCellsByCoord = new Map();
    this.currentFloorIndex = 0;
    this.showAllFloors = false;
    this.floorBounds = [];
    this.stairRoomIds = new Set();
    this.roomZRanges = new Map();

    // 区域划分显示状态
    this.hoverRoomId = null;
    this.selectedRoomId = null;
    this.hoverRegionBinding = null;
    this.selectedRegionBinding = null;
    this.hoverRegionDivisionId = null;
    this.regionPreview = null;
    this.regionDivisions = [];
    this.sourceNodes = [];
    this.showRegions = true;
    this.topologyNodes = [];
    this.topologyEdges = [];
    this.topologyConnectors = [];
    this.topologyEdgePreview = null;
    this.showTopology = true;
    this.showTopologyConnectors = true;
    this.selectedTopologyNodeId = null;
    this.selectedTopologyEdgeId = null;
    this.hoverTopologyNodeId = null;
    this.hoverTopologyEdgeId = null;
    this.topologyBinding = null;
    this.topologyCandidates = [];
    this.activeTopologyCandidateId = null;
    this.topologyPreviewPoint = null;
    this.topologyAlignmentGuides = [];
    this.topologyIssueHighlights = [];
    this.activeTopologyIssueIndex = null;

    // 视图
    this.view = { x: 0, y: 0, zoom: 1 };
    this.bounds = { minX: 0, maxX: 0, minY: 0, maxY: 0 };

    // 显示开关
    this.showGrid = false;
    this.showDistance = false;
    this.showEdges = true;
    this.useRealColor = true;

    this.padding = 40;
    this._rafStatic = null;
    this._rafDynamic = null;
    this._staticDirty = true; // 静态层是否需要重绘
    this._panPreview = { active: false, x: 0, y: 0 };
    this._viewPreview = { active: false };
  }

  setData(data) {
    this.data = data;
    this.vertMap.clear();
    for (const v of data.verts) this.vertMap.set(v.id, v);
    this.bounds = { ...data.bounds };
    this.currentFloorIndex = 0;
    this.showAllFloors = false;
    this.stairRoomIds = new Set((data.stairs || []).map((roomId) => Number(roomId)));
    this.roomZRanges = this._computeRoomZRanges();
    this.floorBounds = this._computeFloorBounds();
    this.nodeColors = data.node_colors || {};
    this.gridCells = null;
    this.gridCellByKey.clear();
    this.gridCellsByKey.clear();
    this.gridCellsByCoord.clear();
    this.distField = null;
    this.hoverRoomId = null;
    this.selectedRoomId = null;
    this.hoverRegionBinding = null;
    this.selectedRegionBinding = null;
    this.hoverRegionDivisionId = null;
    this.regionPreview = null;
    this.regionDivisions = [];
    this.sourceNodes = data.source_nodes || [];
    this.topologyNodes = [];
    this.topologyEdges = [];
    this.topologyConnectors = [];
    this.topologyEdgePreview = null;
    this.selectedTopologyNodeId = null;
    this.selectedTopologyEdgeId = null;
    this.hoverTopologyNodeId = null;
    this.hoverTopologyEdgeId = null;
    this.topologyBinding = null;
    this.topologyCandidates = [];
    this.activeTopologyCandidateId = null;
    this.topologyPreviewPoint = null;
    this.topologyAlignmentGuides = [];
    this.topologyIssueHighlights = [];
    this.activeTopologyIssueIndex = null;
    this._staticDirty = true;
    this.resetView();
  }

  setGrid(cells, size) {
    this.gridCells = cells;
    this.gridSize = size;
    this.gridCellByKey = new Map();
    this.gridCellsByKey = new Map();
    this.gridCellsByCoord = new Map();
    for (const cell of cells || []) {
      const key = `${cell.c},${cell.r},${cell.room_id}`;
      this.gridCellByKey.set(key, cell);
      if (!this.gridCellsByKey.has(key)) this.gridCellsByKey.set(key, []);
      this.gridCellsByKey.get(key).push(cell);
      const coordKey = `${cell.c},${cell.r}`;
      if (!this.gridCellsByCoord.has(coordKey)) this.gridCellsByCoord.set(coordKey, []);
      this.gridCellsByCoord.get(coordKey).push(cell);
    }
    this._staticDirty = true;
  }

  setDistanceField(fieldObj, maxDistance) {
    this.distField = fieldObj ? new Map(Object.entries(fieldObj)) : null;
    this.maxDistance = maxDistance || 0;
    this._staticDirty = true;
  }

  setRegionHover(roomId) {
    if (this.hoverRoomId === roomId) return;
    this.hoverRoomId = roomId;
    this._staticDirty = true;
  }

  setSelectedRoom(roomId) {
    if (this.selectedRoomId === roomId) return;
    this.selectedRoomId = roomId;
    this._staticDirty = true;
  }

  setRegionHoverBinding(binding) {
    this.hoverRegionBinding = binding;
    this._staticDirty = true;
    this.requestRenderStatic();
  }

  setSelectedRegionBinding(binding) {
    this.selectedRegionBinding = binding;
    this._staticDirty = true;
    this.requestRenderStatic();
  }

  setRegionPreview(preview) {
    this.regionPreview = preview;
    this._staticDirty = true;
  }

  setRegionDivisions(divisions) {
    this.regionDivisions = divisions || [];
    this._staticDirty = true;
  }

  setHoverRegionDivision(divisionId) {
    if (this.hoverRegionDivisionId === divisionId) return;
    this.hoverRegionDivisionId = divisionId;
    this._staticDirty = true;
    this.requestRenderStatic();
  }

  setShowRegions(show) {
    this.showRegions = show;
    this._staticDirty = true;
  }

  setTopologyNodes(nodes) {
    this.topologyNodes = nodes || [];
    this.requestRenderDynamic();
  }

  setTopologyEdges(edges) {
    this.topologyEdges = edges || [];
    this.requestRenderDynamic();
  }

  setTopologyConnectors(connectors) {
    this.topologyConnectors = connectors || [];
    this.requestRenderDynamic();
  }

  setTopologyEdgePreview(edge) {
    this.topologyEdgePreview = edge;
    this.requestRenderDynamic();
  }

  setShowTopology(show) {
    this.showTopology = show;
    this.requestRenderDynamic();
  }

  setShowTopologyConnectors(show) {
    this.showTopologyConnectors = show;
    this.requestRenderDynamic();
  }

  setSelectedTopologyNode(nodeId) {
    this.selectedTopologyNodeId = nodeId;
    this.requestRenderDynamic();
  }

  setSelectedTopologyEdge(edgeId) {
    this.selectedTopologyEdgeId = edgeId;
    this.requestRenderDynamic();
  }

  setHoverTopologyNode(nodeId) {
    if (this.hoverTopologyNodeId === nodeId) return;
    this.hoverTopologyNodeId = nodeId;
    this.requestRenderDynamic();
  }

  setHoverTopologyEdge(edgeId) {
    if (this.hoverTopologyEdgeId === edgeId) return;
    this.hoverTopologyEdgeId = edgeId;
    this.requestRenderDynamic();
  }

  setTopologyBinding(binding) {
    this.topologyBinding = binding;
    this._staticDirty = true;
  }

  setTopologyCandidates(candidates, activeId = null) {
    this.topologyCandidates = candidates || [];
    this.activeTopologyCandidateId = activeId;
    this.requestRenderDynamic();
  }

  setTopologyPreviewPoint(point) {
    this.topologyPreviewPoint = point;
    this.requestRenderDynamic();
  }

  setTopologyAlignmentGuides(guides) {
    this.topologyAlignmentGuides = guides || [];
    this.requestRenderDynamic();
  }

  setTopologyIssueHighlights(highlights, activeIndex = null) {
    this.topologyIssueHighlights = highlights || [];
    this.activeTopologyIssueIndex = activeIndex;
    this.requestRenderDynamic();
  }

  resetView() {
    this.view = { x: 0, y: 0, zoom: 1 };
    this._staticDirty = true;
  }

  currentFloor() {
    const floors = this.data?.floors || [];
    return floors[this.currentFloorIndex] || floors[0] || null;
  }

  geometryLayers() {
    return this.data?.display_layers?.length ? this.data.display_layers : (this.data?.floors || []);
  }

  setCurrentFloorIndex(index, opts = {}) {
    const floors = this.data?.floors || [];
    const maxIndex = Math.max(floors.length - 1, 0);
    this.currentFloorIndex = Math.max(0, Math.min(Number(index) || 0, maxIndex));
    if (opts.resetView !== false) this.resetView();
    this._staticDirty = true;
    this.requestRender();
  }

  setShowAllFloors(show) {
    this.showAllFloors = Boolean(show);
    this._staticDirty = true;
    this.requestRender();
  }

  _currentFloorZ() {
    const floor = this.currentFloor();
    return floor && Number.isFinite(Number(floor.z)) ? Number(floor.z) : null;
  }

  _currentGeometryLayer() {
    return this.geometryLayers()[this.currentFloorIndex] || null;
  }

  _floorTolerance() {
    const layer = this._currentGeometryLayer();
    if (layer && Number.isFinite(Number(layer.z_tolerance))) {
      return Math.max(0.1, Number(layer.z_tolerance));
    }
    const zs = this.geometryLayers()
      .map((floor) => Number(floor.z))
      .filter(Number.isFinite)
      .sort((a, b) => a - b);
    if (zs.length < 2) return 2.0;
    let minGap = Infinity;
    for (let i = 1; i < zs.length; i++) {
      const gap = Math.abs(zs[i] - zs[i - 1]);
      if (gap > 1e-9) minGap = Math.min(minGap, gap);
    }
    if (!Number.isFinite(minGap)) return 2.0;
    return Math.max(0.1, Math.min(2.0, minGap / 2 - 1e-6));
  }

  _isZOnFloor(z, floorZ, tolerance = this._floorTolerance()) {
    if (!Number.isFinite(Number(z)) || !Number.isFinite(Number(floorZ))) return true;
    return Math.abs(Number(z) - Number(floorZ)) <= tolerance;
  }

  isZOnCurrentFloor(z, tolerance = this._floorTolerance()) {
    const layer = this._currentGeometryLayer();
    const floorZ = layer && Number.isFinite(Number(layer.z)) ? Number(layer.z) : this._currentFloorZ();
    if (floorZ === null) return true;
    return this._isZOnFloor(z, floorZ, tolerance);
  }

  isCellOnCurrentFloor(cell) {
    if (!cell) return false;
    return this.isZOnCurrentFloor(cell.z);
  }

  _floorStateForZ(z) {
    if (this.isZOnCurrentFloor(z)) return "current";
    return this.showAllFloors ? "other" : "hidden";
  }

  _computeFloorBounds() {
    const floors = this.data?.floors || [];
    const layers = this.geometryLayers();
    const defaultBounds = { ...this.bounds };
    return floors.map((floor, index) => {
      const layer = layers[index] || floor;
      const xs = [];
      const ys = [];
      const z = Number(layer.z);
      if (!Number.isFinite(z)) return defaultBounds;
      const tolerance = Number.isFinite(Number(layer.z_tolerance))
        ? Math.max(0.1, Number(layer.z_tolerance))
        : 0.1;
      for (const v of this.vertMap.values()) {
        if (!this._isZOnFloor(v.z, z, tolerance)) continue;
        xs.push(v.x);
        ys.push(v.y);
      }
      if (!xs.length) return defaultBounds;
      return {
        minX: Math.min(...xs),
        maxX: Math.max(...xs),
        minY: Math.min(...ys),
        maxY: Math.max(...ys),
      };
    });
  }

  _computeRoomZRanges() {
    const ranges = new Map();
    for (const tri of this.data?.navmesh || []) {
      const values = [tri.v1, tri.v2, tri.v3]
        .map((vid) => this.vertMap.get(vid)?.z)
        .filter((z) => Number.isFinite(Number(z)))
        .map(Number);
      if (!values.length) continue;
      const current = ranges.get(tri.node_id) || { min: Infinity, max: -Infinity };
      current.min = Math.min(current.min, ...values);
      current.max = Math.max(current.max, ...values);
      ranges.set(tri.node_id, current);
    }
    return ranges;
  }

  _isStairRoom(roomId) {
    return this.stairRoomIds.has(Number(roomId));
  }

  _currentLayerBand() {
    const layer = this._currentGeometryLayer();
    if (layer) {
      const zMin = Number(layer.z_min);
      const zMax = Number(layer.z_max);
      if (Number.isFinite(zMin) && Number.isFinite(zMax)) {
        return { min: Math.min(zMin, zMax), max: Math.max(zMin, zMax) };
      }
    }

    const z = this._currentFloorZ();
    if (z === null) return null;
    const tolerance = this._floorTolerance();
    return { min: z - tolerance, max: z + tolerance };
  }

  _rangesIntersect(aMin, aMax, bMin, bMax, tolerance = 0.1) {
    return aMin <= bMax + tolerance && aMax >= bMin - tolerance;
  }

  _stairRoomTouchesCurrentLayer(roomId) {
    if (this.showAllFloors) return true;
    if (!this._isStairRoom(roomId)) return false;
    const range = this.roomZRanges.get(Number(roomId));
    const band = this._currentLayerBand();
    if (!range || !band) return false;
    return this._rangesIntersect(range.min, range.max, band.min, band.max);
  }

  _currentBounds() {
    return this.floorBounds[this.currentFloorIndex] || this.bounds;
  }

  _triZ(tri) {
    const v1 = this.vertMap.get(tri.v1);
    const v2 = this.vertMap.get(tri.v2);
    const v3 = this.vertMap.get(tri.v3);
    if (!v1 || !v2 || !v3) return null;
    return (v1.z + v2.z + v3.z) / 3;
  }

  _edgeZ(edge) {
    const v1 = this.vertMap.get(edge.v1);
    const v2 = this.vertMap.get(edge.v2);
    if (!v1 || !v2) return null;
    return (v1.z + v2.z) / 2;
  }

  _cellVisibleInRange(cell, vis, half = this.gridSize / 2) {
    return !(
      cell.cx + half < vis.minX ||
      cell.cx - half > vis.maxX ||
      cell.cy + half < vis.minY ||
      cell.cy - half > vis.maxY
    );
  }

  _cellsForKey(key) {
    const text = String(key);
    const cells = this.gridCellsByKey.get(text);
    if (cells?.length) return cells;
    const cell = this.gridCellByKey.get(text);
    return cell ? [cell] : [];
  }

  _currentFloorCellsForKey(key) {
    return this._cellsForKey(key).filter((cell) => this.isCellOnCurrentFloor(cell));
  }

  _currentFloorCellForKey(key) {
    const cells = this._currentFloorCellsForKey(key);
    if (!cells.length) return null;
    const layer = this._currentGeometryLayer();
    const floorZ = Number(layer?.z ?? this._currentFloorZ());
    if (!Number.isFinite(floorZ)) return cells[0];
    return cells
      .slice()
      .sort((a, b) =>
        Math.abs(Number(a.z) - floorZ) - Math.abs(Number(b.z) - floorZ) ||
        Number(a.r) - Number(b.r) ||
        Number(a.c) - Number(b.c)
      )[0];
  }

  // 坐标变换
  _transform(view = this.view) {
    const rect = this.dynamicCanvas.getBoundingClientRect();
    const width = rect.width;
    const height = rect.height;
    const { minX, maxX, minY, maxY } = this._currentBounds();
    const mapW = maxX - minX || 1;
    const mapH = maxY - minY || 1;
    const baseScale = Math.min(
      (width - 2 * this.padding) / mapW,
      (height - 2 * this.padding) / mapH
    );
    const finalScale = baseScale * view.zoom;
    const tx = (width - mapW * finalScale) / 2 + view.x;
    const ty = (height - mapH * finalScale) / 2 + view.y;
    return { width, height, minX, minY, finalScale, tx, ty };
  }

  screenToWorld(sx, sy, view = this.view) {
    const t = this._transform(view);
    return {
      x: (sx - t.tx) / t.finalScale + t.minX,
      y: (t.height - t.ty - sy) / t.finalScale + t.minY,
    };
  }

  worldUnitsForPixels(pixels) {
    const t = this._transform();
    return pixels / t.finalScale;
  }

  _visibleWorldRange(t) {
    return {
      minX: -t.tx / t.finalScale + t.minX,
      maxX: (t.width - t.tx) / t.finalScale + t.minX,
      minY: -t.ty / t.finalScale + t.minY,
      maxY: (t.height - t.ty) / t.finalScale + t.minY,
    };
  }

  _roomColor(roomId, alpha = 0.8) {
    if (this.useRealColor && this.nodeColors && this.nodeColors[roomId]) {
      const [r, g, b] = this.nodeColors[roomId];
      return `rgba(${(r * 255) | 0},${(g * 255) | 0},${(b * 255) | 0},${alpha})`;
    }
    const hue = (roomId * 137.508) % 360;
    return `hsla(${hue}, 70%, 60%, ${alpha})`;
  }

  _distColor(dist) {
    const ratio = Math.min(1, dist / (this.maxDistance || 1));
    const hue = Math.floor(((1 - ratio) * 120) / 5) * 5;
    return `hsla(${hue}, 100%, 45%, 0.7)`;
  }

  _canvasLayers() {
    return [this.staticCanvas, this.dynamicCanvas];
  }

  _setCanvasLayerTransform(transform) {
    for (const canvas of this._canvasLayers()) {
      canvas.style.transform = transform;
    }
  }

  _preparePreviewLayers() {
    for (const canvas of this._canvasLayers()) {
      canvas.style.transformOrigin = "0 0";
      canvas.style.willChange = "transform";
      canvas.style.transition = "none";
    }
  }

  _clearPreviewLayerStyles() {
    for (const canvas of this._canvasLayers()) {
      canvas.style.transform = "";
      canvas.style.transformOrigin = "";
      canvas.style.willChange = "";
      canvas.style.transition = "";
    }
  }

  beginPanPreview() {
    this._panPreview = { active: true, x: 0, y: 0 };
    this._preparePreviewLayers();
  }

  updatePanPreview(x, y) {
    if (!this._panPreview.active) this.beginPanPreview();
    this._panPreview.x = Number(x) || 0;
    this._panPreview.y = Number(y) || 0;
    const transform = `translate3d(${this._panPreview.x}px, ${this._panPreview.y}px, 0)`;
    this._setCanvasLayerTransform(transform);
  }

  commitPanPreview() {
    if (!this._panPreview.active) return;
    const dx = this._panPreview.x;
    const dy = this._panPreview.y;
    this.view.x += dx;
    this.view.y -= dy;
    this._panPreview = { active: false, x: 0, y: 0 };
    this._clearPreviewLayerStyles();
    this.requestRender();
  }

  updateViewPreview(view) {
    const nextView = {
      x: Number(view?.x) || 0,
      y: Number(view?.y) || 0,
      zoom: Number(view?.zoom) || 1,
    };
    this._viewPreview = { active: true, view: nextView };
    this._preparePreviewLayers();

    const base = this._transform(this.view);
    const next = this._transform(nextView);
    const ratio = next.finalScale / base.finalScale;
    const dx = next.tx - ratio * base.tx;
    const dy = (next.height - next.ty) - ratio * (base.height - base.ty);
    this._setCanvasLayerTransform(`matrix(${ratio}, 0, 0, ${ratio}, ${dx}, ${dy})`);
  }

  commitViewPreview(view = this._viewPreview.view) {
    if (!this._viewPreview.active || !view) return;
    this.view = {
      x: Number(view.x) || 0,
      y: Number(view.y) || 0,
      zoom: Number(view.zoom) || 1,
    };
    this._viewPreview = { active: false };
    this._clearPreviewLayerStyles();
    this.requestRender();
  }

  _prepareCanvas(canvas, ctx) {
    const rect = canvas.getBoundingClientRect();
    const dpr = window.devicePixelRatio || 1;
    const width = Math.max(1, Math.round(rect.width * dpr));
    const height = Math.max(1, Math.round(rect.height * dpr));
    if (canvas.width !== width) canvas.width = width;
    if (canvas.height !== height) canvas.height = height;
    ctx.resetTransform();
    ctx.scale(dpr, dpr);
    ctx.clearRect(0, 0, rect.width, rect.height);
    return rect;
  }

  requestRender() {
    this._staticDirty = true;
    this.requestRenderStatic();
    this.requestRenderDynamic();
  }

  requestRenderStatic() {
    if (this._rafStatic) return;
    this._rafStatic = requestAnimationFrame(() => {
      this._rafStatic = null;
      if (this._staticDirty) {
        this._renderStatic();
        this._staticDirty = false;
      }
    });
  }

  requestRenderDynamic() {
    if (this._rafDynamic) return;
    this._rafDynamic = requestAnimationFrame(() => {
      this._rafDynamic = null;
      this._renderDynamic();
    });
  }

  _renderStatic() {
    const ctx = this.staticCtx;
    const rect = this._prepareCanvas(this.staticCanvas, ctx);

    if (!this.data) return;

    const t = this._transform();
    const vis = this._visibleWorldRange(t);

    ctx.save();
    ctx.translate(t.tx, t.height - t.ty);
    ctx.scale(t.finalScale, -t.finalScale);
    ctx.translate(-t.minX, -t.minY);

    if (this.showGrid && this.gridCells) {
      this._drawGrid(ctx, vis, t.finalScale);
    } else {
      this._drawNavmesh(ctx, vis);
    }
    this._drawStairHints(ctx, vis, t.finalScale);

    if (this.showGrid && this.gridCells) {
      if (this.showRegions) this._drawRegionDivisions(ctx, vis);
      if (this.regionPreview) this._drawDivision(this.regionPreview, ctx, vis, true);
      this._drawRegionFocusBindings(ctx, vis);
      if (this.topologyBinding) this._drawTopologyBinding(ctx, vis);
      this._drawRoomFocus(ctx, vis);
    }

    if (this.showEdges) this._drawEdges(ctx, vis, t.finalScale);

    if (this.showGrid && this.gridCells) {
      if (this.showRegions) this._drawDivisionLines(ctx, false);
      if (this.regionPreview) this._drawDivisionLine(this.regionPreview, ctx, true);
    }

    ctx.restore();
  }

  _renderDynamic() {
    const ctx = this.dynamicCtx;
    const rect = this._prepareCanvas(this.dynamicCanvas, ctx);

    if (!this.data) return;

    const t = this._transform();

    ctx.save();
    ctx.translate(t.tx, t.height - t.ty);
    ctx.scale(t.finalScale, -t.finalScale);
    ctx.translate(-t.minX, -t.minY);

    const vis = this._visibleWorldRange(t);

    if (this.showTopology && this.topologyIssueHighlights.length > 0) {
      this._drawTopologyIssueRegions(ctx, t.finalScale, vis);
    }
    if (this.showTopology && this.showTopologyConnectors && this.topologyConnectors.length > 0) {
      this._drawTopologyConnectors(ctx, t.finalScale, vis);
    }
    if (this.showTopology && this.topologyEdges.length > 0) {
      this._drawTopologyEdges(ctx, t.finalScale);
    }
    if (this.showTopology && this.topologyIssueHighlights.length > 0) {
      this._drawTopologyIssueEdges(ctx, t.finalScale);
    }
    if (this.showTopology && this.topologyEdgePreview) {
      this._drawTopologyEdge(this.topologyEdgePreview, ctx, t.finalScale, true);
    }
    if (this.showTopology && this.topologyAlignmentGuides.length > 0) {
      this._drawTopologyAlignmentGuides(ctx, t.finalScale);
    }
    if (this.showTopology && this.sourceNodes.length > 0) {
      this._drawSourceNodes(ctx, t.finalScale);
    }
    if (this.showTopology && this.topologyNodes.length > 0) {
      this._drawTopologyNodes(ctx, t.finalScale);
    }
    if (this.showTopology && this.topologyIssueHighlights.length > 0) {
      this._drawTopologyIssueNodes(ctx, t.finalScale);
    }
    if (this.showTopology && this.topologyPreviewPoint) {
      this._drawTopologyPreviewPoint(ctx, t.finalScale);
    }
    if (this.showTopology && this.topologyCandidates.length > 0) {
      this._drawTopologyCandidates(ctx, t.finalScale);
    }
    ctx.restore();
  }

  render() {
    // 兼容旧的 render() 调用，触发静态层重绘
    this.requestRender();
  }

  _drawNavmesh(ctx, vis) {
    const drawGroup = (floorState) => {
      const byRoom = new Map();
      for (const tri of this.data.navmesh) {
        if (this._floorStateForZ(this._triZ(tri)) !== floorState) continue;
        const v1 = this.vertMap.get(tri.v1);
        const v2 = this.vertMap.get(tri.v2);
        const v3 = this.vertMap.get(tri.v3);
        if (!v1 || !v2 || !v3) continue;

        // 视锥剔除：只绘制可见区域的三角形
        const minX = Math.min(v1.x, v2.x, v3.x);
        const maxX = Math.max(v1.x, v2.x, v3.x);
        const minY = Math.min(v1.y, v2.y, v3.y);
        const maxY = Math.max(v1.y, v2.y, v3.y);
        if (maxX < vis.minX || minX > vis.maxX || maxY < vis.minY || minY > vis.maxY) continue;

        if (!byRoom.has(tri.node_id)) byRoom.set(tri.node_id, []);
        byRoom.get(tri.node_id).push([v1, v2, v3]);
      }

      for (const [roomId, triangles] of byRoom) {
        ctx.beginPath();
        for (const [v1, v2, v3] of triangles) {
          ctx.moveTo(v1.x, v1.y);
          ctx.lineTo(v2.x, v2.y);
          ctx.lineTo(v3.x, v3.y);
          ctx.closePath();
        }
        ctx.fillStyle = this._roomColor(roomId, floorState === "current" ? 0.8 : 0.18);
        ctx.fill();
      }
    };

    if (this.showAllFloors) {
      drawGroup("other");
    }
    drawGroup("current");
  }

  _drawGrid(ctx, vis, finalScale) {
    const gs = this.gridSize;
    const half = gs / 2;

    if (this.showDistance && this.distField && this.maxDistance > 0) {
      const byColor = new Map();
      for (const cell of this.gridCells) {
        if (!this.isCellOnCurrentFloor(cell)) continue;
        if (!this._cellVisibleInRange(cell, vis, half)) continue;
        const key = `${cell.c},${cell.r},${cell.room_id}`;
        const d = this.distField.get(key);
        if (d === undefined) continue;
        const color = this._distColor(d);
        if (!byColor.has(color)) byColor.set(color, []);
        byColor.get(color).push(cell);
      }
      for (const [color, cells] of byColor) {
        ctx.beginPath();
        for (const cell of cells) ctx.rect(cell.c * gs, cell.r * gs, gs, gs);
        ctx.fillStyle = color;
        ctx.fill();
      }
      return;
    }

    const drawCells = (floorState) => {
      const byRoom = new Map();
      for (const cell of this.gridCells) {
        if (this._floorStateForZ(cell.z) !== floorState) continue;
        if (!this._cellVisibleInRange(cell, vis, half)) continue;
        if (!byRoom.has(cell.room_id)) byRoom.set(cell.room_id, []);
        byRoom.get(cell.room_id).push(cell);
      }
      for (const [roomId, cells] of byRoom) {
        ctx.beginPath();
        for (const cell of cells) ctx.rect(cell.c * gs, cell.r * gs, gs, gs);
        ctx.fillStyle = this._roomColor(roomId, floorState === "current" ? 0.8 : 0.18);
        ctx.fill();
      }

      if (gs * finalScale >= 4) {
        ctx.strokeStyle = floorState === "current" ? "rgba(0,0,0,0.1)" : "rgba(0,0,0,0.025)";
        ctx.lineWidth = 1 / finalScale;
        for (const [, cells] of byRoom) {
          for (const cell of cells) ctx.strokeRect(cell.c * gs, cell.r * gs, gs, gs);
        }
      }
    };

    if (this.showAllFloors) {
      drawCells("other");
    }
    drawCells("current");
  }

  _drawEdges(ctx, vis, finalScale) {
    const orderedEdges = [
      ...this.data.edges.filter((edge) =>
        !["door", "exit_door", "floor_outline"].includes(edge.type)
      ),
      ...this.data.edges.filter((edge) => edge.type === "floor_outline"),
      ...this.data.edges.filter((edge) => edge.type === "door" || edge.type === "exit_door"),
    ];

    const drawGroup = (floorState) => {
      const alpha = floorState === "current" ? 1 : 0.2;
      for (const edge of orderedEdges) {
        if (this._floorStateForZ(this._edgeZ(edge)) !== floorState) continue;
        const v1 = this.vertMap.get(edge.v1);
        const v2 = this.vertMap.get(edge.v2);
        if (!v1 || !v2) continue;

        // 剔除不可见的边
        const minX = Math.min(v1.x, v2.x);
        const maxX = Math.max(v1.x, v2.x);
        const minY = Math.min(v1.y, v2.y);
        const maxY = Math.max(v1.y, v2.y);
        if (maxX < vis.minX || minX > vis.maxX || maxY < vis.minY || minY > vis.maxY) continue;

        ctx.beginPath();
        ctx.moveTo(v1.x, v1.y);
        ctx.lineTo(v2.x, v2.y);
        if (edge.type === "door") {
          ctx.strokeStyle = `rgba(239, 68, 68, ${alpha})`;
          ctx.lineWidth = 4 / finalScale;
        } else if (edge.type === "exit_door") {
          ctx.strokeStyle = `rgba(34, 197, 94, ${alpha})`;
          ctx.lineWidth = 4 / finalScale;
        } else if (edge.type === "stair_edge" || edge.type === "stair_passage") {
          ctx.strokeStyle = `rgba(217, 119, 6, ${alpha})`;
          ctx.lineWidth = 3 / finalScale;
        } else if (edge.type === "vertical_passage") {
          ctx.strokeStyle = `rgba(14, 165, 233, ${alpha})`;
          ctx.lineWidth = 3 / finalScale;
        } else if (edge.type === "floor_outline") {
          ctx.strokeStyle = `rgba(15, 118, 110, ${floorState === "current" ? 0.95 : 0.22})`;
          ctx.lineWidth = 4.5 / finalScale;
        } else {
          ctx.strokeStyle = `rgba(31, 41, 55, ${floorState === "current" ? 1 : 0.28})`;
          ctx.lineWidth = 2 / finalScale;
        }
        ctx.lineJoin = "round";
        ctx.lineCap = "round";
        ctx.stroke();
      }
    };

    if (this.showAllFloors) {
      drawGroup("other");
    }
    drawGroup("current");
  }

  _drawStairHints(ctx, vis, finalScale) {
    if (!this.stairRoomIds.size) return;
    if (this.showGrid && this.gridCells) {
      this._drawStairGridHints(ctx, vis, finalScale);
      return;
    }
    this._drawStairNavmeshHints(ctx, vis, finalScale);
  }

  _drawStairNavmeshHints(ctx, vis, finalScale) {
    ctx.save();
    ctx.lineWidth = 1.4 / finalScale;
    ctx.strokeStyle = "rgba(20, 184, 166, 0.92)";
    for (const tri of this.data?.navmesh || []) {
      if (!this._stairRoomTouchesCurrentLayer(tri.node_id)) continue;
      const v1 = this.vertMap.get(tri.v1);
      const v2 = this.vertMap.get(tri.v2);
      const v3 = this.vertMap.get(tri.v3);
      if (!v1 || !v2 || !v3) continue;

      const minX = Math.min(v1.x, v2.x, v3.x);
      const maxX = Math.max(v1.x, v2.x, v3.x);
      const minY = Math.min(v1.y, v2.y, v3.y);
      const maxY = Math.max(v1.y, v2.y, v3.y);
      if (maxX < vis.minX || minX > vis.maxX || maxY < vis.minY || minY > vis.maxY) continue;

      ctx.beginPath();
      ctx.moveTo(v1.x, v1.y);
      ctx.lineTo(v2.x, v2.y);
      ctx.lineTo(v3.x, v3.y);
      ctx.closePath();
      ctx.fillStyle = "rgba(20, 184, 166, 0.24)";
      ctx.fill();
      ctx.stroke();
    }
    ctx.restore();
  }

  _drawStairGridHints(ctx, vis, finalScale) {
    const gs = this.gridSize;
    const cells = [];
    for (const cell of this.gridCells || []) {
      if (!this._stairRoomTouchesCurrentLayer(cell.room_id)) continue;
      if (!this._cellVisibleInRange(cell, vis, gs / 2)) continue;
      cells.push(cell);
    }
    if (!cells.length) return;

    ctx.save();
    ctx.beginPath();
    for (const cell of cells) {
      ctx.rect(cell.c * gs, cell.r * gs, gs, gs);
    }
    ctx.fillStyle = "rgba(20, 184, 166, 0.26)";
    ctx.fill();

    if (gs * finalScale >= 4) {
      ctx.strokeStyle = "rgba(153, 246, 228, 0.72)";
      ctx.lineWidth = 1.2 / finalScale;
      for (const cell of cells) {
        ctx.strokeRect(cell.c * gs, cell.r * gs, gs, gs);
      }
    }
    ctx.restore();
  }

  _drawCellKeys(ctx, cellKeys, color, alpha, vis) {
    const gs = this.gridSize;
    const [r, g, b] = color;
    const seen = new Set();
    ctx.fillStyle = `rgba(${r * 255}, ${g * 255}, ${b * 255}, ${alpha})`;
    ctx.beginPath();
    for (const key of cellKeys) {
      for (const cell of this._currentFloorCellsForKey(key)) {
        const visibleKey = `${cell.c},${cell.r},${cell.room_id},${cell.z}`;
        if (seen.has(visibleKey)) continue;
        seen.add(visibleKey);
        if (!this._cellVisibleInRange(cell, vis, gs / 2)) continue;
        ctx.rect(cell.c * gs, cell.r * gs, gs, gs);
      }
    }
    ctx.fill();
  }

  _divisionOnCurrentFloor(division) {
    for (const sub of division.sub_regions || []) {
      for (const key of sub.cell_keys || []) {
        if (this._currentFloorCellsForKey(key).length) return true;
      }
    }
    return false;
  }

  _drawDivision(division, ctx, vis, isPreview) {
    if (!this._divisionOnCurrentFloor(division)) return;
    const hovered = division.id === this.hoverRegionDivisionId;
    const alpha = isPreview ? 0.42 : hovered ? 0.5 : 0.34;
    for (const sub of division.sub_regions || []) {
      this._drawCellKeys(ctx, sub.cell_keys, sub.color, alpha, vis);
    }
  }

  _drawRegionDivisions(ctx, vis) {
    for (const division of this.regionDivisions) {
      this._drawDivision(division, ctx, vis, false);
    }
  }

  _drawRoomFocus(ctx, vis) {
    const roomIds = [];
    if (this.hoverRoomId !== null && this.hoverRoomId !== undefined) {
      roomIds.push([this.hoverRoomId, [0.37, 0.63, 1.0], 0.16]);
    }
    if (this.selectedRoomId !== null && this.selectedRoomId !== undefined) {
      roomIds.push([this.selectedRoomId, [1.0, 0.84, 0.18], 0.22]);
    }

    const gs = this.gridSize;
    for (const [roomId, color, alpha] of roomIds) {
      const [r, g, b] = color;
      ctx.fillStyle = `rgba(${r * 255}, ${g * 255}, ${b * 255}, ${alpha})`;
      ctx.beginPath();
      for (const cell of this.gridCells) {
        if (cell.room_id !== roomId) continue;
        if (!this.isCellOnCurrentFloor(cell)) continue;
        if (!this._cellVisibleInRange(cell, vis, gs / 2)) continue;
        ctx.rect(cell.c * gs, cell.r * gs, gs, gs);
      }
      ctx.fill();
    }
  }

  _drawRegionBinding(ctx, binding, color, alpha, vis) {
    if (!binding) return;
    if (binding.cell_keys && binding.cell_keys.length) {
      this._drawCellKeys(ctx, binding.cell_keys, color, alpha, vis);
      return;
    }
    if (binding.kind === "sub_region") {
      for (const division of this.regionDivisions) {
        if (binding.division_id && division.id !== binding.division_id) continue;
        if (division.room_id !== binding.room_id) continue;
        const sub = (division.sub_regions || []).find(s => s.id === binding.sub_region_id);
        if (sub) {
          this._drawCellKeys(ctx, sub.cell_keys, color, alpha, vis);
          return;
        }
      }
    }
    if (binding.kind !== "room" || !this.gridCells) return;
    const keys = this.gridCells
      .filter((cell) => cell.room_id === binding.room_id && this.isCellOnCurrentFloor(cell))
      .map((cell) => `${cell.c},${cell.r},${cell.room_id}`);
    this._drawCellKeys(ctx, keys, color, alpha, vis);
  }

  _drawRegionFocusBindings(ctx, vis) {
    this._drawRegionBinding(ctx, this.hoverRegionBinding, [0.37, 0.63, 1.0], 0.18, vis);
    this._drawRegionBinding(ctx, this.selectedRegionBinding, [1.0, 0.84, 0.18], 0.24, vis);
  }

  _drawDivisionLine(division, ctx, isPreview) {
    if (!this._divisionOnCurrentFloor(division)) return;
    const { line_start, line_end } = division;
    const hovered = division.id === this.hoverRegionDivisionId;
    ctx.save();
    ctx.strokeStyle = isPreview || hovered ? "#facc15" : "#ffffff";
    ctx.lineWidth = isPreview ? 0.28 : hovered ? 0.34 : 0.18;
    ctx.setLineDash(isPreview ? [0.9, 0.45] : []);
    ctx.beginPath();
    ctx.moveTo(line_start.x, line_start.y);
    ctx.lineTo(line_end.x, line_end.y);
    ctx.stroke();

    ctx.fillStyle = isPreview || hovered ? "#facc15" : "#ffffff";
    for (const p of [line_start, line_end]) {
      ctx.beginPath();
      ctx.arc(p.x, p.y, isPreview ? 0.24 : hovered ? 0.22 : 0.16, 0, Math.PI * 2);
      ctx.fill();
    }
    ctx.restore();
  }

  _drawDivisionLines(ctx, includePreview) {
    for (const division of this.regionDivisions) {
      this._drawDivisionLine(division, ctx, false);
    }
    if (includePreview && this.regionPreview) {
      this._drawDivisionLine(this.regionPreview, ctx, true);
    }
  }

  _drawTopologyBinding(ctx, vis) {
    const binding = this.topologyBinding;
    if (!binding || !this.gridCells) return;

    if (binding.kind === "sub_region") {
      for (const division of this.regionDivisions) {
        if (binding.division_id && division.id !== binding.division_id) continue;
        if (division.room_id !== binding.room_id) continue;
        const sub = (division.sub_regions || []).find(s => s.id === binding.sub_region_id);
        if (sub) {
          this._drawCellKeys(ctx, sub.cell_keys, [0.23, 0.51, 0.96], 0.32, vis);
          return;
        }
      }
    }

    if (binding.kind !== "room") return;
    const gs = this.gridSize;
    ctx.fillStyle = "rgba(59, 130, 246, 0.2)";
    ctx.beginPath();
    for (const cell of this.gridCells) {
      if (cell.room_id !== binding.room_id) continue;
      if (!this.isCellOnCurrentFloor(cell)) continue;
      if (!this._cellVisibleInRange(cell, vis, gs / 2)) continue;
      ctx.rect(cell.c * gs, cell.r * gs, gs, gs);
    }
    ctx.fill();
  }

  _topologyColor(type) {
    if (type === "exit") return "#22c55e";
    if (type === "transition") return "#f97316";
    return "#3b82f6";
  }

  _hexToRgba(hex, alpha) {
    const value = String(hex || "").replace("#", "");
    if (value.length !== 6) return hex;
    const r = parseInt(value.slice(0, 2), 16);
    const g = parseInt(value.slice(2, 4), 16);
    const b = parseInt(value.slice(4, 6), 16);
    return `rgba(${r}, ${g}, ${b}, ${alpha})`;
  }

  _nodeCellKeys(node) {
    const keys = [];
    const seen = new Set();
    const pushKeys = (items) => {
      for (const key of items || []) {
        if (key === null || key === undefined) continue;
        const text = String(key);
        if (seen.has(text)) continue;
        seen.add(text);
        keys.push(text);
      }
    };
    const pushRoomCells = (roomId) => {
      if (!Number.isFinite(Number(roomId))) return;
      for (const cell of this.gridCells || []) {
        if (Number(cell.room_id) === Number(roomId)) pushKeys([`${cell.c},${cell.r},${cell.room_id}`]);
      }
    };
    const binding = node?.binding || {};
    pushKeys(binding.cell_keys);
    for (const values of Object.values(binding.cell_keys_by_region || {})) pushKeys(values);
    for (const values of Object.values(binding.connector_cell_overrides || {})) pushKeys(values);
    if (!keys.length) {
      pushRoomCells(binding.room_id);
      for (const roomKey of ["from_room", "to_room"]) {
        pushRoomCells(binding[roomKey]);
      }
    }
    return keys;
  }

  _averageZForCellKeys(keys) {
    let sum = 0;
    let count = 0;
    for (const key of keys || []) {
      for (const cell of this._cellsForKey(key)) {
        if (!cell || !Number.isFinite(Number(cell.z))) continue;
        sum += Number(cell.z);
        count += 1;
      }
    }
    return count ? sum / count : null;
  }

  _nodeRoomIds(node) {
    const binding = node?.binding || {};
    const roomIds = new Set();
    for (const key of ["room_id", "from_room", "to_room"]) {
      const value = Number(binding[key]);
      if (Number.isFinite(value)) roomIds.add(value);
    }
    return roomIds;
  }

  _cellsForCellKeys(keys) {
    const cells = [];
    for (const key of keys || []) {
      const matches = this.gridCellsByKey.get(String(key));
      if (matches?.length) cells.push(...matches);
    }
    return cells;
  }

  _nodePositionCells(node) {
    const x = Number(node?.x);
    const y = Number(node?.y);
    const gridSize = Number(this.gridSize);
    if (!this.gridCellsByCoord.size || !Number.isFinite(x) || !Number.isFinite(y)) return [];
    if (!Number.isFinite(gridSize) || gridSize <= 0) return [];

    const c0 = Math.floor(x / gridSize);
    const r0 = Math.floor(y / gridSize);
    const half = gridSize / 2 + 1e-9;
    const roomIds = this._nodeRoomIds(node);
    const candidates = [];
    for (let dc = -1; dc <= 1; dc += 1) {
      for (let dr = -1; dr <= 1; dr += 1) {
        const cells = this.gridCellsByCoord.get(`${c0 + dc},${r0 + dr}`) || [];
        for (const cell of cells) {
          if (roomIds.size && !roomIds.has(Number(cell.room_id))) continue;
          if (Math.abs(Number(cell.cx) - x) > half || Math.abs(Number(cell.cy) - y) > half) continue;
          const dx = Number(cell.cx) - x;
          const dy = Number(cell.cy) - y;
          candidates.push({ cell, d2: dx * dx + dy * dy });
        }
      }
    }
    candidates.sort((a, b) => a.d2 - b.d2);
    return candidates.map((item) => item.cell);
  }

  _nodeCellsFloorState(cells) {
    if (!cells.length) return null;
    return cells.some((cell) => this.isCellOnCurrentFloor(cell)) ? "current" : "hidden";
  }

  _topologyNodeFloorState(node) {
    const positionState = this._nodeCellsFloorState(this._nodePositionCells(node));
    if (positionState === "current") return positionState;

    const bindingState = this._nodeCellsFloorState(this._cellsForCellKeys(this._nodeCellKeys(node)));
    if (bindingState === "current") return bindingState;
    if (positionState) return positionState;
    if (bindingState) return bindingState;

    const z = this._averageZForCellKeys(this._nodeCellKeys(node));
    if (z === null) return "hidden";
    return this.isZOnCurrentFloor(z) ? "current" : "hidden";
  }

  isTopologyNodeOnCurrentFloor(node) {
    return this._topologyNodeFloorState(node) === "current";
  }

  _topologyEdgeFloorState(edge) {
    const keys = edge?.cell_keys || [];
    if (edge?.routing === "direct" || !keys.length) {
      const fromNode = this.topologyNodes.find((node) => node.id === edge?.from_node_id);
      const toNode = this.topologyNodes.find((node) => node.id === edge?.to_node_id);
      if (
        (fromNode && this._topologyNodeFloorState(fromNode) === "current") ||
        (toNode && this._topologyNodeFloorState(toNode) === "current")
      ) {
        return "current";
      }
      return "hidden";
    }
    let hasCurrent = false;
    let hasOther = false;
    for (const key of keys) {
      for (const cell of this._cellsForKey(key)) {
        if (this.isCellOnCurrentFloor(cell)) hasCurrent = true;
        else hasOther = true;
      }
    }
    if (hasCurrent) return "current";
    if (hasOther) return this.showAllFloors ? "other" : "hidden";
    return "current";
  }

  _orderedTopologyNodes() {
    return this.topologyNodes
      .slice()
      .sort((a, b) => Number(Boolean(b.auto)) - Number(Boolean(a.auto)));
  }

  _orderedSourceNodes() {
    const priority = { other: 0, transition: 1, exit: 2 };
    return this.sourceNodes
      .slice()
      .sort((a, b) => (priority[a.type] || 0) - (priority[b.type] || 0));
  }

  _sourceNodeFloorState(node) {
    const z = Number(node?.z);
    if (!Number.isFinite(z)) return "current";
    if (this.isZOnCurrentFloor(z)) return "current";
    return this.showAllFloors ? "other" : "hidden";
  }

  _drawNodeMarker(ctx, finalScale, node, floorState, selected = false, hovered = false) {
    const x = Number(node?.x);
    const y = Number(node?.y);
    if (!Number.isFinite(x) || !Number.isFinite(y)) return;

    const radius = 7 / finalScale;
    const halo = 11 / finalScale;
    const alpha = floorState === "current" ? 1 : 0.38;
    ctx.beginPath();
    ctx.arc(x, y, hovered ? halo * 1.18 : halo, 0, Math.PI * 2);
    ctx.fillStyle = hovered
      ? `rgba(255, 255, 255, ${0.46 * alpha})`
      : selected ? `rgba(255, 255, 255, ${0.3 * alpha})` : `rgba(0, 0, 0, ${0.24 * alpha})`;
    ctx.fill();

    ctx.beginPath();
    ctx.arc(x, y, hovered ? radius * 1.1 : radius, 0, Math.PI * 2);
    ctx.fillStyle = floorState === "current"
      ? this._topologyColor(node.type)
      : this._hexToRgba(this._topologyColor(node.type), alpha);
    ctx.fill();

    ctx.lineWidth = (hovered ? 3.4 : selected ? 3 : 1.5) / finalScale;
    ctx.strokeStyle = hovered || selected
      ? `rgba(255, 255, 255, ${alpha})`
      : `rgba(255, 255, 255, ${0.8 * alpha})`;
    ctx.stroke();
  }

  _drawSourceNodes(ctx, finalScale) {
    for (const node of this._orderedSourceNodes()) {
      const floorState = this._sourceNodeFloorState(node);
      if (floorState === "hidden") continue;
      this._drawNodeMarker(ctx, finalScale, node, floorState);
    }
  }

  _drawTopologyNodes(ctx, finalScale) {
    const nodes = this._orderedTopologyNodes();

    for (const node of nodes) {
      const floorState = this._topologyNodeFloorState(node);
      if (floorState === "hidden") continue;
      const selected = node.id === this.selectedTopologyNodeId;
      const hovered = node.id === this.hoverTopologyNodeId;
      this._drawNodeMarker(ctx, finalScale, node, floorState, selected, hovered);
    }
  }

  _drawTopologyEdges(ctx, finalScale) {
    if (this.showAllFloors) {
      for (const edge of this.topologyEdges) {
        if (this._topologyEdgeFloorState(edge) === "other") this._drawTopologyEdge(edge, ctx, finalScale, false);
      }
    }
    for (const edge of this.topologyEdges) {
      if (this._topologyEdgeFloorState(edge) === "current") this._drawTopologyEdge(edge, ctx, finalScale, false);
    }
  }

  _drawTopologyConnectors(ctx, finalScale, vis) {
    const gs = this.gridSize;
    for (const connector of this.topologyConnectors) {
      if (connector.role === "internal" || connector.node_type === "other") continue;
      const alpha = connector.node_type === "shared" ? 0.42 : 0.28;
      this._drawCellKeys(ctx, connector.cell_keys || [], [0.06, 0.73, 0.45], alpha, vis);
    }

    ctx.save();
    ctx.lineWidth = 2 / finalScale;
    ctx.strokeStyle = "rgba(236, 253, 245, 0.95)";
    ctx.fillStyle = "rgba(6, 95, 70, 0.55)";
    for (const connector of this.topologyConnectors) {
      if (connector.role === "internal" || connector.node_type === "other") continue;
      const cell = this._currentFloorCellForKey(connector.anchor_cell_key);
      if (!cell) continue;
      if (cell.cx + gs / 2 < vis.minX || cell.cx - gs / 2 > vis.maxX ||
          cell.cy + gs / 2 < vis.minY || cell.cy - gs / 2 > vis.maxY) continue;
      ctx.strokeRect(cell.c * gs, cell.r * gs, gs, gs);
      ctx.beginPath();
      ctx.arc(cell.cx, cell.cy, Math.min(gs * 0.18, 4 / finalScale), 0, Math.PI * 2);
      ctx.fill();
    }
    ctx.restore();
  }

  _drawTopologyEdge(edge, ctx, finalScale, isPreview) {
    const points = edge.points || [];
    if (points.length < 2) return;
    const floorState = isPreview ? "current" : this._topologyEdgeFloorState(edge);
    if (floorState === "hidden") return;
    const alpha = floorState === "current" ? 1 : 0.36;

    ctx.save();
    ctx.beginPath();
    ctx.moveTo(points[0].x, points[0].y);
    for (const point of points.slice(1)) {
      ctx.lineTo(point.x, point.y);
    }
    const hovered = edge.id === this.hoverTopologyEdgeId;
    const selected = edge.id === this.selectedTopologyEdgeId;
    const direct = edge.routing === "direct";
    ctx.lineWidth = (isPreview ? 3 : hovered ? 3.6 : selected ? 3.2 : 2) / finalScale;
    ctx.strokeStyle = isPreview
      ? "rgba(250, 204, 21, 0.95)"
      : hovered || selected ? `rgba(255, 255, 255, ${0.98 * alpha})`
      : direct ? `rgba(250, 204, 21, ${0.92 * alpha})`
      : `rgba(191, 219, 254, ${0.88 * alpha})`;
    ctx.setLineDash(
      isPreview ? [8 / finalScale, 5 / finalScale] :
      direct ? [3 / finalScale, 6 / finalScale] :
      [10 / finalScale, 7 / finalScale]
    );
    ctx.lineCap = "round";
    ctx.lineJoin = "round";
    ctx.stroke();
    ctx.restore();
  }

  _drawTopologyPreviewPoint(ctx, finalScale) {
    const point = this.topologyPreviewPoint;
    const radius = 7 / finalScale;
    ctx.save();
    ctx.beginPath();
    ctx.arc(point.x, point.y, radius, 0, Math.PI * 2);
    ctx.fillStyle = "rgba(59, 130, 246, 0.36)";
    ctx.fill();
    ctx.lineWidth = 1.5 / finalScale;
    ctx.strokeStyle = "rgba(255, 255, 255, 0.86)";
    ctx.stroke();
    ctx.restore();
  }

  _drawTopologyAlignmentGuides(ctx, finalScale) {
    ctx.save();
    ctx.lineWidth = 1.6 / finalScale;
    ctx.strokeStyle = "rgba(56, 189, 248, 0.95)";
    ctx.setLineDash([7 / finalScale, 5 / finalScale]);
    ctx.lineCap = "round";
    for (const guide of this.topologyAlignmentGuides) {
      ctx.beginPath();
      ctx.moveTo(guide.x1, guide.y1);
      ctx.lineTo(guide.x2, guide.y2);
      ctx.stroke();
    }
    ctx.restore();
  }

  _drawTopologyCandidates(ctx, finalScale) {
    const radius = 8 / finalScale;
    const activeRadius = 11 / finalScale;

    for (const candidate of this.topologyCandidates) {
      const active = candidate.id === this.activeTopologyCandidateId;
      ctx.beginPath();
      ctx.arc(candidate.x, candidate.y, active ? activeRadius : radius, 0, Math.PI * 2);
      ctx.fillStyle = active ? "rgba(59, 130, 246, 0.82)" : "rgba(59, 130, 246, 0.16)";
      ctx.fill();
      ctx.lineWidth = (active ? 2.6 : 1.6) / finalScale;
      ctx.strokeStyle = active ? "#ffffff" : "rgba(191, 219, 254, 0.95)";
      ctx.stroke();

      if (active) {
        ctx.beginPath();
        ctx.arc(candidate.x, candidate.y, 3.2 / finalScale, 0, Math.PI * 2);
        ctx.fillStyle = "#ffffff";
        ctx.fill();
      }
    }
  }

  _topologyIssueColor(severity) {
    if (severity === "warning") {
      return {
        rgb: [0.96, 0.62, 0.04],
        stroke: "#f59e0b",
        fill: "rgba(245, 158, 11, 0.18)",
      };
    }
    return {
      rgb: [0.94, 0.27, 0.27],
      stroke: "#ef4444",
      fill: "rgba(239, 68, 68, 0.2)",
    };
  }

  _isActiveTopologyIssue(highlight) {
    return highlight.index === this.activeTopologyIssueIndex;
  }

  _drawTopologyIssueRegions(ctx, finalScale, vis) {
    for (const highlight of this.topologyIssueHighlights) {
      if (highlight.type !== "region") continue;
      const keys = highlight.cellKeys || [];
      if (!keys.length) continue;
      const color = this._topologyIssueColor(highlight.severity);
      const active = this._isActiveTopologyIssue(highlight);
      this._drawCellKeys(ctx, keys, color.rgb, active ? 0.34 : 0.18, vis);

      ctx.save();
      ctx.strokeStyle = color.stroke;
      ctx.lineWidth = (active ? 2.4 : 1.5) / finalScale;
      ctx.setLineDash(active ? [] : [4 / finalScale, 4 / finalScale]);
      const gs = this.gridSize;
      for (const key of keys) {
        const cell = this._currentFloorCellForKey(key);
        if (!cell) continue;
        if (!this._cellVisibleInRange(cell, vis, gs / 2)) continue;
        ctx.strokeRect(cell.c * gs, cell.r * gs, gs, gs);
      }
      ctx.restore();
    }
  }

  _drawTopologyIssueEdges(ctx, finalScale) {
    for (const highlight of this.topologyIssueHighlights) {
      if (highlight.type !== "edge") continue;
      const edge = this.topologyEdges.find((item) => item.id === highlight.edgeId);
      const points = edge?.points || [];
      if (points.length < 2) continue;
      const floorState = this._topologyEdgeFloorState(edge);
      if (floorState === "hidden") continue;
      const active = this._isActiveTopologyIssue(highlight);
      const color = this._topologyIssueColor(highlight.severity);

      ctx.save();
      ctx.beginPath();
      ctx.moveTo(points[0].x, points[0].y);
      for (const point of points.slice(1)) ctx.lineTo(point.x, point.y);
      ctx.lineWidth = (active ? 7.2 : 5.2) / finalScale;
      ctx.strokeStyle = color.stroke;
      ctx.globalAlpha = floorState === "current" ? (active ? 0.96 : 0.68) : 0.34;
      ctx.lineCap = "round";
      ctx.lineJoin = "round";
      ctx.setLineDash(active ? [] : [7 / finalScale, 5 / finalScale]);
      ctx.stroke();
      ctx.restore();
    }
  }

  _drawTopologyIssueNodes(ctx, finalScale) {
    for (const highlight of this.topologyIssueHighlights) {
      if (highlight.type !== "node") continue;
      const node = this.topologyNodes.find((item) => item.id === highlight.nodeId);
      if (!node) continue;
      const floorState = this._topologyNodeFloorState(node);
      if (floorState === "hidden") continue;
      const active = this._isActiveTopologyIssue(highlight);
      const color = this._topologyIssueColor(highlight.severity);
      const alpha = floorState === "current" ? 1 : 0.4;
      const radius = (active ? 15 : 12.5) / finalScale;

      ctx.save();
      ctx.beginPath();
      ctx.arc(node.x, node.y, radius, 0, Math.PI * 2);
      ctx.fillStyle = color.fill;
      ctx.globalAlpha = alpha;
      ctx.fill();
      ctx.lineWidth = (active ? 4 : 2.6) / finalScale;
      ctx.strokeStyle = color.stroke;
      ctx.setLineDash(active ? [] : [4 / finalScale, 3 / finalScale]);
      ctx.stroke();

      if (active) {
        ctx.beginPath();
        ctx.arc(node.x, node.y, 4.4 / finalScale, 0, Math.PI * 2);
        ctx.fillStyle = "#ffffff";
        ctx.globalAlpha = alpha;
        ctx.fill();
      }
      ctx.restore();
    }
  }

  _pointSegmentDistanceSq(point, a, b) {
    const ax = Number(a.x);
    const ay = Number(a.y);
    const bx = Number(b.x);
    const by = Number(b.y);
    const px = Number(point.x);
    const py = Number(point.y);
    const dx = bx - ax;
    const dy = by - ay;
    if (!Number.isFinite(dx) || !Number.isFinite(dy) || !Number.isFinite(px) || !Number.isFinite(py)) {
      return Infinity;
    }
    const lenSq = dx * dx + dy * dy;
    if (lenSq <= 1e-12) {
      const sx = px - ax;
      const sy = py - ay;
      return sx * sx + sy * sy;
    }
    const t = Math.max(0, Math.min(1, ((px - ax) * dx + (py - ay) * dy) / lenSq));
    const x = ax + dx * t;
    const y = ay + dy * t;
    const sx = px - x;
    const sy = py - y;
    return sx * sx + sy * sy;
  }

  hitTestTopologyEdge(world, maxPixels = 8) {
    if (!this.showTopology || !this.topologyEdges.length) return null;
    const t = this._transform();
    const maxWorld = maxPixels / t.finalScale;
    let best = null;
    let bestD2 = maxWorld * maxWorld;

    for (const edge of this.topologyEdges.slice().reverse()) {
      if (this._topologyEdgeFloorState(edge) !== "current") continue;
      const points = edge.points || [];
      if (points.length < 2) continue;
      for (let i = 0; i < points.length - 1; i += 1) {
        const d2 = this._pointSegmentDistanceSq(world, points[i], points[i + 1]);
        if (d2 <= bestD2) {
          best = edge;
          bestD2 = d2;
        }
      }
    }
    return best;
  }

  hitTestTopologyNode(world, maxPixels = 12) {
    if (!this.showTopology || !this.topologyNodes.length) return null;
    const t = this._transform();
    const maxWorld = maxPixels / t.finalScale;
    const maxD2 = maxWorld * maxWorld;
    let best = null;
    let bestD2 = maxD2;
    const nodes = this._orderedTopologyNodes().reverse();

    for (const node of nodes) {
      if (this._topologyNodeFloorState(node) !== "current") continue;
      const dx = node.x - world.x;
      const dy = node.y - world.y;
      const d2 = dx * dx + dy * dy;
      if (d2 <= bestD2) {
        best = node;
        bestD2 = d2;
      }
    }
    return best;
  }
}
