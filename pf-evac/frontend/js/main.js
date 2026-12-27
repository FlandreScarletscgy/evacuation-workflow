// main.js — 主控制器
// 串联 api / canvas / interaction，绑定侧栏控件与应用状态。
// 数据流：用户操作 → 调后端 API → 把结果交给 renderer → 触发重绘。

import {
  loadReference,
  loadFile,
  fetchGrid,
  fetchDistanceField,
  createDivision,
  deleteDivision,
  fetchAnnotations,
  exportScenarioTxt,
  exportLegacyAnnotation,
  createTopologyNode,
  moveTopologyNode,
  updateTopologyConnectorOverrides,
  deleteTopologyNode,
  previewTopologyEdge,
  createTopologyEdge,
  createManualTopologyEdge,
  compileTopology,
  deleteTopologyEdge,
} from "./api.js?v=14";
import { MapRenderer } from "./canvas.js?v=31";
import { attachInteraction } from "./interaction.js?v=8";
import {
  cellKey,
  createRoomSplitModel,
  splitFromGesture,
} from "./region-tool.js?v=5";

// ---- DOM ----
const $ = (id) => document.getElementById(id);

const els = {
  fileInput: $("file-input"),
  referenceDemoBtn: $("reference-demo-btn"),
  stats: $("stats"),
  viewPanel: $("view-panel"),
  legendPanel: $("legend-panel"),
  legendMax: $("legend-max"),
  viewNavmesh: $("view-navmesh"),
  viewGrid: $("view-grid"),
  floorRow: $("floor-row"),
  floorSelect: $("floor-select"),
  showAllFloorsRow: $("show-all-floors-row"),
  chkAllFloors: $("chk-all-floors"),
  gridSizeRow: $("grid-size-row"),
  gridSize: $("grid-size"),
  gridSizeVal: $("grid-size-val"),
  chkDistance: $("chk-distance"),
  chkRealColor: $("chk-realcolor"),
  chkEdges: $("chk-edges"),
  resetView: $("reset-view"),
  canvas: $("map-canvas"),
  canvasWrap: $("canvas-wrap"),
  hoverTip: $("hover-tip"),
  loading: $("loading"),
  loadingMsg: $("loading-msg"),
  zoomIn: $("zoom-in"),
  zoomOut: $("zoom-out"),
  statusBar: $("status-bar"),
  // 区域划分
  regionPanel: $("region-panel"),
  regionSelect: $("region-select"),
  regionActions: $("region-actions"),
  regionConfirm: $("region-confirm"),
  regionRetry: $("region-retry"),
  regionCancel: $("region-cancel"),
  chkShowRegions: $("chk-show-regions"),
  regionMetrics: $("region-metrics"),
  regionList: $("region-list"),
  // 拓扑节点
  topologyPanel: $("topology-panel"),
  topologyAddOther: $("topology-add-other"),
  topologyAddTransition: $("topology-add-transition"),
  topologyMove: $("topology-move"),
  topologyDeleteMode: $("topology-delete-mode"),
  topologyConnect: $("topology-connect"),
  topologyManualConnect: $("topology-manual-connect"),
  topologyEditConnectors: $("topology-edit-connectors"),
  topologyResetConnectors: $("topology-reset-connectors"),
  topologyCompile: $("topology-compile"),
  topologyCancel: $("topology-cancel"),
  chkShowTopology: $("chk-show-topology"),
  chkShowConnectors: $("chk-show-connectors"),
  topologySummary: $("topology-summary"),
  topologyCompileReport: $("topology-compile-report"),
  topologyList: $("topology-list"),
  topologyEdgeList: $("topology-edge-list"),
  topologyInspector: $("topology-inspector"),
  ntcaFilesPanel: $("ntca-files-panel"),
  ntcaScenarioExport: $("ntca-scenario-export"),
  legacyAnnotationExport: $("legacy-annotation-export"),
};

// ---- 应用状态 ----
const state = {
  sessionId: null,
  gridSize: 0.5,
  currentFloorIndex: 0,
  showAllFloors: false,
  // 缓存：避免切换开关时重复请求后端
  gridCache: new Map(),       // size -> {cells, size}
  distCache: new Map(),       // size -> {field, max_distance}
  pendingGridSize: 0.5,
  debounceTimer: null,
  // 区域划分
  regionMode: "idle", // idle | select | draw | preview
  selectedRoomId: null,
  selectedRegionId: null,
  selectedRegionLabel: null,
  hoverRoomId: null,
  roomSplitModel: null,
  drawingRegion: false,
  drawStartWorld: null,
  regionPreview: null,
  regionDivisions: [],
  // 拓扑节点
  topologyMode: "idle", // idle | place-node | place-transition | move-node | drag-node | delete-topology | connect-start | connect-end | manual-connect-start | manual-connect-draw | edit-connectors-select | edit-connectors
  topologyNodes: [],
  topologyEdges: [],
  topologyBinding: null,
  topologyDrag: null,
  topologyCandidates: [],
  activeTopologyCandidateId: null,
  topologyCtrlSnap: false,
  topologyAltFree: false,
  topologyPointerWorld: null,
  edgeStartNodeId: null,
  edgeStartFloorIndex: null,
  edgeHoverNodeId: null,
  edgePreview: null,
  edgePreviewRequestSeq: 0,
  manualEdgePoints: [],
  manualEdgeLastValid: true,
  connectorEditNodeId: null,
  connectorEditRegionIds: [],
  connectorEditOverrides: {},
  connectorEditSaving: false,
  transitionBoundary: null,
  topologyCompileResult: null,
  activeTopologyCompileIssueIndex: null,
};

const TOPOLOGY_DRAG_START_PIXELS = 5;

const renderer = new MapRenderer(els.canvasWrap);

// ---- 辅助 UI ----
function showLoading(msg) {
  els.loadingMsg.textContent = msg || "处理中…";
  els.loading.classList.remove("hidden");
}
function hideLoading() {
  els.loading.classList.add("hidden");
}
function setStatus(msg) {
  els.statusBar.textContent = msg;
}
function showError(msg) {
  setStatus(`错误：${msg}`);
  hideLoading();
}

function currentGrid() {
  return state.gridCache.get(state.gridSize) || null;
}

function sameGridSize(a, b) {
  return Math.abs(Number(a) - Number(b)) < 1e-9;
}

function floorLabel(floor, index) {
  if (!floor) return `楼层 ${index + 1}`;
  return floor.name || `楼层 ${index + 1}`;
}

function renderFloorControls(floors) {
  const items = floors || [];
  els.floorSelect.replaceChildren();
  items.forEach((floor, index) => {
    const opt = document.createElement("option");
    opt.value = String(index);
    opt.textContent = floorLabel(floor, index);
    els.floorSelect.appendChild(opt);
  });
  state.currentFloorIndex = 0;
  state.showAllFloors = false;
  els.floorSelect.value = "0";
  els.floorSelect.disabled = items.length <= 1;
  els.chkAllFloors.checked = false;
  els.chkAllFloors.disabled = items.length <= 1;
  els.floorRow.classList.toggle("hidden", !items.length);
  els.showAllFloorsRow.classList.toggle("hidden", !items.length);
}

function currentFloorName() {
  return floorLabel(renderer.currentFloor(), state.currentFloorIndex);
}

function currentFloorGridCells(grid = currentGrid()) {
  if (!grid || !grid.cells) return [];
  return grid.cells.filter((cell) => renderer.isCellOnCurrentFloor(cell));
}

function setCurrentFloor(index) {
  const floors = renderer.data?.floors || [];
  const nextIndex = Math.max(0, Math.min(Number(index) || 0, Math.max(floors.length - 1, 0)));
  if (state.regionMode !== "idle") resetRegionState({ clearDivisions: false });
  const keepTopologyConnection = state.topologyMode === "connect-start" || state.topologyMode === "connect-end";
  if (state.topologyMode !== "idle" && !keepTopologyConnection) resetTopologyState({ clearNodes: false });
  state.currentFloorIndex = nextIndex;
  renderer.setCurrentFloorIndex(nextIndex);
  els.floorSelect.value = String(nextIndex);
  if (state.topologyMode === "connect-end") {
    state.edgeHoverNodeId = null;
    state.edgePreview = null;
    state.edgePreviewRequestSeq += 1;
    renderer.setTopologyEdgePreview(null);
  }
  syncRegionDivisionsToRenderer();
  syncTopologyEdgesToRenderer();
  syncTopologyCompileIssueHighlights();
  updateRegionList();
  updateTopologyList();
  updateTopologyEdgeList();
  renderer.requestRender();
  if (state.topologyMode === "connect-end" && state.edgeStartNodeId) {
    setStatus(`已切换到 ${currentFloorName()}，请选择终点节点`);
  } else if (state.topologyMode === "connect-start") {
    setStatus(`已切换到 ${currentFloorName()}，请选择连线起点节点`);
  } else {
    setStatus(`已切换到 ${currentFloorName()}`);
  }
}

function currentRegionDivisions() {
  return state.regionDivisions.filter((division) =>
    sameGridSize(division.grid_size, state.gridSize)
  );
}

function syncRegionDivisionsToRenderer() {
  renderer.setRegionDivisions(currentRegionDivisions());
}

function roomRegionId(roomId) {
  return `room:${roomId}`;
}

function subRegionRegionId(divisionId, subRegionId) {
  return `sub:${divisionId}:${subRegionId}`;
}

function buildLeafRegions() {
  const grid = currentGrid();
  if (!grid) return { leaves: new Map(), cellRegion: new Map() };
  const gridCells = currentFloorGridCells(grid);
  const cellsByRoom = new Map();
  for (const cell of gridCells) {
    if (!cellsByRoom.has(cell.room_id)) cellsByRoom.set(cell.room_id, []);
    cellsByRoom.get(cell.room_id).push(cell);
  }

  const leaves = new Map();
  for (const [roomId, cells] of cellsByRoom.entries()) {
    const keys = cells.map(cellKey).sort();
    leaves.set(roomRegionId(roomId), {
      id: roomRegionId(roomId),
      kind: "room",
      room_id: roomId,
      label: `房间 ${roomId}`,
      cells,
      cell_keys: keys,
    });
  }

  for (const division of currentRegionDivisions()) {
    const parentId = division.parent_region_id || roomRegionId(division.room_id);
    const parent = leaves.get(parentId);
    if (!parent) continue;
    leaves.delete(parentId);
    const parentKeys = new Set(parent.cell_keys);
    const covered = new Set();
    for (const sub of division.sub_regions || []) {
      const regionId = subRegionRegionId(division.id, sub.id);
      const keys = (sub.cell_keys || []).filter((key) => parentKeys.has(key)).sort();
      if (!keys.length) continue;
      for (const key of keys) covered.add(key);
      const keySet = new Set(keys);
      leaves.set(regionId, {
        id: regionId,
        kind: "sub_region",
        room_id: division.room_id,
        division_id: division.id,
        sub_region_id: sub.id,
        label: `${parent.label} · ${sub.label}`,
        color: sub.color,
        cells: gridCells.filter((cell) => keySet.has(cellKey(cell))),
        cell_keys: keys,
      });
    }
    const uncovered = parent.cell_keys.filter((key) => !covered.has(key));
    if (uncovered.length) {
      const keySet = new Set(uncovered);
      leaves.set(`${parentId}:unassigned:${division.id.slice(0, 8)}`, {
        ...parent,
        id: `${parentId}:unassigned:${division.id.slice(0, 8)}`,
        kind: "remainder",
        label: `${parent.label} · 未覆盖`,
        cells: gridCells.filter((cell) => keySet.has(cellKey(cell))),
        cell_keys: uncovered,
      });
    }
  }

  const cellRegion = new Map();
  for (const leaf of leaves.values()) {
    for (const key of leaf.cell_keys) cellRegion.set(key, leaf.id);
  }
  return { leaves, cellRegion };
}

function bindingForLeafRegion(leaf) {
  if (!leaf) return null;
  if (leaf.kind === "room") {
    return {
      kind: "room",
      room_id: leaf.room_id,
      region_id: leaf.id,
      label: leaf.label,
      cell_keys: leaf.cell_keys,
    };
  }
  return {
    kind: "sub_region",
    room_id: leaf.room_id,
    division_id: leaf.division_id,
    sub_region_id: leaf.sub_region_id,
    region_id: leaf.id,
    label: leaf.label,
    cell_keys: leaf.cell_keys,
  };
}

function leafRegionAtWorld(world) {
  const grid = currentGrid();
  if (!grid || !world) return null;
  const cell = cellAtWorld(grid, world.x, world.y);
  if (!cell) return null;
  const { leaves, cellRegion } = buildLeafRegions();
  return leaves.get(cellRegion.get(cellKey(cell))) || null;
}

function leafRegionForBinding(binding) {
  if (!binding) return null;
  const { leaves } = buildLeafRegions();
  if (binding.region_id && leaves.has(binding.region_id)) return leaves.get(binding.region_id);
  if (binding.kind === "room") return leaves.get(roomRegionId(binding.room_id)) || null;
  if (binding.kind === "sub_region" && binding.division_id && binding.sub_region_id) {
    return leaves.get(subRegionRegionId(binding.division_id, binding.sub_region_id)) || null;
  }
  return null;
}

function currentTopologyEdges() {
  return state.topologyEdges.filter((edge) => sameGridSize(edge.grid_size, state.gridSize));
}

function syncTopologyEdgesToRenderer() {
  renderer.setTopologyEdges(currentTopologyEdges());
}

function visibleTopologyConnectors(connectors) {
  return (connectors || []).filter((connector) =>
    connector && connector.role !== "internal" && connector.node_type !== "other"
  );
}

function clearTopologyCompileReport() {
  state.topologyCompileResult = null;
  state.activeTopologyCompileIssueIndex = null;
  renderer.setTopologyIssueHighlights([], null);
  renderer.setTopologyConnectors([]);
  if (!els.topologyCompileReport) return;
  els.topologyCompileReport.replaceChildren();
  els.topologyCompileReport.classList.add("hidden");
}

function markTopologyCompileReportStale() {
  state.topologyCompileResult = null;
  state.activeTopologyCompileIssueIndex = null;
  renderer.setTopologyIssueHighlights([], null);
  if (!els.topologyCompileReport) return;
  els.topologyCompileReport.replaceChildren();
  els.topologyCompileReport.classList.add("hidden");
}

function renderStats(stats, floors) {
  const rows = [
    ["楼层", stats.floors],
    ["顶点", stats.verts],
    ["房间/节点", stats.nodes],
    ["边", stats.edges],
    ["导航三角", stats.navmesh],
    ["门", stats.doors],
    ["人员", stats.occupants],
    ["房间配色", stats.node_colors],
  ];
  els.stats.innerHTML = rows
    .map(([k, v]) => `<div><span>${k}</span><b>${v}</b></div>`)
    .join("");
  els.stats.classList.remove("hidden");
}

