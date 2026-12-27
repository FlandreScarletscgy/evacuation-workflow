// region-tool.js — grid-based room split helpers.

const MIN_SIDE_RATIO = 0.05;
const BALANCE_SNAP_CELLS = 0.75;
const BALANCE_SNAP_SPAN_RATIO = 0.08;

export function cellKey(cell) {
  return `${cell.c},${cell.r},${cell.room_id}`;
}

function indexKey(c, r) {
  return `${c},${r}`;
}

function longestRun(values) {
  if (!values.length) return null;
  const sorted = Array.from(new Set(values)).sort((a, b) => a - b);
  let bestStart = sorted[0];
  let bestEnd = sorted[0];
  let curStart = sorted[0];
  let curEnd = sorted[0];

  for (const value of sorted.slice(1)) {
    if (value === curEnd + 1) {
      curEnd = value;
    } else {
      if (curEnd - curStart > bestEnd - bestStart) {
        bestStart = curStart;
        bestEnd = curEnd;
      }
      curStart = value;
      curEnd = value;
    }
  }

  if (curEnd - curStart > bestEnd - bestStart) {
    bestStart = curStart;
    bestEnd = curEnd;
  }
  return [bestStart, bestEnd];
}

function minSideCount(total) {
  return Math.max(1, Math.ceil(total * MIN_SIDE_RATIO));
}

function verticalCandidates(roomCells, gridSize) {
  const minC = Math.min(...roomCells.map(c => c.c));
  const maxC = Math.max(...roomCells.map(c => c.c));
  const index = new Set(roomCells.map(c => indexKey(c.c, c.r)));
  const minSide = minSideCount(roomCells.length);
  const candidates = [];

  for (let boundaryC = minC + 1; boundaryC <= maxC; boundaryC++) {
    const cellsA = [];
    const cellsB = [];
    for (const cell of roomCells) {
      if (cell.c < boundaryC) cellsA.push(cell);
      else cellsB.push(cell);
    }
    if (cellsA.length < minSide || cellsB.length < minSide) continue;

    const rows = [];
    for (const cell of roomCells) {
      if (cell.c === boundaryC - 1 && index.has(indexKey(boundaryC, cell.r))) {
        rows.push(cell.r);
      }
    }
    const run = longestRun(rows);
    if (!run) continue;

    const x = boundaryC * gridSize;
    const y1 = run[0] * gridSize;
    const y2 = (run[1] + 1) * gridSize;
    if (y2 <= y1) continue;

    candidates.push({
      axis: "vertical",
      position: x,
      line_start: { x, y: y1 },
      line_end: { x, y: y2 },
      sub_regions: [
        {
          id: `${roomCells[0].room_id}-A`,
          label: "A",
          color: [0.08, 0.72, 0.45],
          cell_count: cellsA.length,
          cell_keys: cellsA.map(cellKey).sort(),
        },
        {
          id: `${roomCells[0].room_id}-B`,
          label: "B",
          color: [0.95, 0.45, 0.12],
          cell_count: cellsB.length,
          cell_keys: cellsB.map(cellKey).sort(),
        },
      ],
    });
  }
  return candidates;
}

function horizontalCandidates(roomCells, gridSize) {
  const minR = Math.min(...roomCells.map(c => c.r));
  const maxR = Math.max(...roomCells.map(c => c.r));
  const index = new Set(roomCells.map(c => indexKey(c.c, c.r)));
  const minSide = minSideCount(roomCells.length);
  const candidates = [];

  for (let boundaryR = minR + 1; boundaryR <= maxR; boundaryR++) {
    const cellsA = [];
    const cellsB = [];
    for (const cell of roomCells) {
      if (cell.r < boundaryR) cellsA.push(cell);
      else cellsB.push(cell);
    }
    if (cellsA.length < minSide || cellsB.length < minSide) continue;

    const cols = [];
    for (const cell of roomCells) {
      if (cell.r === boundaryR - 1 && index.has(indexKey(cell.c, boundaryR))) {
        cols.push(cell.c);
      }
    }
    const run = longestRun(cols);
    if (!run) continue;

    const y = boundaryR * gridSize;
    const x1 = run[0] * gridSize;
    const x2 = (run[1] + 1) * gridSize;
    if (x2 <= x1) continue;

    candidates.push({
      axis: "horizontal",
      position: y,
      line_start: { x: x1, y },
      line_end: { x: x2, y },
      sub_regions: [
        {
          id: `${roomCells[0].room_id}-A`,
          label: "A",
          color: [0.08, 0.72, 0.45],
          cell_count: cellsA.length,
          cell_keys: cellsA.map(cellKey).sort(),
        },
        {
          id: `${roomCells[0].room_id}-B`,
          label: "B",
          color: [0.95, 0.45, 0.12],
          cell_count: cellsB.length,
          cell_keys: cellsB.map(cellKey).sort(),
        },
      ],
    });
  }
  return candidates;
}