// ---- 数据加载 ----
async function handleLoad(loader, label) {
  showLoading(`正在加载${label}…`);
  try {
    const data = await loader();
    state.sessionId = data.session_id;
    state.gridCache.clear();
    state.distCache.clear();
    clearTopologyCompileReport();
    resetRegionState({ clearDivisions: true });
    resetTopologyState({ clearNodes: true });
    renderer.setData(data);
    renderFloorControls(data.floors);
    renderer.setCurrentFloorIndex(0, { resetView: false });
    renderer.setShowAllFloors(false);
    await loadSavedAnnotations();
    els.ntcaFilesPanel.classList.toggle(
      "hidden",
      !String(data.map_name || "").toLowerCase().endsWith(".txt")
    );
    renderStats(data.stats, data.floors);
    els.viewPanel.classList.remove("hidden");
    renderer.requestRender();
    setStatus(
      `已加载：${data.stats.navmesh} 个导航三角 · ${data.stats.doors} 扇门 · ${data.stats.occupants} 名人员`
    );
  } catch (err) {
    showError(err.message);
    return;
  }
  hideLoading();
  // 若当前已处于网格视图，需要立即算网格
  if (renderer.showGrid) await ensureGrid();
}

async function loadSavedAnnotations() {
  if (!state.sessionId) return;
  const annotations = await fetchAnnotations(state.sessionId, state.gridSize);
  state.regionDivisions = annotations.regions || [];
  syncRegionDivisionsToRenderer();
  updateRegionList();

  state.topologyNodes = annotations.topology_nodes || [];
  renderer.setTopologyNodes(state.topologyNodes);
  state.topologyEdges = annotations.topology_edges || [];
  syncTopologyEdgesToRenderer();
  updateTopologyList();
  updateTopologyEdgeList();
}

async function handleScenarioTxtExport() {
  if (!state.sessionId) return;
  showLoading("正在生成包含标注的 TXT…");
  try {
    const { blob, filename } = await exportScenarioTxt(state.sessionId, state.gridSize);
    downloadBlob(blob, filename);
    setStatus(`已导出可直接仿真的 TXT：${filename}`);
  } catch (err) {
    showError(err.message);
  } finally {
    hideLoading();
  }
}

async function handleLegacyAnnotationExport() {
  if (!state.sessionId) return;
  try {
    const { blob, filename } = await exportLegacyAnnotation(state.sessionId);
    downloadBlob(blob, filename);
    setStatus(`已导出旧版兼容标注：${filename}`);
  } catch (err) {
    showError(err.message);
  }
}

// ---- 转格子 / 距离场（带缓存）----
async function ensureGrid() {
  const size = state.gridSize;
  if (!state.gridCache.has(size)) {
    showLoading(`正在转格子 (${size}m)…`);
    try {
      const g = await fetchGrid(state.sessionId, size);
      state.gridCache.set(size, g);
      setStatus(`转格子完成：${g.count} 个单元 (${size}m)`);
    } catch (err) {
      showError(err.message);
      return false;
    }
    hideLoading();
  }
  const g = state.gridCache.get(size);
  renderer.setGrid(g.cells, g.grid_size);
  return true;
}

async function ensureDistance() {
  const size = state.gridSize;
  if (!state.distCache.has(size)) {
    showLoading(`正在计算距离场 (${size}m)…`);
    try {
      const d = await fetchDistanceField(state.sessionId, size);
      state.distCache.set(size, d);
      setStatus(
        `距离场完成：最大 ${d.max_distance.toFixed(1)}m · 可达 ${d.reachable} 单元`
      );
    } catch (err) {
      showError(err.message);
      return false;
    }
    hideLoading();
  }
  const d = state.distCache.get(size);
  renderer.setDistanceField(d.field, d.max_distance);
  els.legendMax.textContent = `${d.max_distance.toFixed(0)}m`;
  return true;
}

// ---- 视图切换 ----
async function switchToGrid() {
  if (!state.sessionId) return;
  renderer.showGrid = true;
  els.viewGrid.classList.add("active");
  els.viewNavmesh.classList.remove("active");
  els.gridSizeRow.classList.remove("hidden");
  const ok = await ensureGrid();
  if (ok && renderer.showDistance) await ensureDistance();
  if (ok) {
    els.regionPanel.classList.remove("hidden");
    els.topologyPanel.classList.remove("hidden");
    renderer.setShowRegions(els.chkShowRegions.checked);
    renderer.setShowTopology(els.chkShowTopology.checked);
    renderer.setShowTopologyConnectors(els.chkShowConnectors.checked);
  }
  renderer.requestRender();
}

function switchToNavmesh() {
  renderer.showGrid = false;
  els.viewNavmesh.classList.add("active");
  els.viewGrid.classList.remove("active");
  els.gridSizeRow.classList.add("hidden");
  els.legendPanel.classList.add("hidden");
  els.regionPanel.classList.add("hidden");
  els.topologyPanel.classList.add("hidden");
  resetRegionState({ clearDivisions: false });
  resetTopologyState({ clearNodes: false });
  renderer.requestRender();
}

// ---- 网格尺寸滑块（防抖 300ms，与原版一致）----
function onGridSizeInput() {
  const v = parseFloat(els.gridSize.value);
  els.gridSizeVal.textContent = v.toFixed(1);
  state.pendingGridSize = v;
  clearTimeout(state.debounceTimer);
  state.debounceTimer = setTimeout(async () => {
    state.gridSize = state.pendingGridSize;
    clearTopologyCompileReport();
    resetRegionState({ clearDivisions: false });
    resetTopologyState({ clearNodes: false });
    if (renderer.showGrid) {
      const ok = await ensureGrid();
      if (ok && renderer.showDistance) await ensureDistance();
      if (ok) await loadSavedAnnotations();
      else {
        syncRegionDivisionsToRenderer();
        syncTopologyEdgesToRenderer();
      }
      updateTopologyList();
      updateTopologyEdgeList();
      renderer.requestRender();
    }
  }, 300);
}

// ---- 距离场开关 ----
async function onToggleDistance() {
  renderer.showDistance = els.chkDistance.checked;
  if (renderer.showDistance) {
    els.legendPanel.classList.remove("hidden");
    if (!renderer.showGrid) await switchToGrid();
    else await ensureDistance();
  } else {
    els.legendPanel.classList.add("hidden");
  }
  renderer.requestRender();
}

// ---- 悬停提示：报告世界坐标与房间 ----
function onHover(world, clientX, clientY) {
  if (!renderer.data) return;
  els.hoverTip.classList.remove("hidden");
  els.hoverTip.style.left = `${clientX + 12}px`;
  els.hoverTip.style.top = `${clientY + 12}px`;
  els.hoverTip.textContent = `x=${world.x.toFixed(1)}  y=${world.y.toFixed(1)}`;
}
function onHoverLeave() {
  els.hoverTip.classList.add("hidden");
}

function downloadBlob(blob, filename) {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  URL.revokeObjectURL(url);
}

// ---- 绑定事件 ----
function bindEvents() {
  els.referenceDemoBtn.addEventListener("click", () => handleLoad(loadReference, "参考地图"));

  els.fileInput.addEventListener("change", (e) => {
    const file = e.target.files && e.target.files[0];
    if (file) handleLoad(() => loadFile(file), file.name);
    els.fileInput.value = ""; // 允许重复上传同名文件
  });
  els.ntcaScenarioExport.addEventListener("click", handleScenarioTxtExport);
  els.legacyAnnotationExport.addEventListener("click", handleLegacyAnnotationExport);

  els.viewNavmesh.addEventListener("click", switchToNavmesh);
  els.viewGrid.addEventListener("click", switchToGrid);
  els.floorSelect.addEventListener("change", () => {
    setCurrentFloor(parseInt(els.floorSelect.value, 10));
  });
  els.chkAllFloors.addEventListener("change", () => {
    state.showAllFloors = els.chkAllFloors.checked;
    renderer.setShowAllFloors(state.showAllFloors);
    renderer.requestRender();
    setStatus(state.showAllFloors ? "已开启叠层显示所有楼层" : `仅显示 ${currentFloorName()}`);
  });
  els.gridSize.addEventListener("input", onGridSizeInput);
  els.chkDistance.addEventListener("change", onToggleDistance);

  els.chkRealColor.addEventListener("change", () => {
    renderer.useRealColor = els.chkRealColor.checked;
    renderer.requestRender();
  });
  els.chkEdges.addEventListener("change", () => {
    renderer.showEdges = els.chkEdges.checked;
    renderer.requestRender();
  });
  els.resetView.addEventListener("click", () => {
    renderer.resetView();
    renderer.requestRender();
  });

  attachInteraction(els.canvasWrap, renderer, {
    zoomInBtn: els.zoomIn,
    zoomOutBtn: els.zoomOut,
    onHover,
    onHoverLeave,
    canPan: () =>
      state.regionMode === "idle" &&
      (state.topologyMode === "idle" || state.topologyMode === "move-node"),
  });

  // 窗口缩放重绘
  window.addEventListener("resize", () => renderer.requestRender());
  window.addEventListener("keydown", onTopologyKeyChange);
  window.addEventListener("keyup", onTopologyKeyChange);
  window.addEventListener("blur", () => {
    if (!state.topologyCtrlSnap && !state.topologyAltFree) return;
    state.topologyCtrlSnap = false;
    state.topologyAltFree = false;
    if (state.topologyMode === "place-node") updateTopologySnapDisplay(null);
  });

  // 区域划分
  els.regionSelect.addEventListener("click", startRegionSelection);
  els.regionConfirm.addEventListener("click", confirmRegionSplit);
  els.regionRetry.addEventListener("click", retryRegionSplit);
  els.regionCancel.addEventListener("click", () => resetRegionState({ clearDivisions: false }));
  els.chkShowRegions.addEventListener("change", () => {
    renderer.setShowRegions(els.chkShowRegions.checked);
    renderer.requestRender();
  });

  // 拓扑节点
  els.topologyAddOther.addEventListener("click", startTopologyNodePlacement);
  els.topologyAddTransition.addEventListener("click", startTopologyTransitionPlacement);
  els.topologyMove.addEventListener("click", startTopologyNodeMove);
  els.topologyDeleteMode.addEventListener("click", startTopologyDeleteMode);
  els.topologyConnect.addEventListener("click", startTopologyEdgeConnection);
  els.topologyManualConnect.addEventListener("click", startManualTopologyEdgeConnection);
  els.topologyEditConnectors.addEventListener("click", startTopologyConnectorEditing);
  els.topologyResetConnectors.addEventListener("click", resetTopologyConnectorOverrides);
  els.topologyCompile.addEventListener("click", runTopologyCompile);
  els.topologyCancel.addEventListener("click", () => resetTopologyState({ clearNodes: false }));
  els.chkShowTopology.addEventListener("change", () => {
    renderer.setShowTopology(els.chkShowTopology.checked);
    renderer.requestRender();
  });
  els.chkShowConnectors.addEventListener("change", () => {
    renderer.setShowTopologyConnectors(els.chkShowConnectors.checked);
    renderer.requestRender();
  });

  renderer.canvas.addEventListener("mousemove", onRegionMouseMove, true);
  renderer.canvas.addEventListener("mousedown", onRegionMouseDown, true);
  window.addEventListener("mouseup", onRegionMouseUp, true);
  renderer.canvas.addEventListener("click", onRegionClick, true);
  renderer.canvas.addEventListener("mousemove", onTopologyMouseMove, true);
  renderer.canvas.addEventListener("mousedown", onTopologyMouseDown, true);
  window.addEventListener("mouseup", onTopologyMouseUp, true);
  renderer.canvas.addEventListener("click", onTopologyClick, true);
}

// ---- 区域划分 ----

function setRegionMode(mode) {
  state.regionMode = mode;
  renderer.canvas.style.cursor =
    mode === "select" ? "pointer" :
    mode === "draw" ? "crosshair" :
    "grab";
  updateRegionControls();
}

function resetRegionState({ clearDivisions }) {
  state.regionMode = "idle";
  state.selectedRoomId = null;
  state.selectedRegionId = null;
  state.selectedRegionLabel = null;
  state.hoverRoomId = null;
  state.roomSplitModel = null;
  state.drawingRegion = false;
  state.drawStartWorld = null;
  state.regionPreview = null;
  if (clearDivisions) {
    state.regionDivisions = [];
    updateRegionList();
  }
  renderer.setSelectedRoom(null);
  renderer.setRegionHover(null);
  renderer.setSelectedRegionBinding(null);
  renderer.setRegionHoverBinding(null);
  renderer.setRegionPreview(null);
  syncRegionDivisionsToRenderer();
  renderer.setHoverRegionDivision(null);
  renderer.canvas.style.cursor = "grab";
  els.regionMetrics.classList.add("hidden");
  updateRegionControls();
  renderer.requestRender();
}

function updateRegionControls() {
  const hasPreview = state.regionMode === "preview" && state.regionPreview;
  els.regionActions.classList.toggle("hidden", !hasPreview);
  els.regionSelect.disabled = state.regionMode !== "idle";
  if (state.regionMode === "idle") els.regionSelect.textContent = "选择房间";
  else if (state.regionMode === "select") els.regionSelect.textContent = "选择中";
  else if (state.regionMode === "draw") els.regionSelect.textContent = `房间 ${state.selectedRoomId}`;
  else els.regionSelect.textContent = "预览中";
}

function worldFromEvent(e) {
  const rect = renderer.canvas.getBoundingClientRect();
  return renderer.screenToWorld(e.clientX - rect.left, e.clientY - rect.top);
}

async function startRegionSelection() {
  if (!state.sessionId) return;
  if (!renderer.showGrid) await switchToGrid();
  const ok = await ensureGrid();
  if (!ok) return;

  resetTopologyState({ clearNodes: false });
  resetRegionState({ clearDivisions: false });
  setRegionMode("select");
  setStatus("选择要切分的区域");
}

function onRegionClick(e) {
  if (state.topologyMode !== "idle") return;
  if (state.regionMode !== "select") return;
  e.preventDefault();
  e.stopPropagation();

  const world = worldFromEvent(e);
  const leaf = leafRegionAtWorld(world);
  if (!leaf) {
    setStatus("未命中可切分区域");
    return;
  }

  const grid = currentGrid();
  const model = createRoomSplitModel(
    currentFloorGridCells(grid),
    grid.grid_size,
    leaf.room_id,
    leaf.cells,
    leaf.id,
    leaf.label
  );
  if (!model || (!model.candidates.vertical.length && !model.candidates.horizontal.length)) {
    setStatus(`${leaf.label} 没有可用切分线`);
    return;
  }

  state.selectedRoomId = leaf.room_id;
  state.selectedRegionId = leaf.id;
  state.selectedRegionLabel = leaf.label;
  state.roomSplitModel = model;
  renderer.setSelectedRoom(null);
  renderer.setSelectedRegionBinding(bindingForLeafRegion(leaf));
  renderer.setRegionHover(null);
  renderer.setRegionHoverBinding(null);
  setRegionMode("draw");
  setStatus(`${leaf.label} 已选中`);
  renderer.requestRender();
}

function onRegionMouseMove(e) {
  if (state.topologyMode !== "idle") return;
  if (state.regionMode === "idle" || !renderer.showGrid) return;
  const grid = currentGrid();
  if (!grid) return;
  const world = worldFromEvent(e);

  if (state.regionMode === "select") {
    const leaf = leafRegionAtWorld(world);
    state.hoverRoomId = leaf ? leaf.room_id : null;
    renderer.setRegionHover(null);
    renderer.setRegionHoverBinding(bindingForLeafRegion(leaf));
    renderer.requestRender();
    return;
  }

  if (state.regionMode === "draw" && state.drawingRegion) {
    e.preventDefault();
    e.stopPropagation();
    const preview = splitFromGesture(state.roomSplitModel, state.drawStartWorld, world);
    state.regionPreview = preview;
    renderer.setRegionPreview(preview);
    if (preview) updateRegionMetrics(preview);
    else els.regionMetrics.classList.add("hidden");
    renderer.requestRender();
  }
}

function onRegionMouseDown(e) {
  if (state.topologyMode !== "idle") return;
  if (state.regionMode !== "draw") return;
  e.preventDefault();
  e.stopPropagation();

  const world = worldFromEvent(e);
  const leaf = leafRegionAtWorld(world);
  if (!leaf || leaf.id !== state.selectedRegionId) {
    setStatus("起点不在选中区域内");
    return;
  }

  state.drawingRegion = true;
  state.drawStartWorld = world;
  state.regionPreview = null;
  renderer.setRegionPreview(null);
}

function onRegionMouseUp(e) {
  if (state.topologyMode !== "idle") return;
  if (!state.drawingRegion) return;
  e.preventDefault();
  e.stopPropagation();

  state.drawingRegion = false;
  if (state.regionPreview) {
    setRegionMode("preview");
    updateRegionMetrics(state.regionPreview);
    const a = state.regionPreview.sub_regions[0].cell_count;
    const b = state.regionPreview.sub_regions[1].cell_count;
    setStatus(`预览：A ${a} 格 / B ${b} 格`);
  } else {
    setStatus("未形成有效切分线");
  }
}

function updateRegionMetrics(split) {
  const [a, b] = split.sub_regions;
  const total = a.cell_count + b.cell_count;
  const pa = total ? Math.round((a.cell_count / total) * 100) : 0;
  const pb = total ? 100 - pa : 0;
  const axisText = split.axis === "vertical" ? "纵向" : "横向";
  els.regionMetrics.innerHTML = [
    `<div class="metric-row"><span>区域</span><b>${split.parent_label || `房间 ${split.room_id}`}</b></div>`,
    `<div class="metric-row"><span>方向</span><b>${axisText}</b></div>`,
    `<div class="metric-row"><span>A 区</span><b>${a.cell_count} 格 · ${pa}%</b></div>`,
    `<div class="metric-row"><span>B 区</span><b>${b.cell_count} 格 · ${pb}%</b></div>`,
  ].join("");
  els.regionMetrics.classList.remove("hidden");
}

function retryRegionSplit() {
  state.regionPreview = null;
  state.drawingRegion = false;
  state.drawStartWorld = null;
  renderer.setRegionPreview(null);
  els.regionMetrics.classList.add("hidden");
  setRegionMode("draw");
  setStatus(`${state.selectedRegionLabel || `房间 ${state.selectedRoomId}`} 已选中`);
  renderer.requestRender();
}

async function confirmRegionSplit() {
  if (!state.sessionId || !state.regionPreview) return;
  const preview = state.regionPreview;
  showLoading("正在保存切分...");
  try {
    const result = await createDivision(state.sessionId, {
      grid_size: state.gridSize,
      room_id: preview.room_id,
      axis: preview.axis,
      position: preview.position,
      parent_region_id: preview.parent_region_id,
      target_cell_keys: preview.target_cell_keys,
    });
    upsertDivision(result.division);
    await refreshTopologyNodes();
    clearTopologyCompileReport();
    resetRegionState({ clearDivisions: false });
    setStatus(`已保存 ${preview.parent_label || `房间 ${result.division.room_id}`} 的切分，并自动添加过渡节点`);
  } catch (err) {
    showError(err.message);
    return;
  }
  hideLoading();
}

function upsertDivision(division) {
  state.regionDivisions = state.regionDivisions.filter(
    d => d.id !== division.id
  );
  state.regionDivisions.push(division);
  syncRegionDivisionsToRenderer();
  updateRegionList();
  renderer.requestRender();
}

function updateRegionList() {
  if (!els.regionList) return;
  const visibleDivisions = currentRegionDivisions();
  if (!visibleDivisions.length) {
    els.regionList.innerHTML = state.regionDivisions.length
      ? '<div class="empty-hint">当前网格暂无切分</div>'
      : '<div class="empty-hint">暂无切分</div>';
    return;
  }

  els.regionList.innerHTML = visibleDivisions.map((division) => {
    const axisText = division.axis === "vertical" ? "纵向" : "横向";
    const rows = division.sub_regions.map((sub) => {
      const [r, g, b] = sub.color;
      const color = `rgb(${Math.round(r * 255)}, ${Math.round(g * 255)}, ${Math.round(b * 255)})`;
      return `
        <div class="sub-region-row">
          <span class="region-swatch" style="background:${color}"></span>
          <span>${sub.label} 区</span>
          <b>${sub.cell_count}</b>
        </div>`;
    }).join("");
    return `
      <div class="region-item">
        <div class="region-item-head">
          <b>${division.parent_region_id ? `区域 ${division.parent_region_id}` : `房间 ${division.room_id}`}</b>
          <span class="region-axis">${axisText}</span>
        </div>
        ${rows}
        <button class="btn region-delete" data-division-id="${division.id}">删除</button>
      </div>`;
  }).join("");

  els.regionList.querySelectorAll(".region-delete").forEach((btn) => {
    btn.addEventListener("mouseenter", () => {
      renderer.setHoverRegionDivision(btn.dataset.divisionId);
    });
    btn.addEventListener("mouseleave", () => {
      renderer.setHoverRegionDivision(null);
    });
    btn.addEventListener("click", async () => {
      await handleDeleteDivision(btn.dataset.divisionId);
    });
  });
}

async function handleDeleteDivision(divisionId) {
  if (!state.sessionId) return;
  showLoading("正在删除切分...");
  try {
    renderer.setHoverRegionDivision(null);
    const result = await deleteDivision(state.sessionId, divisionId);
    const removed = new Set(result.removed || [divisionId]);
    state.regionDivisions = state.regionDivisions.filter(d => !removed.has(d.id));
    clearTopologyCompileReport();
    syncRegionDivisionsToRenderer();
    await refreshTopologyNodes();
    updateRegionList();
    renderer.requestRender();
    setStatus("切分已删除");
  } catch (err) {
    showError(err.message);
    return;
  }
  hideLoading();
}

// ---- 拓扑节点 ----

function setTopologyMode(mode) {
  state.topologyMode = mode;
  renderer.canvas.style.cursor =
    mode === "place-node" || mode === "place-transition" ? "crosshair" :
    mode === "move-node" ? "grab" :
    mode === "drag-node" ? "grabbing" :
    mode === "delete-topology" ? "pointer" :
    mode === "connect-start" || mode === "connect-end" ||
      mode === "manual-connect-start" || mode === "manual-connect-draw" ||
      mode === "edit-connectors-select" || mode === "edit-connectors" ? "pointer" :
    "grab";
  updateTopologyControls();
}

function resetTopologyState({ clearNodes }) {
  const previousTopologyMode = state.topologyMode;
  state.topologyMode = "idle";
  state.topologyBinding = null;
  state.topologyDrag = null;
  state.topologyCandidates = [];
  state.activeTopologyCandidateId = null;
  state.topologyCtrlSnap = false;
  state.topologyAltFree = false;
  state.topologyPointerWorld = null;
  state.edgeStartNodeId = null;
  state.edgeStartFloorIndex = null;
  state.edgeHoverNodeId = null;
  state.edgePreview = null;
  state.edgePreviewRequestSeq += 1;
  state.manualEdgePoints = [];
  state.manualEdgeLastValid = true;
  state.connectorEditNodeId = null;
  state.connectorEditRegionIds = [];
  state.connectorEditOverrides = {};
  state.connectorEditSaving = false;
  state.transitionBoundary = null;
  renderer.setTopologyBinding(null);
  renderer.setTopologyCandidates([], null);
  renderer.setTopologyPreviewPoint(null);
  renderer.setTopologyAlignmentGuides([]);
  renderer.setTopologyEdgePreview(null);
  renderer.setSelectedTopologyNode(null);
  renderer.setSelectedTopologyEdge(null);
  renderer.setHoverTopologyNode(null);
  renderer.setHoverTopologyEdge(null);
  clearTopologyInspector();
  if (clearNodes) {
    state.topologyNodes = [];
    state.topologyEdges = [];
    clearTopologyCompileReport();
    renderer.setTopologyNodes(state.topologyNodes);
    syncTopologyEdgesToRenderer();
    updateTopologyList();
    updateTopologyEdgeList();
  } else if (
    previousTopologyMode === "edit-connectors-select" ||
    previousTopologyMode === "edit-connectors"
  ) {
    renderer.setTopologyConnectors(
      state.topologyCompileResult
        ? visibleTopologyConnectors(state.topologyCompileResult.connectors)
        : []
    );
  }
  renderer.canvas.style.cursor = "grab";
  updateTopologyControls();
  renderer.requestRender();
}

function updateTopologyControls() {
  const busy = state.topologyMode !== "idle";
  els.topologyAddOther.disabled = busy;
  els.topologyAddTransition.disabled = busy;
  els.topologyMove.disabled = busy;
  els.topologyDeleteMode.disabled = busy;
  els.topologyConnect.disabled = busy;
  els.topologyManualConnect.disabled = busy;
  els.topologyEditConnectors.disabled = busy;
  els.topologyResetConnectors.disabled =
    state.topologyMode !== "edit-connectors" || !state.connectorEditNodeId || state.connectorEditSaving;
  els.topologyCompile.disabled = busy || !state.sessionId;
  els.topologyCancel.classList.toggle("hidden", !busy);
  els.topologyResetConnectors.classList.toggle("hidden", state.topologyMode !== "edit-connectors");

  els.topologyAddOther.textContent = "添加其他节点";
  els.topologyAddTransition.textContent = "添加过渡节点";
  els.topologyMove.textContent = "移动节点";
  els.topologyDeleteMode.textContent = "删除节点/连线";
  els.topologyConnect.textContent = "连接节点";
  els.topologyManualConnect.textContent = "手工连线";
  els.topologyEditConnectors.textContent = "编辑连接格点";

  if (state.topologyMode === "place-node") els.topologyAddOther.textContent = "放置节点中";
  else if (state.topologyMode === "place-transition") els.topologyAddTransition.textContent = "放置过渡中";
  else if (state.topologyMode === "move-node") els.topologyMove.textContent = "移动节点中";
  else if (state.topologyMode === "drag-node") els.topologyMove.textContent = "拖动节点中";
  else if (state.topologyMode === "delete-topology") els.topologyDeleteMode.textContent = "删除中";
  else if (state.topologyMode === "connect-start" || state.topologyMode === "connect-end") {
    els.topologyConnect.textContent = "连接节点中";
  } else if (
    state.topologyMode === "manual-connect-start" ||
    state.topologyMode === "manual-connect-draw"
  ) {
    els.topologyManualConnect.textContent = "手工连线中";
  } else if (
    state.topologyMode === "edit-connectors-select" ||
    state.topologyMode === "edit-connectors"
  ) {
    els.topologyEditConnectors.textContent = "编辑格点中";
  }
}

function topologyTypeLabel(type) {
  if (type === "exit") return "出口节点";
  if (type === "transition") return "过渡节点";
  return "其他节点";
}

function bindingLabel(binding) {
  if (!binding) return "";
  if (binding.kind === "sub_region") {
    return binding.label || `房间 ${binding.room_id} · ${binding.sub_region_id}`;
  }
  if (binding.kind === "room") return binding.label || `房间 ${binding.room_id}`;
  if (binding.kind === "door" && binding.room_id !== undefined) return `房间 ${binding.room_id}`;
  if (binding.kind === "door" && binding.from_room !== undefined) {
    return `房间 ${binding.from_room} ↔ ${binding.to_room}`;
  }
  return "";
}

function bindingPayload(binding) {
  const out = { ...(binding || {}) };
  if (Array.isArray(out.cell_keys)) out.cell_keys = out.cell_keys.map(String);
  return out;
}

function routingLabel(routing) {
  if (routing === "manual") return "手工";
  if (routing === "direct") return "直连";
  return "自动";
}

function topologyEdgeLabel(edge) {
  if (!edge) return "";
  return `${topologyNodeLabel(edge.from_node_id)} -- ${topologyNodeLabel(edge.to_node_id)}`;
}

function appendInspectorRow(parent, label, value) {
  const row = document.createElement("div");
  row.className = "topology-inspector-row";
  appendText(row, "span", "", label);
  appendText(row, "b", "", value);
  parent.appendChild(row);
}

function clearTopologyInspector() {
  if (els.topologyInspector) {
    els.topologyInspector.replaceChildren();
    els.topologyInspector.classList.add("hidden");
  }
  renderer.setSelectedTopologyNode(null);
  renderer.setSelectedTopologyEdge(null);
}

function showTopologyNodeDetails(node) {
  if (!node || !els.topologyInspector) return;
  els.topologyInspector.replaceChildren();
  els.topologyInspector.classList.remove("hidden");

  const head = document.createElement("div");
  head.className = "topology-inspector-head";
  const title = document.createElement("div");
  const dot = document.createElement("span");
  dot.className = `node-dot node-${node.type}`;
  title.appendChild(dot);
  appendText(title, "b", "", node.label);
  appendText(head, "span", "topology-inspector-kind", topologyTypeLabel(node.type));
  head.prepend(title);
  els.topologyInspector.appendChild(head);

  const body = document.createElement("div");
  body.className = "topology-inspector-grid";
  appendInspectorRow(body, "绑定", bindingLabel(node.binding) || "-");
  appendInspectorRow(body, "坐标", `${Number(node.x).toFixed(2)}, ${Number(node.y).toFixed(2)}`);
  appendInspectorRow(body, "来源", node.auto ? "自动生成" : "手工标注");
  appendInspectorRow(body, "ID", node.id);
  els.topologyInspector.appendChild(body);

  renderer.setSelectedTopologyNode(node.id);
  renderer.setSelectedTopologyEdge(null);
  renderer.setHoverTopologyEdge(null);
  renderer.requestRender();
}

function showTopologyEdgeDetails(edge) {
  if (!edge || !els.topologyInspector) return;
  els.topologyInspector.replaceChildren();
  els.topologyInspector.classList.remove("hidden");

  const head = document.createElement("div");
  head.className = "topology-inspector-head";
  const title = document.createElement("div");
  appendText(title, "b", "", topologyEdgeLabel(edge));
  appendText(head, "span", "topology-inspector-kind", "拓扑连线");
  head.prepend(title);
  els.topologyInspector.appendChild(head);

  const body = document.createElement("div");
  body.className = "topology-inspector-grid";
  appendInspectorRow(body, "类型", routingLabel(edge.routing));
  appendInspectorRow(body, "距离", `${Number(edge.distance || 0).toFixed(1)} m`);
  appendInspectorRow(body, "格子", edge.routing === "direct" ? "拓扑直连" : `${(edge.cell_keys || []).length} 格`);
  appendInspectorRow(body, "ID", edge.id);
  els.topologyInspector.appendChild(body);

  renderer.setSelectedTopologyNode(null);
  renderer.setSelectedTopologyEdge(edge.id);
  renderer.setHoverTopologyNode(null);
  renderer.requestRender();
}