export function createRoomSplitModel(gridCells, gridSize, roomId, targetCells = null, targetRegionId = null, targetLabel = null) {
  const roomCells = targetCells && targetCells.length
    ? targetCells.filter(cell => cell.room_id === roomId)
    : gridCells.filter(cell => cell.room_id === roomId);
  if (!roomCells.length) return null;
  return {
    roomId,
    gridSize,
    targetRegionId,
    targetLabel,
    roomCells,
    candidates: {
      vertical: verticalCandidates(roomCells, gridSize),
      horizontal: horizontalCandidates(roomCells, gridSize),
    },
  };
}

export function chooseSplit(model, axis, position) {
  if (!model || !model.candidates[axis] || !model.candidates[axis].length) {
    return null;
  }
  const candidates = model.candidates[axis];
  const balanceDelta = (split) =>
    Math.abs(split.sub_regions[0].cell_count - split.sub_regions[1].cell_count);

  const balanced = candidates
    .slice()
    .sort((a, b) =>
      balanceDelta(a) - balanceDelta(b) ||
      Math.abs(a.position - position) - Math.abs(b.position - position)
    )[0];
  const closest = candidates
    .slice()
    .sort((a, b) =>
      Math.abs(a.position - position) - Math.abs(b.position - position) ||
      balanceDelta(a) - balanceDelta(b)
    )[0];

  const positions = candidates.map(c => c.position);
  const minPosition = Math.min(...positions);
  const maxPosition = Math.max(...positions);
  const span = Math.max(model.gridSize, maxPosition - minPosition);
  const snapDistance = Math.max(
    model.gridSize * BALANCE_SNAP_CELLS,
    span * BALANCE_SNAP_SPAN_RATIO
  );

  const chosen =
    Math.abs(position - balanced.position) <= snapDistance ? balanced : closest;
  return {
    ...chosen,
    room_id: model.roomId,
    grid_size: model.gridSize,
    parent_region_id: model.targetRegionId || null,
    parent_label: model.targetLabel || null,
    target_cell_keys: model.roomCells.map(cellKey).sort(),
    balance_delta: balanceDelta(chosen),
    snapped_to_balance: chosen.position === balanced.position,
  };
}

export function splitFromGesture(model, startWorld, endWorld) {
  if (!model || !startWorld || !endWorld) return null;
  const dx = endWorld.x - startWorld.x;
  const dy = endWorld.y - startWorld.y;
  const length = Math.sqrt(dx * dx + dy * dy);
  if (length < model.gridSize * 0.75) return null;

  const axis = Math.abs(dy) > Math.abs(dx) ? "vertical" : "horizontal";
  const position =
    axis === "vertical"
      ? (startWorld.x + endWorld.x) / 2
      : (startWorld.y + endWorld.y) / 2;
  return chooseSplit(model, axis, position);
}

export function findRoomAtWorld(gridCells, gridSize, x, y) {
  if (!gridCells || !gridCells.length) return null;
  const half = gridSize / 2;
  let best = null;
  let bestD2 = Infinity;

  for (const cell of gridCells) {
    if (Math.abs(cell.cx - x) > half || Math.abs(cell.cy - y) > half) continue;
    const dx = cell.cx - x;
    const dy = cell.cy - y;
    const d2 = dx * dx + dy * dy;
    if (d2 < bestD2) {
      best = cell;
      bestD2 = d2;
    }
  }

  return best ? best.room_id : null;
}