function updateTopologyList() {
  if (!els.topologyList) return;
  const counts = { exit: 0, transition: 0, other: 0 };
  for (const node of state.topologyNodes) {
    if (counts[node.type] !== undefined) counts[node.type] += 1;
  }
  const visibleEdges = currentTopologyEdges();
  const edgeText = visibleEdges.length === state.topologyEdges.length
    ? `连线 ${visibleEdges.length}`
    : `连线 ${visibleEdges.length}/${state.topologyEdges.length}`;
  els.topologySummary.innerHTML = `
    <span><i class="node-dot node-exit"></i>出口 ${counts.exit}</span>
    <span><i class="node-dot node-transition"></i>过渡 ${counts.transition}</span>
    <span><i class="node-dot node-other"></i>其他 ${counts.other}</span>
    <span>${edgeText}</span>
  `;

  els.topologyList.innerHTML = state.topologyNodes.length || visibleEdges.length
    ? '<div class="topology-canvas-hint">默认点击画布节点或连线查看详情；点击“删除节点/连线”后在画布上点选目标删除。</div>'
    : '<div class="empty-hint">暂无拓扑节点或连线</div>';
}

async function refreshTopologyNodes() {
  if (!state.sessionId) return;
  const annotations = await fetchAnnotations(state.sessionId, state.gridSize);
  state.topologyNodes = annotations.topology_nodes || [];
  state.topologyEdges = annotations.topology_edges || [];
  renderer.setTopologyNodes(state.topologyNodes);
  syncTopologyEdgesToRenderer();
  updateTopologyList();
  updateTopologyEdgeList();
}

function topologyNodeLabel(nodeId) {
  const node = state.topologyNodes.find((item) => item.id === nodeId);
  return node ? node.label : nodeId;
}

function updateTopologyEdgeList() {
  if (!els.topologyEdgeList) return;
  updateTopologyList();
  els.topologyEdgeList.replaceChildren();
  els.topologyEdgeList.classList.add("hidden");
}

function appendText(parent, tag, className, text) {
  const el = document.createElement(tag);
  if (className) el.className = className;
  el.textContent = text;
  parent.appendChild(el);
  return el;
}

function appendCompileStat(parent, label, value) {
  const item = document.createElement("div");
  const name = document.createElement("span");
  const count = document.createElement("b");
  name.textContent = label;
  count.textContent = String(value);
  item.appendChild(name);
  item.appendChild(count);
  parent.appendChild(item);
}

function compileObstacleSummary(result) {
  const stats = result?.stats || {};
  const overlays = stats.obstacle_overlays || (result?.obstacle_overlays || []).length || 0;
  const mapped = stats.obstacle_mapped_cells || 0;
  if (!overlays) return "";
  return ` · 障碍覆盖 ${overlays} / 映射 ${mapped}格`;
}

function compileIssueSeverityLabel(severity) {
  return severity === "warning" ? "警告" : "错误";
}

function sortedCompileIssues(result) {
  const severityRank = { error: 0, warning: 1 };
  return (result?.issues || [])
    .map((issue, index) => ({ issue, index }))
    .sort((a, b) =>
      (severityRank[a.issue.severity] ?? 2) - (severityRank[b.issue.severity] ?? 2) ||
      a.index - b.index
    );
}

function regionIssueTarget(regionId) {
  const id = String(regionId || "");
  if (!id) return null;

  const { leaves } = buildLeafRegions();
  const leaf = leaves.get(id);
  if (leaf?.cell_keys?.length) {
    return {
      type: "region",
      regionId: id,
      cellKeys: leaf.cell_keys,
      label: leaf.label || id,
    };
  }

  const division = currentRegionDivisions().find((item) => item.id === id);
  if (division) {
    const keys = sortCellKeys(
      (division.sub_regions || []).flatMap((sub) => sub.cell_keys || [])
    );
    const fallbackKeys = sortCellKeys(division.parent_cell_keys || []);
    return {
      type: "region",
      regionId: id,
      cellKeys: keys.length ? keys : fallbackKeys,
      label: `切分 ${id.slice(0, 8)}`,
    };
  }

  const runtime = (state.topologyCompileResult?.region_runtimes || [])
    .find((item) => item.region_id === id);
  if (runtime?.cell_keys?.length) {
    return {
      type: "region",
      regionId: id,
      cellKeys: runtime.cell_keys,
      label: id,
    };
  }

  const overlay = (state.topologyCompileResult?.obstacle_overlays || [])
    .find((item) => item.region_id === id);
  const overlayKeys = sortCellKeys([
    ...(overlay?.cell_keys || []),
    ...(overlay?.mapped_parent_cell_keys || []),
  ]);
  if (overlayKeys.length) {
    return {
      type: "region",
      regionId: id,
      cellKeys: overlayKeys,
      label: overlay.label || id,
    };
  }

  return null;
}

function compileIssueTargets(issue) {
  if (!issue) return [];
  const targets = [];

  if (issue.node_id) {
    const node = topologyNodeById(issue.node_id);
    if (node) {
      targets.push({
        type: "node",
        nodeId: node.id,
        node,
        label: node.label || node.id,
      });
    }
  }

  if (issue.edge_id) {
    const edge = currentTopologyEdges().find((item) => item.id === issue.edge_id) ||
      state.topologyEdges.find((item) => item.id === issue.edge_id);
    if (edge) {
      targets.push({
        type: "edge",
        edgeId: edge.id,
        edge,
        label: topologyEdgeLabel(edge),
      });
    }
  }

  if (issue.region_id) {
    const target = regionIssueTarget(issue.region_id);
    if (target) targets.push(target);
  }

  return targets;
}

function compileIssueTargetLabel(target) {
  if (!target) return "全局";
  if (target.type === "node") return `节点：${target.label}`;
  if (target.type === "edge") return `连线：${target.label}`;
  return `区域：${target.label}`;
}

function compileIssueTargetsLabel(targets) {
  if (!targets.length) return "全局";
  return targets.map(compileIssueTargetLabel).join(" / ");
}

function buildTopologyCompileIssueHighlights(result) {
  const highlights = [];
  for (const [index, issue] of (result?.issues || []).entries()) {
    for (const target of compileIssueTargets(issue)) {
      highlights.push({
        index,
        severity: issue.severity,
        type: target.type,
        nodeId: target.nodeId,
        edgeId: target.edgeId,
        regionId: target.regionId,
        cellKeys: target.cellKeys || [],
      });
    }
  }
  return highlights;
}

function syncTopologyCompileIssueHighlights() {
  const result = state.topologyCompileResult;
  if (!result) {
    renderer.setTopologyIssueHighlights([], null);
    return;
  }
  const issueCount = (result.issues || []).length;
  if (
    state.activeTopologyCompileIssueIndex !== null &&
    (state.activeTopologyCompileIssueIndex < 0 ||
      state.activeTopologyCompileIssueIndex >= issueCount)
  ) {
    state.activeTopologyCompileIssueIndex = null;
  }
  renderer.setTopologyIssueHighlights(
    buildTopologyCompileIssueHighlights(result),
    state.activeTopologyCompileIssueIndex
  );
}

function updateTopologyCompileIssueRows() {
  if (!els.topologyCompileReport) return;
  const activeIndex = state.activeTopologyCompileIssueIndex;
  els.topologyCompileReport
    .querySelectorAll("[data-compile-issue-index]")
    .forEach((row) => {
      row.classList.toggle(
        "compile-issue-active",
        Number(row.dataset.compileIssueIndex) === activeIndex
      );
    });
}

function focusTopologyCompileIssue(index) {
  const issue = state.topologyCompileResult?.issues?.[index];
  if (!issue) return;
  const targets = compileIssueTargets(issue);
  const target = targets[0] || null;
  const prefix = compileIssueSeverityLabel(issue.severity);

  if (target?.type === "node") {
    showTopologyNodeDetails(target.node);
  } else if (target?.type === "edge") {
    showTopologyEdgeDetails(target.edge);
  } else if (target?.type === "region") {
    clearTopologyInspector();
  } else {
    clearTopologyInspector();
  }

  setStatus(`${prefix}：${issue.message}（${compileIssueTargetsLabel(targets)}）`);
}

function setActiveTopologyCompileIssue(index, { focus = true } = {}) {
  const issue = state.topologyCompileResult?.issues?.[index];
  if (!issue) return;
  state.activeTopologyCompileIssueIndex = index;
  syncTopologyCompileIssueHighlights();
  updateTopologyCompileIssueRows();
  if (focus) focusTopologyCompileIssue(index);
}

function renderTopologyCompileReport(result) {
  if (!els.topologyCompileReport) return;
  els.topologyCompileReport.replaceChildren();
  els.topologyCompileReport.classList.remove("hidden");
  state.activeTopologyCompileIssueIndex = null;

  const head = document.createElement("div");
  head.className = "compile-report-head";
  appendText(head, "span", "", "第二阶段输入");
  appendText(
    head,
    "span",
    result.ok ? "compile-status-ok" : "compile-status-error",
    result.ok ? "可用" : "需修正"
  );
  els.topologyCompileReport.appendChild(head);

  const grid = document.createElement("div");
  grid.className = "compile-report-grid";
  appendCompileStat(grid, "区域", result.stats.regions);
  appendCompileStat(grid, "运行时", result.stats.region_runtimes || 0);
  appendCompileStat(grid, "节点", result.stats.nodes);
  appendCompileStat(grid, "连线", result.stats.edges);
  appendCompileStat(grid, "连接器", result.stats.connectors || 0);
  appendCompileStat(grid, "绑定", result.stats.connector_links || 0);
  appendCompileStat(grid, "障碍覆盖", result.stats.obstacle_overlays || 0);
  appendCompileStat(grid, "障碍格", result.stats.obstacle_mapped_cells || 0);
  appendCompileStat(grid, "出口", result.stats.exits);
  appendCompileStat(grid, "错误", result.stats.errors);
  appendCompileStat(grid, "警告", result.stats.warnings);
  els.topologyCompileReport.appendChild(grid);

  const issues = sortedCompileIssues(result);
  syncTopologyCompileIssueHighlights();
  if (!issues.length) return;

  const issueBox = document.createElement("div");
  issueBox.className = "compile-issues";
  for (const { issue, index } of issues.slice(0, 10)) {
    const targets = compileIssueTargets(issue);
    const item = document.createElement("button");
    item.type = "button";
    item.className = [
      "compile-issue",
      `compile-issue-${issue.severity}`,
      targets.length ? "compile-issue-locatable" : "compile-issue-global",
    ].join(" ");
    item.dataset.compileIssueIndex = String(index);
    appendText(
      item,
      "span",
      "compile-issue-main",
      `${compileIssueSeverityLabel(issue.severity)}：${issue.message}`
    );
    appendText(item, "span", "compile-issue-target", compileIssueTargetsLabel(targets));
    item.addEventListener("click", () => setActiveTopologyCompileIssue(index));
    issueBox.appendChild(item);
  }
  if (issues.length > 10) {
    appendText(issueBox, "div", "compile-issue compile-issue-more", `另有 ${issues.length - 10} 项问题`);
  }
  els.topologyCompileReport.appendChild(issueBox);
  updateTopologyCompileIssueRows();
}

function normalizeTopologyCompileResult(result) {
  const stats = result.stats || {};
  const issues = [...(result.issues || [])];
  let clientErrors = 0;

  const addClientError = (code, message) => {
    issues.push({
      severity: "error",
      code,
      message,
    });
    clientErrors += 1;
  };

  if (!stats.exits) {
    addClientError("NO_COMPILED_EXIT", "当前拓扑没有可用出口节点，无法生成可用编译场景");
  }
  if (!stats.edges) {
    addClientError("NO_COMPILED_EDGE", "当前网格尺寸下没有可用拓扑连线，无法生成可用编译场景");
  }
  if (!stats.connector_links) {
    addClientError("NO_CONNECTOR_LINK", "当前拓扑没有连接器绑定，无法生成可用编译场景");
  }

  if (!clientErrors) return result;
  return {
    ...result,
    ok: false,
    issues,
    stats: {
      ...stats,
      errors: (stats.errors || 0) + clientErrors,
    },
  };
}

async function runTopologyCompile() {
  if (!state.sessionId) return;
  if (!renderer.showGrid) await switchToGrid();
  const ok = await ensureGrid();
  if (!ok) return;

  showLoading("正在编译拓扑...");
  try {
    const result = normalizeTopologyCompileResult(await compileTopology(state.sessionId, {
      grid_size: state.gridSize,
    }));
    state.topologyCompileResult = result;
    renderer.setTopologyConnectors(visibleTopologyConnectors(result.connectors));
    renderTopologyCompileReport(result);
    const status = result.ok ? "可用于第二阶段" : "存在需要修正的问题";
    setStatus(
      `拓扑编译完成：${result.stats.regions} 区域 · ${result.stats.connectors || 0} 连接器 · ${result.stats.connector_links || 0} 绑定${compileObstacleSummary(result)} · ${status}`
    );
    const firstIssue = sortedCompileIssues(result)[0];
    if (firstIssue) setActiveTopologyCompileIssue(firstIssue.index);
  } catch (err) {
    showError(err.message);
    return;
  }
  hideLoading();
}

function topologyNodeById(nodeId) {
  return state.topologyNodes.find((item) => item.id === nodeId) || null;
}

function isConnectorEditableNode(node) {
  return Boolean(node && (node.type === "transition" || node.type === "exit"));
}

function parseCellKeyText(key) {
  const parts = String(key).split(",");
  if (parts.length !== 3) return null;
  const c = Number(parts[0]);
  const r = Number(parts[1]);
  const roomId = Number(parts[2]);
  if (![c, r, roomId].every(Number.isFinite)) return null;
  return { c, r, room_id: roomId };
}

function sortCellKeys(keys) {
  return [...new Set((keys || []).map(String))].sort((a, b) => {
    const pa = parseCellKeyText(a);
    const pb = parseCellKeyText(b);
    if (!pa || !pb) return String(a).localeCompare(String(b));
    return pa.room_id - pb.room_id || pa.r - pb.r || pa.c - pb.c;
  });
}

function cloneConnectorOverrides(overrides) {
  const out = {};
  for (const [regionId, keys] of Object.entries(overrides || {})) {
    out[regionId] = [...(keys || [])];
  }
  return out;
}

function connectorOverridesFromBinding(binding) {
  const source = binding?.connector_cell_overrides;
  if (!source || typeof source !== "object" || Array.isArray(source)) return {};
  const out = {};
  for (const [regionId, keys] of Object.entries(source)) {
    out[String(regionId)] = sortCellKeys(Array.isArray(keys) ? keys : []);
  }
  return out;
}

function connectorEditRegionIdsForNode(node, result) {
  const ids = [];
  const push = (regionId) => {
    const value = String(regionId || "");
    if (value && !ids.includes(value)) ids.push(value);
  };

  const compiledNode = (result?.nodes || []).find((item) => item.id === node.id);
  for (const regionId of compiledNode?.region_ids || []) push(regionId);
  for (const connector of result?.connectors || []) {
    if (connector.node_id === node.id) push(connector.region_id);
  }
  for (const regionId of Object.keys(connectorOverridesFromBinding(node.binding))) {
    push(regionId);
  }
  return ids;
}

function initialConnectorOverridesForNode(node, result, regionIds) {
  const existing = connectorOverridesFromBinding(node.binding);
  const hasExisting = Object.keys(existing).length > 0;
  const connectorsByRegion = new Map();
  for (const connector of result?.connectors || []) {
    if (connector.node_id === node.id) connectorsByRegion.set(connector.region_id, connector);
  }

  const out = {};
  for (const regionId of regionIds) {
    if (hasExisting && Object.prototype.hasOwnProperty.call(existing, regionId)) {
      out[regionId] = sortCellKeys(existing[regionId]);
      continue;
    }
    const connector = connectorsByRegion.get(regionId);
    out[regionId] = sortCellKeys(connector?.cell_keys || []);
  }
  return out;
}

function cellForConnectorKey(key) {
  const grid = currentGrid();
  if (!grid) return null;
  const parsed = parseCellKeyText(key);
  if (!parsed) return null;
  return currentFloorGridCells(grid).find((cell) =>
    cell.c === parsed.c &&
    cell.r === parsed.r &&
    Number(cell.room_id) === parsed.room_id
  ) || null;
}

function connectorAnchorKey(node, keys) {
  let best = null;
  let bestD2 = Infinity;
  for (const key of keys || []) {
    const cell = cellForConnectorKey(key);
    if (!cell) continue;
    const d2 = (cell.cx - node.x) ** 2 + (cell.cy - node.y) ** 2;
    if (d2 < bestD2) {
      best = key;
      bestD2 = d2;
    }
  }
  return best;
}

function connectorEditDisplayConnectors() {
  const node = topologyNodeById(state.connectorEditNodeId);
  if (!node) {
    renderer.setTopologyConnectors([]);
    return;
  }

  const nodeType = node.type === "exit" ? "exit" : "shared";
  const role = node.type === "exit" ? "sink" : "transfer";
  const connectors = state.connectorEditRegionIds.map((regionId) => {
    const keys = sortCellKeys(state.connectorEditOverrides[regionId] || []);
    return {
      id: `edit:${node.id}:${regionId}`,
      node_id: node.id,
      node_type: nodeType,
      region_id: regionId,
      role,
      cell_keys: keys,
      anchor_cell_key: connectorAnchorKey(node, keys),
      cell_count: keys.length,
      capacity_per_step: keys.length,
      door_id: node.binding?.door_id ?? null,
      door_width: null,
    };
  });
  renderer.setTopologyConnectors(connectors);
}

function connectorEditCountSummary() {
  return state.connectorEditRegionIds
    .map((regionId, index) => `${index + 1}侧 ${state.connectorEditOverrides[regionId]?.length || 0}格`)
    .join(" · ");
}

async function compileTopologyForConnectorEdit() {
  const result = await compileTopology(state.sessionId, { grid_size: state.gridSize });
  state.topologyCompileResult = result;
  renderTopologyCompileReport(result);
  return result;
}

async function startTopologyConnectorEditing() {
  if (!state.sessionId) return;
  if (!renderer.showGrid) await switchToGrid();
  const ok = await ensureGrid();
  if (!ok) return;
  if (!state.topologyNodes.some(isConnectorEditableNode)) {
    setStatus("暂无可编辑连接格点的出口或过渡节点");
    return;
  }

  resetRegionState({ clearDivisions: false });
  resetTopologyState({ clearNodes: false });
  els.chkShowConnectors.checked = true;
  renderer.setShowTopologyConnectors(true);

  showLoading("正在准备连接格点...");
  try {
    const result = await compileTopologyForConnectorEdit();
    renderer.setTopologyConnectors(visibleTopologyConnectors(result.connectors));
    setTopologyMode("edit-connectors-select");
    setStatus("请选择要编辑连接格点的出口或过渡节点");
  } catch (err) {
    showError(err.message);
    return;
  } finally {
    hideLoading();
  }
}

async function selectTopologyConnectorEditNode(node) {
  if (!isConnectorEditableNode(node)) {
    setStatus("只有出口节点和过渡节点可以编辑连接格点");
    return;
  }

  let result = state.topologyCompileResult;
  if (!result) {
    showLoading("正在刷新连接格点...");
    try {
      result = await compileTopologyForConnectorEdit();
    } catch (err) {
      showError(err.message);
      return;
    } finally {
      hideLoading();
    }
  }

  const regionIds = connectorEditRegionIdsForNode(node, result);
  if (!regionIds.length) {
    setStatus(`${node.label} 在当前网格下没有可编辑区域`);
    return;
  }

  state.connectorEditNodeId = node.id;
  state.connectorEditRegionIds = regionIds;
  state.connectorEditOverrides = initialConnectorOverridesForNode(node, result, regionIds);
  renderer.setSelectedTopologyNode(node.id);
  connectorEditDisplayConnectors();
  setTopologyMode("edit-connectors");
  setStatus(`${node.label}：点击所属区域内格子以填涂或取消；${connectorEditCountSummary()}`);
}

async function saveConnectorEditOverrides() {
  const node = topologyNodeById(state.connectorEditNodeId);
  if (!node || state.connectorEditSaving) return false;

  state.connectorEditSaving = true;
  updateTopologyControls();
  try {
    const saved = await updateTopologyConnectorOverrides(state.sessionId, node.id, {
      grid_size: state.gridSize,
      overrides: cloneConnectorOverrides(state.connectorEditOverrides),
    });
    replaceTopologyNode(saved);
    markTopologyCompileReportStale();
    connectorEditDisplayConnectors();
    setStatus(`${saved.label} 连接格点已更新：${connectorEditCountSummary()}`);
    return true;
  } catch (err) {
    showError(err.message);
    return false;
  } finally {
    state.connectorEditSaving = false;
    updateTopologyControls();
  }
}

async function toggleTopologyConnectorCell(world) {
  if (state.connectorEditSaving) return;
  const node = topologyNodeById(state.connectorEditNodeId);
  const grid = currentGrid();
  if (!node || !grid) return;

  const cell = cellAtWorld(grid, world.x, world.y);
  if (!cell) {
    setStatus("未命中有效格子");
    return;
  }
  const key = cellKey(cell);
  const { cellRegion } = buildLeafRegions();
  const regionId = cellRegion.get(key);
  if (!regionId || !state.connectorEditRegionIds.includes(regionId)) {
    setStatus("只能编辑该节点所属区域内的连接格点");
    return;
  }

  const previous = cloneConnectorOverrides(state.connectorEditOverrides);
  const keys = new Set(state.connectorEditOverrides[regionId] || []);
  if (keys.has(key)) keys.delete(key);
  else keys.add(key);
  state.connectorEditOverrides = {
    ...state.connectorEditOverrides,
    [regionId]: sortCellKeys([...keys]),
  };
  connectorEditDisplayConnectors();

  const saved = await saveConnectorEditOverrides();
  if (!saved) {
    state.connectorEditOverrides = previous;
    connectorEditDisplayConnectors();
  }
}

async function resetTopologyConnectorOverrides() {
  const node = topologyNodeById(state.connectorEditNodeId);
  if (!node || state.connectorEditSaving) return;

  state.connectorEditSaving = true;
  updateTopologyControls();
  showLoading("正在恢复自动连接格点...");
  try {
    const saved = await updateTopologyConnectorOverrides(state.sessionId, node.id, {
      grid_size: state.gridSize,
      overrides: {},
    });
    replaceTopologyNode(saved);
    markTopologyCompileReportStale();
    await compileTopologyForConnectorEdit();
    state.connectorEditSaving = false;
    await selectTopologyConnectorEditNode(saved);
    setStatus(`${saved.label} 已恢复自动连接格点：${connectorEditCountSummary()}`);
  } catch (err) {
    showError(err.message);
    return;
  } finally {
    state.connectorEditSaving = false;
    updateTopologyControls();
    hideLoading();
  }
}

async function onTopologyConnectorEditClick(e) {
  e.preventDefault();
  e.stopPropagation();

  const world = worldFromEvent(e);
  const node = renderer.hitTestTopologyNode(world);

  if (state.topologyMode === "edit-connectors-select") {
    if (!node) {
      setStatus("请选择要编辑连接格点的出口或过渡节点");
      return;
    }
    await selectTopologyConnectorEditNode(node);
    return;
  }

  if (node && node.id !== state.connectorEditNodeId) {
    await selectTopologyConnectorEditNode(node);
    return;
  }

  await toggleTopologyConnectorCell(world);
}

function replaceTopologyEdge(edge) {
  state.topologyEdges = state.topologyEdges.filter((item) => {
    const sameId = item.id === edge.id;
    const samePair = Number(item.grid_size) === Number(edge.grid_size) &&
      new Set([item.from_node_id, item.to_node_id]).size ===
        new Set([edge.from_node_id, edge.to_node_id]).size &&
      [item.from_node_id, item.to_node_id].every((id) =>
        [edge.from_node_id, edge.to_node_id].includes(id)
      );
    return !sameId && !samePair;
  });
  state.topologyEdges.push(edge);
  clearTopologyCompileReport();
  syncTopologyEdgesToRenderer();
  updateTopologyList();
  updateTopologyEdgeList();
}

function cellAtWorld(grid, x, y) {
  if (!grid || !grid.cells || !grid.cells.length) return null;
  const half = grid.grid_size / 2;
  let best = null;
  let bestD2 = Infinity;
  for (const cell of currentFloorGridCells(grid)) {
    if (Math.abs(cell.cx - x) > half || Math.abs(cell.cy - y) > half) continue;
    const dx = cell.cx - x;
    const dy = cell.cy - y;
    const d2 = dx * dx + dy * dy;
    if (d2 < bestD2) {
      best = cell;
      bestD2 = d2;
    }
  }
  return best;
}

function currentRoomDivisions(roomId) {
  return state.regionDivisions.filter((division) =>
    division.room_id === roomId &&
    Math.abs(Number(division.grid_size) - state.gridSize) < 1e-9
  );
}

function bindingAtWorld(world) {
  return bindingForLeafRegion(leafRegionAtWorld(world));
}

function isWorldInsideBinding(world, binding) {
  const grid = currentGrid();
  const cell = cellAtWorld(grid, world.x, world.y);
  if (!cell || !binding) return false;
  const leaf = leafRegionForBinding(binding);
  return Boolean(leaf && leaf.cell_keys.includes(cellKey(cell)));
}

function cellsForBinding(binding) {
  const grid = currentGrid();
  if (!grid || !binding) return [];
  const leaf = leafRegionForBinding(binding);
  if (!leaf) return [];
  const keys = new Set(leaf.cell_keys || []);
  return currentFloorGridCells(grid).filter((cell) => keys.has(cellKey(cell)));
}

function nearestCell(cells, x, y) {
  let best = null;
  let bestD2 = Infinity;
  for (const cell of cells) {
    const dx = cell.cx - x;
    const dy = cell.cy - y;
    const d2 = dx * dx + dy * dy;
    if (d2 < bestD2) {
      best = cell;
      bestD2 = d2;
    }
  }
  return best;
}

function candidateFromCell(id, label, cell, sourceId = null) {
  return {
    id,
    label,
    x: cell.cx,
    y: cell.cy,
    cell_key: cellKey(cell),
    source_id: sourceId,
  };
}

function pushUniqueCandidate(candidates, candidate) {
  if (!candidate) return;
  const duplicate = candidates.some((item) => item.cell_key === candidate.cell_key);
  if (!duplicate) candidates.push(candidate);
}

function deepestCell(cells) {
  if (!cells.length) return null;
  const index = new Map(cells.map((cell) => [cellKey(cell), cell]));
  const queue = [];
  const depth = new Map();
  const dirs = [[1, 0], [-1, 0], [0, 1], [0, -1]];

  for (const cell of cells) {
    const boundary = dirs.some(([dc, dr]) =>
      !index.has(`${cell.c + dc},${cell.r + dr},${cell.room_id}`)
    );
    if (boundary) {
      const key = cellKey(cell);
      depth.set(key, 0);
      queue.push(cell);
    }
  }

  if (!queue.length) return cells[0];
  let head = 0;
  while (head < queue.length) {
    const cell = queue[head++];
    const nextDepth = depth.get(cellKey(cell)) + 1;
    for (const [dc, dr] of dirs) {
      const key = `${cell.c + dc},${cell.r + dr},${cell.room_id}`;
      if (!index.has(key) || depth.has(key)) continue;
      depth.set(key, nextDepth);
      queue.push(index.get(key));
    }
  }

  const centerX = cells.reduce((sum, cell) => sum + cell.cx, 0) / cells.length;
  const centerY = cells.reduce((sum, cell) => sum + cell.cy, 0) / cells.length;
  return cells
    .slice()
    .sort((a, b) =>
      (depth.get(cellKey(b)) || 0) - (depth.get(cellKey(a)) || 0) ||
      ((a.cx - centerX) ** 2 + (a.cy - centerY) ** 2) -
      ((b.cx - centerX) ** 2 + (b.cy - centerY) ** 2)
    )[0];
}

function topologyNodeTouchesRoom(node, roomId) {
  const binding = node.binding || {};
  return Number(binding.room_id) === roomId ||
    Number(binding.from_room) === roomId ||
    Number(binding.to_room) === roomId;
}

function topologyNodeOnCurrentFloor(node) {
  return renderer.isTopologyNodeOnCurrentFloor(node);
}

function buildTopologyCandidates(binding) {
  const cells = cellsForBinding(binding);
  if (!cells.length) return [];

  const candidates = [];
  const centerX = cells.reduce((sum, cell) => sum + cell.cx, 0) / cells.length;
  const centerY = cells.reduce((sum, cell) => sum + cell.cy, 0) / cells.length;
  const centerCell = nearestCell(cells, centerX, centerY);
  pushUniqueCandidate(candidates, centerCell && candidateFromCell("center", "区域中心", centerCell));

  const deepCell = deepestCell(cells);
  pushUniqueCandidate(candidates, deepCell && candidateFromCell("deep", "区域内部", deepCell));

  const doorCandidates = state.topologyNodes
    .filter((node) =>
      topologyNodeOnCurrentFloor(node) &&
      node.auto &&
      (node.type === "exit" || node.type === "transition") &&
      topologyNodeTouchesRoom(node, binding.room_id)
    )
    .map((node) => {
      const cell = nearestCell(cells, node.x, node.y);
      if (!cell) return null;
      return {
        node,
        cell,
        d2: (cell.cx - node.x) ** 2 + (cell.cy - node.y) ** 2,
      };
    })
    .filter(Boolean)
    .sort((a, b) => a.d2 - b.d2)
    .slice(0, 3);

  for (const item of doorCandidates) {
    pushUniqueCandidate(
      candidates,
      candidateFromCell(`door-${item.node.id}`, `门附近 ${item.node.label}`, item.cell, item.node.id)
    );
  }

  return candidates;
}

function closestTopologyCandidate(world) {
  if (!world || !state.topologyCandidates.length) return null;
  return state.topologyCandidates
    .slice()
    .sort((a, b) =>
      ((a.x - world.x) ** 2 + (a.y - world.y) ** 2) -
      ((b.x - world.x) ** 2 + (b.y - world.y) ** 2)
    )[0];
}

function topologyBindingBounds(binding) {
  const cells = cellsForBinding(binding);
  if (!cells.length) return null;
  const half = state.gridSize / 2;
  return {
    minX: Math.min(...cells.map((cell) => cell.cx - half)),
    maxX: Math.max(...cells.map((cell) => cell.cx + half)),
    minY: Math.min(...cells.map((cell) => cell.cy - half)),
    maxY: Math.max(...cells.map((cell) => cell.cy + half)),
  };
}

function sameTopologyBinding(a, b) {
  if (!a && !b) return true;
  if (!a || !b || a.kind !== b.kind) return false;
  if (a.region_id || b.region_id) return String(a.region_id || "") === String(b.region_id || "");
  if (Number(a.room_id) !== Number(b.room_id)) return false;
  if (a.kind === "room") return true;
  if (a.kind !== "sub_region") return false;
  return String(a.division_id || "") === String(b.division_id || "") &&
    String(a.sub_region_id || "") === String(b.sub_region_id || "");
}

function topologyNodeAlignsWithBinding(node, binding) {
  if (!node || !binding) return false;
  if (node.type === "exit" || node.type === "transition") {
    return topologyNodeTouchesRoom(node, binding.room_id);
  }
  if (sameTopologyBinding(node.binding, binding)) return true;
  return isWorldInsideBinding({ x: node.x, y: node.y }, binding);
}

function topologyAlignmentNodes(binding) {
  return state.topologyNodes.filter((node) =>
    topologyNodeOnCurrentFloor(node) &&
    topologyNodeAlignsWithBinding(node, binding)
  );
}

function bestAxisSnap(nodes, axis, value, threshold) {
  let best = null;
  let bestDelta = threshold;
  for (const node of nodes) {
    const nodeValue = Number(node[axis]);
    const delta = Math.abs(nodeValue - value);
    if (delta <= bestDelta) {
      best = { axis, value: nodeValue, node, delta };
      bestDelta = delta;
    }
  }
  return best;
}

function guideForAxis(snap, bounds) {
  if (!snap || !bounds) return null;
  if (snap.axis === "x") {
    return {
      axis: "x",
      source_node_id: snap.node.id,
      x1: snap.value,
      y1: bounds.minY,
      x2: snap.value,
      y2: bounds.maxY,
    };
  }
  return {
    axis: "y",
    source_node_id: snap.node.id,
    x1: bounds.minX,
    y1: snap.value,
    x2: bounds.maxX,
    y2: snap.value,
  };
}

function computeTopologyAlignmentSnap(world) {
  const binding = state.topologyBinding;
  if (!world || !binding || !isWorldInsideBinding(world, binding)) return null;

  const nodes = topologyAlignmentNodes(binding);
  if (!nodes.length) return null;

  const pixelThreshold = renderer.worldUnitsForPixels(12);
  const threshold = Math.min(
    Math.max(pixelThreshold, state.gridSize * 0.12),
    state.gridSize * 0.55
  );
  const xSnap = bestAxisSnap(nodes, "x", world.x, threshold);
  const ySnap = bestAxisSnap(nodes, "y", world.y, threshold);
  if (!xSnap && !ySnap) return null;

  const bounds = topologyBindingBounds(binding);
  const options = [];
  if (xSnap && ySnap) {
    options.push({
      point: { x: xSnap.value, y: ySnap.value },
      snaps: [xSnap, ySnap],
      totalDelta: xSnap.delta + ySnap.delta,
    });
  }
  if (xSnap) {
    options.push({
      point: { x: xSnap.value, y: world.y },
      snaps: [xSnap],
      totalDelta: xSnap.delta,
    });
  }
  if (ySnap) {
    options.push({
      point: { x: world.x, y: ySnap.value },
      snaps: [ySnap],
      totalDelta: ySnap.delta,
    });
  }

  const valid = options
    .filter((item) => isWorldInsideBinding(item.point, binding))
    .sort((a, b) =>
      Number(b.snaps.length) - Number(a.snaps.length) ||
      a.totalDelta - b.totalDelta
    )[0];
  if (!valid) return null;

  const guides = valid.snaps
    .map((snap) => guideForAxis(snap, bounds))
    .filter(Boolean);
  const labels = valid.snaps.map((snap) =>
    snap.axis === "x"
      ? `竖向 ${snap.node.label}`
      : `横向 ${snap.node.label}`
  );
  return {
    point: valid.point,
    guides,
    label: labels.join(" / "),
  };
}

function syncTopologyPlacementBinding(world) {
  const binding = world ? bindingAtWorld(world) : null;
  if (!sameTopologyBinding(binding, state.topologyBinding)) {
    state.topologyBinding = binding;
    state.topologyCandidates = binding ? buildTopologyCandidates(binding) : [];
    state.activeTopologyCandidateId = null;
    renderer.setTopologyBinding(binding);
    renderer.requestRender();
  }
  return binding;
}

function resolveTopologyPlacementTarget(world, { ctrlSnap = state.topologyCtrlSnap, disableAlignment = state.topologyAltFree } = {}) {
  if (ctrlSnap) {
    const activeCandidate = closestTopologyCandidate(world);
    return {
      target: activeCandidate ? { x: activeCandidate.x, y: activeCandidate.y } : null,
      activeCandidate,
      alignment: null,
    };
  }

  const alignment = disableAlignment ? null : computeTopologyAlignmentSnap(world);
  return {
    target: alignment ? alignment.point : world,
    activeCandidate: null,
    alignment,
  };
}

function updateTopologySnapDisplay(world, { disableAlignment = state.topologyAltFree } = {}) {
  if (world) state.topologyPointerWorld = world;
  state.topologyAltFree = Boolean(disableAlignment);
  if (state.topologyMode !== "place-node") {
    renderer.setTopologyCandidates([], null);
    renderer.setTopologyPreviewPoint(null);
    renderer.setTopologyAlignmentGuides([]);
    return;
  }

  const pointer = state.topologyPointerWorld;
  const binding = syncTopologyPlacementBinding(pointer);
  if (!binding) {
    state.activeTopologyCandidateId = null;
    renderer.setTopologyCandidates([], null);
    renderer.setTopologyPreviewPoint(null);
    renderer.setTopologyAlignmentGuides([]);
    setStatus("移动到可通行区域后点击添加节点，Esc 退出");
    return;
  }

  if (state.topologyCtrlSnap) {
    const active = closestTopologyCandidate(pointer);
    state.activeTopologyCandidateId = active ? active.id : null;
    renderer.setTopologyPreviewPoint(null);
    renderer.setTopologyAlignmentGuides([]);
    renderer.setTopologyCandidates(state.topologyCandidates, state.activeTopologyCandidateId);
    if (active) setStatus(`Ctrl 吸附：${active.label}`);
    return;
  }

  state.activeTopologyCandidateId = null;
  renderer.setTopologyCandidates([], null);
  const placement = resolveTopologyPlacementTarget(pointer, { ctrlSnap: false, disableAlignment: state.topologyAltFree });
  const preview = placement.target && isWorldInsideBinding(placement.target, binding)
    ? placement.target
    : null;
  renderer.setTopologyAlignmentGuides(preview && placement.alignment ? placement.alignment.guides : []);
  renderer.setTopologyPreviewPoint(
    preview ? { x: preview.x, y: preview.y } : null
  );
  if (preview && placement.alignment) {
    setStatus(`对齐吸附：${placement.alignment.label}；按住 Alt 临时自由放置`);
  } else {
    setStatus(`自由放置：点击 ${bindingLabel(binding)} 内任意位置；按住 Ctrl 吸附候选点，Esc 退出`);
  }
}

function onTopologyKeyChange(e) {
  if (e.key === "Escape" && e.type === "keydown") {
    if (state.topologyMode !== "idle") {
      e.preventDefault();
      resetTopologyState({ clearNodes: false });
      setStatus("已退出拓扑标注");
      return;
    }
    if (state.regionMode !== "idle") {
      e.preventDefault();
      resetRegionState({ clearDivisions: false });
      setStatus("已退出区域划分");
      return;
    }
  }

  if (e.key === "Backspace" && e.type === "keydown") {
    if (undoManualTopologyPoint()) {
      e.preventDefault();
      return;
    }
  }

  if (e.key === "Alt") {
    const pressed = e.type === "keydown";
    if (state.topologyAltFree === pressed) return;
    state.topologyAltFree = pressed;
    if (state.topologyMode === "place-node") updateTopologySnapDisplay(null, { disableAlignment: pressed });
    return;
  }

  if (e.key !== "Control") return;
  const pressed = e.type === "keydown";
  if (state.topologyCtrlSnap === pressed) return;
  state.topologyCtrlSnap = pressed;
  if (state.topologyMode === "place-node") updateTopologySnapDisplay(null);
}

function replaceTopologyNode(node) {
  state.topologyNodes = state.topologyNodes.map((item) => item.id === node.id ? node : item);
  if (!state.topologyNodes.some((item) => item.id === node.id)) {
    state.topologyNodes.push(node);
  }
  renderer.setTopologyNodes(state.topologyNodes);
}

function updateTopologyNodePosition(nodeId, x, y) {
  const node = state.topologyNodes.find((item) => item.id === nodeId);
  if (!node) return null;
  const next = { ...node, x, y };
  replaceTopologyNode(next);
  return next;
}

function topologyConnectionRouting() {
  return (
    state.edgeStartFloorIndex !== null &&
    state.edgeStartFloorIndex !== state.currentFloorIndex
  ) ? "direct" : "auto";
}

function awaitPreviewTopologyEdge(node) {
  if (!node || node.id === state.edgeStartNodeId) {
    if (state.edgeHoverNodeId !== null) {
      state.edgeHoverNodeId = null;
      state.edgePreview = null;
      renderer.setTopologyEdgePreview(null);
    }
    return;
  }
  if (node.id === state.edgeHoverNodeId) return;

  state.edgeHoverNodeId = node.id;
  state.edgePreview = null;
  renderer.setTopologyEdgePreview(null);
  const requestSeq = ++state.edgePreviewRequestSeq;
  previewTopologyEdge(state.sessionId, {
    grid_size: state.gridSize,
    from_node_id: state.edgeStartNodeId,
    to_node_id: node.id,
    routing: topologyConnectionRouting(),
  })
    .then((edge) => {
      if (requestSeq !== state.edgePreviewRequestSeq) return;
      if (state.topologyMode !== "connect-end" || state.edgeHoverNodeId !== node.id) return;
      state.edgePreview = edge;
      renderer.setTopologyEdgePreview(edge);
      const routingText = edge.routing === "direct" ? "直连" : "预览";
      setStatus(`${routingText}：${topologyNodeLabel(edge.from_node_id)} -- ${topologyNodeLabel(edge.to_node_id)}`);
    })
    .catch((err) => {
      if (requestSeq !== state.edgePreviewRequestSeq) return;
      state.edgePreview = null;
      renderer.setTopologyEdgePreview(null);
      setStatus(`无法预览连线：${err.message}`);
    });
}

function sameManualPoint(a, b) {
  return Boolean(
    a && b &&
    Math.abs(a.x - b.x) < 1e-9 &&
    Math.abs(a.y - b.y) < 1e-9
  );
}

function isOrthogonalManualSegment(a, b) {
  if (!a || !b) return false;
  const eps = 1e-9;
  return Math.abs(a.x - b.x) < eps || Math.abs(a.y - b.y) < eps;
}

function manualNodePoint(node) {
  return node ? { x: node.x, y: node.y, node_id: node.id } : null;
}

function manualPointPayload(point) {
  return { x: point.x, y: point.y };
}

function manualRoomIdsForBinding(binding) {
  const out = [];
  if (!binding) return out;
  for (const key of ["room_id", "from_room", "to_room"]) {
    const value = Number(binding[key]);
    if (Number.isFinite(value) && !out.includes(value)) out.push(value);
  }
  return out;
}

function manualLeafRegionAtPoint(point, leafData) {
  const grid = currentGrid();
  if (!grid || !point) return null;
  const cell = cellAtWorld(grid, point.x, point.y);
  if (!cell) return null;
  return leafData.leaves.get(leafData.cellRegion.get(cellKey(cell))) || null;
}

function manualLeafRegionForBinding(binding, leafData) {
  if (!binding) return null;
  if (binding.region_id && leafData.leaves.has(binding.region_id)) {
    return leafData.leaves.get(binding.region_id);
  }
  if (binding.kind === "room") return leafData.leaves.get(roomRegionId(binding.room_id)) || null;
  if (binding.kind === "sub_region" && binding.division_id && binding.sub_region_id) {
    return leafData.leaves.get(subRegionRegionId(binding.division_id, binding.sub_region_id)) || null;
  }
  return null;
}

function manualNearestLeafInRoom(point, roomId, leafData) {
  if (!point || roomId === null || roomId === undefined) return null;
  let best = null;
  let bestD2 = Infinity;
  for (const leaf of leafData.leaves.values()) {
    if (Number(leaf.room_id) !== Number(roomId)) continue;
    for (const cell of leaf.cells || []) {
      const d2 = (cell.cx - point.x) ** 2 + (cell.cy - point.y) ** 2;
      if (d2 < bestD2) {
        best = leaf;
        bestD2 = d2;
      }
    }
  }
  return best;
}

function manualLeafIdsForNode(node, leafData) {
  const out = new Set();
  if (!node) return out;
  const binding = node.binding || {};
  const point = { x: node.x, y: node.y };

  if (Array.isArray(binding.region_ids)) {
    for (const regionId of binding.region_ids) {
      if (leafData.leaves.has(regionId)) out.add(regionId);
    }
  }

  const directLeaf = manualLeafRegionForBinding(binding, leafData);
  if (directLeaf) out.add(directLeaf.id);

  const pointLeaf = manualLeafRegionAtPoint(point, leafData);
  if (pointLeaf) out.add(pointLeaf.id);

  for (const roomId of manualRoomIdsForBinding(binding)) {
    const nearestLeaf = manualNearestLeafInRoom(point, roomId, leafData);
    if (nearestLeaf) out.add(nearestLeaf.id);
  }

  return out;
}

function manualSnapContext(last, world) {
  const leafData = buildLeafRegions();
  const leafIds = new Set();
  const roomIds = new Set();

  const addLeaf = (leaf) => {
    if (!leaf) return;
    leafIds.add(leaf.id);
    const roomId = Number(leaf.room_id);
    if (Number.isFinite(roomId)) roomIds.add(roomId);
  };

  if (last?.node_id) {
    const node = state.topologyNodes.find((item) => item.id === last.node_id);
    if (node) {
      for (const leafId of manualLeafIdsForNode(node, leafData)) {
        addLeaf(leafData.leaves.get(leafId));
      }
      for (const roomId of manualRoomIdsForBinding(node.binding)) roomIds.add(roomId);
    }
  }

  addLeaf(manualLeafRegionAtPoint(last, leafData));
  if (!leafIds.size && !roomIds.size) addLeaf(manualLeafRegionAtPoint(world, leafData));

  return { leafData, leafIds, roomIds };
}

function manualNodeMatchesSnapContext(node, context) {
  if (!context || (!context.leafIds.size && !context.roomIds.size)) return true;

  const nodeLeafIds = manualLeafIdsForNode(node, context.leafData);
  if (context.leafIds.size) {
    for (const leafId of nodeLeafIds) {
      if (context.leafIds.has(leafId)) return true;
    }
    return false;
  }

  const nodeRoomIds = manualRoomIdsForBinding(node.binding);
  return nodeRoomIds.some((roomId) => context.roomIds.has(roomId));
}

function manualPointMatchesSnapContext(point, context) {
  if (!context || (!context.leafIds.size && !context.roomIds.size)) return true;

  const leaf = manualLeafRegionAtPoint(point, context.leafData);
  if (!leaf) return false;
  if (context.leafIds.size) return context.leafIds.has(leaf.id);

  const roomId = Number(leaf.room_id);
  return Number.isFinite(roomId) && context.roomIds.has(roomId);
}

function manualAutoCornerOptions(last, endpoint) {
  if (!last || !endpoint || isOrthogonalManualSegment(last, endpoint)) return [];

  const horizontalFirst = { x: endpoint.x, y: last.y };
  const verticalFirst = { x: last.x, y: endpoint.y };
  const preferHorizontal = Math.abs(endpoint.x - last.x) >= Math.abs(endpoint.y - last.y);
  const ordered = preferHorizontal
    ? [horizontalFirst, verticalFirst]
    : [verticalFirst, horizontalFirst];
  const out = [];

  for (const corner of ordered) {
    if (sameManualPoint(corner, last) || sameManualPoint(corner, endpoint)) continue;
    if (!isOrthogonalManualSegment(last, corner)) continue;
    if (!isOrthogonalManualSegment(corner, endpoint)) continue;
    if (out.some((item) => sameManualPoint(item, corner))) continue;
    out.push(corner);
  }

  return out;
}

function manualEndpointCompletion(last, endpoint) {
  if (!last || !endpoint) return null;
  if (isOrthogonalManualSegment(last, endpoint)) {
    return { previewPoint: endpoint, autoCorner: false };
  }
  const [corner] = manualAutoCornerOptions(last, endpoint);
  return corner ? { previewPoint: corner, autoCorner: true } : null;
}

function manualSnapCandidates(axis, context) {
  const out = [];
  for (const node of state.topologyNodes) {
    if (!topologyNodeOnCurrentFloor(node)) continue;
    if (!manualNodeMatchesSnapContext(node, context)) continue;
    out.push({ value: Number(node[axis]), label: node.label });
  }
  for (const point of state.manualEdgePoints) {
    if (!manualPointMatchesSnapContext(point, context)) continue;
    out.push({ value: Number(point[axis]), label: "已有折点" });
  }
  return out.filter((item) => Number.isFinite(item.value));
}

function nearestManualSnap(value, axis, threshold, context) {
  let best = null;
  let bestDelta = threshold;
  for (const candidate of manualSnapCandidates(axis, context)) {
    const delta = Math.abs(value - candidate.value);
    if (delta <= bestDelta) {
      best = candidate;
      bestDelta = delta;
    }
  }
  return best;
}

function manualLockedPoint(world) {
  if (!world) return null;
  const last = state.manualEdgePoints[state.manualEdgePoints.length - 1];
  if (!last) return { x: world.x, y: world.y };

  const threshold = renderer.worldUnitsForPixels(12);
  const snapContext = manualSnapContext(last, world);
  const lockHorizontal = Math.abs(world.x - last.x) >= Math.abs(world.y - last.y);
  if (lockHorizontal) {
    const snap = nearestManualSnap(world.x, "x", threshold, snapContext);
    return {
      x: snap ? snap.value : world.x,
      y: last.y,
      snap_label: snap ? snap.label : null,
    };
  }

  const snap = nearestManualSnap(world.y, "y", threshold, snapContext);
  return {
    x: last.x,
    y: snap ? snap.value : world.y,
    snap_label: snap ? snap.label : null,
  };
}

function manualEdgeDisplayPoints(extraPoint = null, endNode = null) {
  const controls = [...state.manualEdgePoints];
  if (extraPoint && !sameManualPoint(controls[controls.length - 1], extraPoint)) {
    controls.push(extraPoint);
  }
  if (endNode) {
    const endpoint = manualNodePoint(endNode);
    if (!sameManualPoint(controls[controls.length - 1], endpoint)) controls.push(endpoint);
  }
  return controls.map((point) => ({ x: point.x, y: point.y }));
}

function setManualEdgePreview(extraPoint = null, endNode = null) {
  const points = manualEdgeDisplayPoints(extraPoint, endNode);
  renderer.setTopologyEdgePreview(
    points.length >= 2
      ? { id: "manual-draft", points }
      : null
  );
}

function updateManualTopologyDraft(world) {
  if (state.topologyMode !== "manual-connect-draw") return;
  const last = state.manualEdgePoints[state.manualEdgePoints.length - 1];
  if (!last) return;

  const node = renderer.hitTestTopologyNode(world);
  if (node && node.id !== state.edgeStartNodeId) {
    const endpoint = manualNodePoint(node);
    const completion = manualEndpointCompletion(last, endpoint);
    if (completion) {
      setManualEdgePreview(completion.previewPoint, node);
      state.manualEdgeLastValid = true;
      setStatus(
        completion.autoCorner
          ? `点击完成：${topologyNodeLabel(state.edgeStartNodeId)} -- ${node.label}（自动补 90 度折点）`
          : `点击完成：${topologyNodeLabel(state.edgeStartNodeId)} -- ${node.label}`
      );
    } else {
      setManualEdgePreview(null);
      state.manualEdgeLastValid = false;
      setStatus("无法自动补 90 度折点，请先手动添加折点");
    }
    return;
  }

  const point = manualLockedPoint(world);
  if (!point) {
    state.manualEdgeLastValid = false;
    setManualEdgePreview(null);
    setStatus("移动到可连线位置后点击添加折点");
    return;
  }
  state.manualEdgeLastValid = true;
  setManualEdgePreview(point);
  setStatus(
    point.snap_label
      ? `吸附到 ${point.snap_label} 对齐线；点击添加折点`
      : "点击添加折点；点击终点节点完成；Backspace 撤销，Esc 取消"
  );
}

function undoManualTopologyPoint() {
  if (state.topologyMode !== "manual-connect-draw") return false;
  if (state.manualEdgePoints.length > 1) {
    state.manualEdgePoints.pop();
    setManualEdgePreview(null);
    setStatus("已撤销上一个折点");
    return true;
  }

  state.edgeStartNodeId = null;
  state.manualEdgePoints = [];
  renderer.setSelectedTopologyNode(null);
  renderer.setTopologyEdgePreview(null);
  setTopologyMode("manual-connect-start");
  setStatus("已清除起点，请重新选择手工连线起点节点");
  return true;
}

async function saveManualTopologyEdge(toNode) {
  const fromNodeId = state.edgeStartNodeId;
  const last = state.manualEdgePoints[state.manualEdgePoints.length - 1];
  const endpoint = manualNodePoint(toNode);
  if (!endpoint || !last) {
    setStatus("终点节点无有效坐标");
    return;
  }

  const baseWaypoints = state.manualEdgePoints.slice(1).map(manualPointPayload);
  const autoCorners = isOrthogonalManualSegment(last, endpoint)
    ? []
    : manualAutoCornerOptions(last, endpoint);
  if (!isOrthogonalManualSegment(last, endpoint) && !autoCorners.length) {
    setStatus("无法自动补 90 度折点；请先在终点正上/下/左/右添加折点");
    return;
  }
  const waypointVariants = autoCorners.length
    ? autoCorners.map((corner) => [...baseWaypoints, manualPointPayload(corner)])
    : [baseWaypoints];

  showLoading("正在保存手工连线...");
  let edge = null;
  let lastError = null;
  try {
    for (const waypoints of waypointVariants) {
      try {
        edge = await createManualTopologyEdge(state.sessionId, {
          grid_size: state.gridSize,
          from_node_id: fromNodeId,
          to_node_id: toNode.id,
          waypoints,
        });
        break;
      } catch (err) {
        lastError = err;
      }
    }

    if (!edge) {
      showError(
        autoCorners.length
          ? `无法自动连接到终点：${lastError?.message || "两种 L 形折线都不可用"}`
          : lastError?.message || "无法保存手工连线"
      );
      return;
    }

    replaceTopologyEdge(edge);
    state.edgeStartNodeId = null;
    state.manualEdgePoints = [];
    state.manualEdgeLastValid = true;
    renderer.setTopologyEdgePreview(null);
    renderer.setSelectedTopologyNode(null);
    setTopologyMode("manual-connect-start");
    setStatus(
      autoCorners.length
        ? `已手工连接 ${topologyNodeLabel(edge.from_node_id)} -- ${topologyNodeLabel(edge.to_node_id)}（自动补 90 度折点），继续选择下一条起点，Esc 退出`
        : `已手工连接 ${topologyNodeLabel(edge.from_node_id)} -- ${topologyNodeLabel(edge.to_node_id)}，继续选择下一条起点，Esc 退出`
    );
  } finally {
    hideLoading();
  }
}

async function onManualTopologyConnectClick(e) {
  e.preventDefault();
  e.stopPropagation();

  const world = worldFromEvent(e);
  const node = renderer.hitTestTopologyNode(world);

  if (state.topologyMode === "manual-connect-start") {
    if (!node) {
      setStatus("请选择手工连线起点节点");
      return;
    }
    const startPoint = manualNodePoint(node);
    if (!startPoint) {
      setStatus("起点节点无有效坐标");
      return;
    }
    state.edgeStartNodeId = node.id;
    state.manualEdgePoints = [startPoint];
    renderer.setSelectedTopologyNode(node.id);
    renderer.setTopologyEdgePreview(null);
    setTopologyMode("manual-connect-draw");
    setStatus(`起点：${node.label}，点击添加 90 度折点，或直接点击终点自动补最后一个折点`);
    return;
  }

  if (node && node.id !== state.edgeStartNodeId) {
    await saveManualTopologyEdge(node);
    return;
  }

  const point = manualLockedPoint(world);
  const last = state.manualEdgePoints[state.manualEdgePoints.length - 1];
  if (!point) {
    setStatus("移动到可连线位置后点击添加折点");
    return;
  }
  if (!isOrthogonalManualSegment(last, point)) {
    setStatus("手工连线只允许水平或垂直线段");
    return;
  }
  if (sameManualPoint(last, point)) {
    setStatus("折点与上一点相同");
    return;
  }

  state.manualEdgePoints.push(point);
  setManualEdgePreview(null);
  setStatus("已添加折点；继续点击折点，或直接点击终点自动补最后一个折点完成");
}

function pointSegmentDistance(point, a, b) {
  const dx = b.x - a.x;
  const dy = b.y - a.y;
  const len2 = dx * dx + dy * dy;
  if (!len2) return Math.hypot(point.x - a.x, point.y - a.y);
  const t = Math.max(0, Math.min(1, ((point.x - a.x) * dx + (point.y - a.y) * dy) / len2));
  const x = a.x + t * dx;
  const y = a.y + t * dy;
  return Math.hypot(point.x - x, point.y - y);
}

function transitionBoundaryAtWorld(world) {
  const grid = currentGrid();
  if (!grid || !world) return null;
  const { leaves, cellRegion } = buildLeafRegions();
  if (leaves.size < 2) return null;
  const gs = grid.grid_size;
  const byIndex = new Map();
  const gridCells = currentFloorGridCells(grid);
  for (const cell of gridCells) {
    byIndex.set(`${cell.c},${cell.r},${cell.room_id}`, cell);
  }

  const candidates = [];
  for (const cell of gridCells) {
    const key = cellKey(cell);
    const regionId = cellRegion.get(key);
    if (!regionId) continue;
    const leaf = leaves.get(regionId);
    if (!leaf) continue;
    for (const [dc, dr] of [[1, 0], [0, 1]]) {
      const other = byIndex.get(`${cell.c + dc},${cell.r + dr},${cell.room_id}`);
      if (!other) continue;
      const otherKey = cellKey(other);
      const otherRegionId = cellRegion.get(otherKey);
      if (!otherRegionId || otherRegionId === regionId) continue;
      const otherLeaf = leaves.get(otherRegionId);
      if (!otherLeaf || otherLeaf.room_id !== leaf.room_id) continue;

      const vertical = dc !== 0;
      const x = vertical ? Math.max(cell.c, other.c) * gs : cell.c * gs;
      const y = vertical ? cell.r * gs : Math.max(cell.r, other.r) * gs;
      const a = vertical ? { x, y } : { x, y };
      const b = vertical ? { x, y: y + gs } : { x: x + gs, y };
      const distance = pointSegmentDistance(world, a, b);
      if (distance > gs * 0.85) continue;
      const point = { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 };
      candidates.push({
        distance,
        point,
        line_start: a,
        line_end: b,
        room_id: leaf.room_id,
        regions: [leaf, otherLeaf],
        cell_keys_by_region: {
          [leaf.id]: [key],
          [otherLeaf.id]: [otherKey],
        },
      });
    }
  }
  if (!candidates.length) return null;
  const best = candidates.sort((a, b) => a.distance - b.distance)[0];
  return {
    ...best,
    binding: {
      kind: "region_boundary",
      room_id: best.room_id,
      region_ids: best.regions.map((region) => region.id),
      labels: best.regions.map((region) => region.label),
      cell_keys_by_region: best.cell_keys_by_region,
      capacity: 1,
      line_start: best.line_start,
      line_end: best.line_end,
    },
  };
}

function updateTransitionPlacementDisplay(world) {
  if (state.topologyMode !== "place-transition") return;
  const boundary = transitionBoundaryAtWorld(world);
  state.transitionBoundary = boundary;
  renderer.setTopologyAlignmentGuides([]);
  renderer.setTopologyCandidates([], null);
  renderer.setTopologyBinding(null);
  renderer.setTopologyPreviewPoint(boundary ? boundary.point : null);
  if (!boundary) {
    setStatus("移动到两个已切分区域的公共边界后点击添加过渡节点，Esc 退出");
    return;
  }
  const [a, b] = boundary.regions;
  setStatus(`过渡边界：${a.label} -- ${b.label}，点击添加，Esc 退出`);
}

async function startTopologyNodePlacement() {
  if (!state.sessionId) return;
  if (!renderer.showGrid) await switchToGrid();
  const ok = await ensureGrid();
  if (!ok) return;

  resetRegionState({ clearDivisions: false });
  resetTopologyState({ clearNodes: false });
  setTopologyMode("place-node");
  setStatus("移动到可通行区域后点击添加节点，Esc 退出");
}

async function startTopologyTransitionPlacement() {
  if (!state.sessionId) return;
  if (!renderer.showGrid) await switchToGrid();
  const ok = await ensureGrid();
  if (!ok) return;

  resetRegionState({ clearDivisions: false });
  resetTopologyState({ clearNodes: false });
  setTopologyMode("place-transition");
  setStatus("移动到两个已切分区域的公共边界后点击添加过渡节点，Esc 退出");
}

async function startTopologyNodeMove() {
  if (!state.sessionId) return;
  if (!renderer.showGrid) await switchToGrid();
  const ok = await ensureGrid();
  if (!ok) return;
  if (!state.topologyNodes.length) {
    setStatus("暂无可移动的拓扑节点");
    return;
  }

  resetRegionState({ clearDivisions: false });
  resetTopologyState({ clearNodes: false });
  setTopologyMode("move-node");
  setStatus("按住节点拖动以移动位置，空白处可平移地图，Esc 退出");
}

async function startTopologyDeleteMode() {
  if (!state.sessionId) return;
  if (!renderer.showGrid) await switchToGrid();
  const ok = await ensureGrid();
  if (!ok) return;
  if (!state.topologyNodes.length && !currentTopologyEdges().length) {
    setStatus("暂无可删除的拓扑节点或连线");
    return;
  }

  resetRegionState({ clearDivisions: false });
  resetTopologyState({ clearNodes: false });
  setTopologyMode("delete-topology");
  setStatus("点击画布上的节点或连线直接删除，Esc 退出");
}

async function startTopologyEdgeConnection() {
  if (!state.sessionId) return;
  if (!renderer.showGrid) await switchToGrid();
  const ok = await ensureGrid();
  if (!ok) return;
  if (state.topologyNodes.length < 2) {
    setStatus("至少需要两个拓扑节点才能连线");
    return;
  }

  resetRegionState({ clearDivisions: false });
  resetTopologyState({ clearNodes: false });
  setTopologyMode("connect-start");
  setStatus("选择连线起点节点");
}

async function startManualTopologyEdgeConnection() {
  if (!state.sessionId) return;
  if (!renderer.showGrid) await switchToGrid();
  const ok = await ensureGrid();
  if (!ok) return;
  if (state.topologyNodes.length < 2) {
    setStatus("至少需要两个拓扑节点才能手工连线");
    return;
  }

  resetRegionState({ clearDivisions: false });
  resetTopologyState({ clearNodes: false });
  setTopologyMode("manual-connect-start");
  setStatus("选择手工连线起点节点");
}

function topologyHitAtWorld(world) {
  const node = renderer.hitTestTopologyNode(world);
  if (node) return { type: "node", node };
  const edge = renderer.hitTestTopologyEdge(world);
  if (edge) return { type: "edge", edge };
  return null;
}

function updateTopologyCanvasHover(world) {
  const hit = topologyHitAtWorld(world);
  renderer.setHoverTopologyNode(hit?.type === "node" ? hit.node.id : null);
  renderer.setHoverTopologyEdge(hit?.type === "edge" ? hit.edge.id : null);
}

function inspectTopologyAtWorld(world) {
  const hit = topologyHitAtWorld(world);
  if (!hit) {
    clearTopologyInspector();
    renderer.setHoverTopologyNode(null);
    renderer.setHoverTopologyEdge(null);
    renderer.requestRender();
    return false;
  }
  if (hit.type === "node") {
    showTopologyNodeDetails(hit.node);
    setStatus(`已选中 ${hit.node.label}`);
    return true;
  }
  showTopologyEdgeDetails(hit.edge);
  setStatus(`已选中 ${topologyEdgeLabel(hit.edge)}`);
  return true;
}

async function deleteTopologyAtWorld(world) {
  const hit = topologyHitAtWorld(world);
  if (!hit) {
    setStatus("未命中可删除的节点或连线");
    return;
  }
  if (hit.type === "node") {
    await handleDeleteTopologyNode(hit.node.id);
    return;
  }
  await handleDeleteTopologyEdge(hit.edge.id);
}

async function onTopologyClick(e) {
  if (state.regionMode !== "idle") return;
  if (state.topologyMode === "delete-topology") {
    e.preventDefault();
    e.stopPropagation();
    await deleteTopologyAtWorld(worldFromEvent(e));
    return;
  }
  if (state.topologyMode === "idle") {
    const handled = inspectTopologyAtWorld(worldFromEvent(e));
    if (!handled) return;
    e.preventDefault();
    e.stopPropagation();
    return;
  }
  if (state.topologyMode === "move-node") {
    const node = renderer.hitTestTopologyNode(worldFromEvent(e));
    if (!node) return;
    e.preventDefault();
    e.stopPropagation();
    renderer.setSelectedTopologyNode(node.id);
    renderer.setSelectedTopologyEdge(null);
    showTopologyNodeDetails(node);
    setStatus(
      `已选中 ${node.label}，按住拖动可移动`
    );
    return;
  }
  if (state.topologyMode === "connect-start" || state.topologyMode === "connect-end") {
    await onTopologyConnectClick(e);
    return;
  }
  if (
    state.topologyMode === "manual-connect-start" ||
    state.topologyMode === "manual-connect-draw"
  ) {
    await onManualTopologyConnectClick(e);
    return;
  }
  if (
    state.topologyMode === "edit-connectors-select" ||
    state.topologyMode === "edit-connectors"
  ) {
    await onTopologyConnectorEditClick(e);
    return;
  }
  if (state.topologyMode === "place-transition") {
    e.preventDefault();
    e.stopPropagation();
    const boundary = transitionBoundaryAtWorld(worldFromEvent(e));
    state.transitionBoundary = boundary;
    if (!boundary) {
      renderer.setTopologyPreviewPoint(null);
      setStatus("未命中两个区域的公共边界");
      return;
    }
    showLoading("正在保存过渡节点...");
    try {
      const node = await createTopologyNode(state.sessionId, {
        type: "transition",
        grid_size: state.gridSize,
        x: boundary.point.x,
        y: boundary.point.y,
        binding: boundary.binding,
      });
      replaceTopologyNode(node);
      clearTopologyCompileReport();
      renderer.setSelectedTopologyNode(node.id);
      updateTopologyList();
      updateTransitionPlacementDisplay(boundary.point);
      setStatus(`已保存 ${node.label}，继续点击可添加过渡节点，Esc 退出`);
    } catch (err) {
      showError(err.message);
      return;
    }
    hideLoading();
    return;
  }
  if (state.topologyMode !== "place-node") return;
  e.preventDefault();
  e.stopPropagation();

  const world = worldFromEvent(e);
  state.topologyCtrlSnap = e.ctrlKey;
  state.topologyAltFree = e.altKey;
  state.topologyPointerWorld = world;
  const binding = syncTopologyPlacementBinding(world);
  if (!binding) {
    renderer.setTopologyPreviewPoint(null);
    renderer.setTopologyAlignmentGuides([]);
    setStatus("未命中可绑定区域");
    return;
  }
  const placement = resolveTopologyPlacementTarget(world, {
    ctrlSnap: e.ctrlKey,
    disableAlignment: e.altKey,
  });
  const target = placement.target;

  if (e.ctrlKey && !placement.activeCandidate) {
    setStatus("当前高亮区域没有可吸附候选点");
    return;
  }

  if (!target || !isWorldInsideBinding(target, binding)) {
    setStatus("节点必须落在当前高亮区域内");
    return;
  }

  showLoading("正在保存拓扑节点...");
  try {
    const node = await createTopologyNode(state.sessionId, {
      grid_size: state.gridSize,
      x: target.x,
      y: target.y,
      binding: bindingPayload(binding),
    });
    replaceTopologyNode(node);
    clearTopologyCompileReport();
    renderer.setSelectedTopologyNode(node.id);
    updateTopologyList();
    updateTopologySnapDisplay(target, { disableAlignment: e.altKey });
    setStatus(`已保存 ${node.label}，继续点击可在任意区域添加节点，Esc 退出`);
  } catch (err) {
    showError(err.message);
    return;
  }
  hideLoading();
}

async function onTopologyConnectClick(e) {
  e.preventDefault();
  e.stopPropagation();

  const world = worldFromEvent(e);
  const node = renderer.hitTestTopologyNode(world);
  if (!node) {
    setStatus(state.topologyMode === "connect-start" ? "请选择起点节点" : "请选择终点节点");
    return;
  }

  if (state.topologyMode === "connect-start") {
    state.edgeStartNodeId = node.id;
    state.edgeStartFloorIndex = state.currentFloorIndex;
    state.edgeHoverNodeId = null;
    state.edgePreview = null;
    state.edgePreviewRequestSeq += 1;
    renderer.setSelectedTopologyNode(node.id);
    renderer.setTopologyEdgePreview(null);
    setTopologyMode("connect-end");
    setStatus(`起点：${node.label}，请选择终点节点；可切换楼层后连接另一层节点`);
    return;
  }

  if (node.id === state.edgeStartNodeId) {
    setStatus("终点不能与起点相同");
    return;
  }

  showLoading("正在保存拓扑连线...");
  try {
    const edge = await createTopologyEdge(state.sessionId, {
      grid_size: state.gridSize,
      from_node_id: state.edgeStartNodeId,
      to_node_id: node.id,
      routing: topologyConnectionRouting(),
    });
    replaceTopologyEdge(edge);
    state.edgeStartNodeId = null;
    state.edgeStartFloorIndex = null;
    state.edgeHoverNodeId = null;
    state.edgePreview = null;
    state.edgePreviewRequestSeq += 1;
    renderer.setTopologyEdgePreview(null);
    renderer.setSelectedTopologyNode(null);
    setTopologyMode("connect-start");
    const routingText = edge.routing === "direct" ? "已直连" : "已连接";
    setStatus(`${routingText} ${topologyNodeLabel(edge.from_node_id)} -- ${topologyNodeLabel(edge.to_node_id)}，继续选择下一条连线起点，Esc 退出`);
  } catch (err) {
    showError(err.message);
    return;
  }
  hideLoading();
}

function onTopologyMouseDown(e) {
  if (state.regionMode !== "idle" || state.topologyMode !== "move-node") return;
  const world = worldFromEvent(e);
  const node = renderer.hitTestTopologyNode(world);
  if (!node) return;
  if (node.type === "transition" && !node.auto) {
    setStatus("手工过渡节点暂不支持拖动");
    return;
  }

  e.preventDefault();
  e.stopPropagation();
  state.topologyDrag = {
    nodeId: node.id,
    original: { x: node.x, y: node.y },
    startClient: { x: e.clientX, y: e.clientY },
    moved: false,
  };
  renderer.setSelectedTopologyNode(node.id);
  setTopologyMode("drag-node");
}

function onTopologyMouseMove(e) {
  if (state.regionMode !== "idle") return;

  if (state.topologyMode === "idle" || state.topologyMode === "delete-topology") {
    updateTopologyCanvasHover(worldFromEvent(e));
    if (state.topologyMode === "delete-topology") {
      e.preventDefault();
      e.stopPropagation();
    }
    return;
  }

  if (state.topologyMode === "place-node") {
    e.preventDefault();
    e.stopPropagation();
    state.topologyCtrlSnap = e.ctrlKey;
    state.topologyAltFree = e.altKey;
    updateTopologySnapDisplay(worldFromEvent(e), { disableAlignment: e.altKey });
    return;
  }

  if (state.topologyMode === "place-transition") {
    e.preventDefault();
    e.stopPropagation();
    updateTransitionPlacementDisplay(worldFromEvent(e));
    return;
  }

  if (state.topologyMode === "connect-end") {
    e.preventDefault();
    e.stopPropagation();
    const node = renderer.hitTestTopologyNode(worldFromEvent(e));
    awaitPreviewTopologyEdge(node);
    return;
  }

  if (state.topologyMode === "manual-connect-draw") {
    e.preventDefault();
    e.stopPropagation();
    updateManualTopologyDraft(worldFromEvent(e));
    return;
  }

  if (state.topologyMode !== "drag-node" || !state.topologyDrag) return;
  e.preventDefault();
  e.stopPropagation();

  const world = worldFromEvent(e);
  const node = state.topologyNodes.find((item) => item.id === state.topologyDrag.nodeId);
  if (!node) return;
  if (node.type === "other" && !isWorldInsideBinding(world, node.binding)) return;
  if (!state.topologyDrag.moved) {
    const dx = e.clientX - state.topologyDrag.startClient.x;
    const dy = e.clientY - state.topologyDrag.startClient.y;
    if (Math.hypot(dx, dy) < TOPOLOGY_DRAG_START_PIXELS) return;
  }

  updateTopologyNodePosition(node.id, world.x, world.y);
  state.topologyDrag.moved = true;
  renderer.requestRender();
}

async function onTopologyMouseUp(e) {
  if (state.topologyMode !== "drag-node" || !state.topologyDrag) return;
  e.preventDefault();
  e.stopPropagation();

  const drag = state.topologyDrag;
  const node = state.topologyNodes.find((item) => item.id === drag.nodeId);
  state.topologyDrag = null;

  if (!node || !drag.moved) {
    setTopologyMode("move-node");
    return;
  }

  showLoading("正在保存节点位置...");
  try {
    const saved = await moveTopologyNode(state.sessionId, node.id, {
      grid_size: state.gridSize,
      x: node.x,
      y: node.y,
    });
    replaceTopologyNode(saved);
    await refreshTopologyNodes();
    clearTopologyCompileReport();
    updateTopologyList();
    renderer.setSelectedTopologyNode(saved.id);
    setStatus(`已更新 ${saved.label}`);
  } catch (err) {
    updateTopologyNodePosition(drag.nodeId, drag.original.x, drag.original.y);
    showError(err.message);
    setTopologyMode("move-node");
    return;
  }
  setTopologyMode("move-node");
  hideLoading();
}

async function handleDeleteTopologyNode(nodeId) {
  if (!state.sessionId) return;
  showLoading("正在删除拓扑节点...");
  try {
    renderer.setHoverTopologyNode(null);
    await deleteTopologyNode(state.sessionId, nodeId);
    state.topologyNodes = state.topologyNodes.filter((node) => node.id !== nodeId);
    clearTopologyCompileReport();
    renderer.setTopologyNodes(state.topologyNodes);
    clearTopologyInspector();
    await refreshTopologyNodes();
    setStatus("拓扑节点已删除");
  } catch (err) {
    showError(err.message);
    return;
  }
  hideLoading();
}

async function handleDeleteTopologyEdge(edgeId) {
  if (!state.sessionId) return;
  showLoading("正在删除拓扑连线...");
  try {
    renderer.setHoverTopologyEdge(null);
    await deleteTopologyEdge(state.sessionId, edgeId);
    state.topologyEdges = state.topologyEdges.filter((edge) => edge.id !== edgeId);
    clearTopologyCompileReport();
    syncTopologyEdgesToRenderer();
    clearTopologyInspector();
    updateTopologyList();
    updateTopologyEdgeList();
    setStatus("拓扑连线已删除");
  } catch (err) {
    showError(err.message);
    return;
  }
  hideLoading();
}

bindEvents();
setStatus("请上传 .txt 地图，或加载参考地图开始");
