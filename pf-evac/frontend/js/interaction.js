// interaction.js — 鼠标交互（平移 / 缩放 / 悬停）
// 现代地图交互：
//   - 滚轮：鼠标位置缩放（zoom to cursor）+ 平滑动画
//   - 双击：2倍缩放到鼠标位置
//   - 拖拽：平移，世界 Y 与屏幕 Y 反向

const ZOOM_SENSITIVITY = 0.001;
const ZOOM_MIN = 0.1;
const ZOOM_MAX = 10;
const ZOOM_SMOOTH_SPEED = 0.15; // 平滑缩放插值速度

export function attachInteraction(container, renderer, opts = {}) {
  let dragging = false;
  let dragButton = null;
  let lastX = 0;
  let lastY = 0;
  let panDx = 0;
  let panDy = 0;
  let previousCursor = "";

  // 平滑缩放状态
  let targetZoom = renderer.view.zoom;
  let targetX = renderer.view.x;
  let targetY = renderer.view.y;
  let previewZoom = renderer.view.zoom;
  let previewX = renderer.view.x;
  let previewY = renderer.view.y;
  let smoothing = false;

  // 平滑缩放动画循环
  function smoothZoomTick() {
    if (!smoothing) return;

    const dzoom = targetZoom - previewZoom;
    const dx = targetX - previewX;
    const dy = targetY - previewY;

    if (Math.abs(dzoom) < 0.001 && Math.abs(dx) < 0.1 && Math.abs(dy) < 0.1) {
      smoothing = false;
      previewZoom = targetZoom;
      previewX = targetX;
      previewY = targetY;
      renderer.commitViewPreview({ zoom: targetZoom, x: targetX, y: targetY });
      return;
    }

    previewZoom += dzoom * ZOOM_SMOOTH_SPEED;
    previewX += dx * ZOOM_SMOOTH_SPEED;
    previewY += dy * ZOOM_SMOOTH_SPEED;
    renderer.updateViewPreview({ zoom: previewZoom, x: previewX, y: previewY });
    requestAnimationFrame(smoothZoomTick);
  }

  // 鼠标位置缩放（保持鼠标下的世界坐标不变）
  function zoomToPoint(clientX, clientY, zoomFactor) {
    const rect = container.getBoundingClientRect();
    const sx = clientX - rect.left;
    const sy = clientY - rect.top;

    if (!smoothing) {
      previewZoom = renderer.view.zoom;
      previewX = renderer.view.x;
      previewY = renderer.view.y;
    }

    const previewView = { zoom: previewZoom, x: previewX, y: previewY };
    const worldBefore = renderer.screenToWorld(sx, sy, previewView);
    const newZoom = Math.max(ZOOM_MIN, Math.min(ZOOM_MAX, previewZoom * zoomFactor));
    const zeroView = { zoom: newZoom, x: 0, y: 0 };
    const zeroTransform = renderer._transform(zeroView);

    targetZoom = newZoom;
    targetX = sx - zeroTransform.tx - (worldBefore.x - zeroTransform.minX) * zeroTransform.finalScale;
    targetY = zeroTransform.height - sy - (worldBefore.y - zeroTransform.minY) * zeroTransform.finalScale - zeroTransform.ty;

    if (!smoothing) {
      smoothing = true;
      requestAnimationFrame(smoothZoomTick);
    }
  }

  // 滚轮缩放：鼠标位置缩放
  container.addEventListener(
    "wheel",
    (e) => {
      e.preventDefault();
      const delta = -e.deltaY * ZOOM_SENSITIVITY;
      const zoomFactor = Math.exp(delta);
      zoomToPoint(e.clientX, e.clientY, zoomFactor);
    },
    { passive: false }
  );

  // 双击缩放：放大 2 倍到鼠标位置
  container.addEventListener("dblclick", (e) => {
    e.preventDefault();
    zoomToPoint(e.clientX, e.clientY, 2.0);
  });

  function startPan(e) {
    if (smoothing) {
      smoothing = false;
      renderer.commitViewPreview({ zoom: previewZoom, x: previewX, y: previewY });
      targetZoom = renderer.view.zoom;
      targetX = renderer.view.x;
      targetY = renderer.view.y;
    }
    dragging = true;
    dragButton = e.button;
    lastX = e.clientX;
    lastY = e.clientY;
    panDx = 0;
    panDy = 0;
    previousCursor = renderer.canvas.style.cursor;
    renderer.canvas.style.cursor = "grabbing";
    renderer.beginPanPreview();
  }

  function stopPan() {
    dragging = false;
    dragButton = null;
    renderer.canvas.style.cursor = previousCursor || "grab";
    previousCursor = "";
    renderer.commitPanPreview();
    targetZoom = renderer.view.zoom;
    targetX = renderer.view.x;
    targetY = renderer.view.y;
    previewZoom = renderer.view.zoom;
    previewX = renderer.view.x;
    previewY = renderer.view.y;
  }

  container.addEventListener("mousedown", (e) => {
    if (e.button !== 1) return;
    if (e.detail === 2) return;
    e.preventDefault();
    e.stopPropagation();
    e.stopImmediatePropagation();
    startPan(e);
  }, true);

  container.addEventListener("auxclick", (e) => {
    if (e.button !== 1) return;
    e.preventDefault();
  }, true);

  // 拖拽平移
  container.addEventListener("mousedown", (e) => {
    if (e.button !== 0) return;
    // 阻止双击时触发拖拽
    if (e.detail === 2) return;
    if (opts.canPan && !opts.canPan(e)) return;
    startPan(e);
  });

  window.addEventListener("mousemove", (e) => {
    if (dragging) {
      e.preventDefault();
      e.stopPropagation();
      e.stopImmediatePropagation();
      const dx = e.clientX - lastX;
      const dy = e.clientY - lastY;
      panDx += dx;
      panDy += dy;
      lastX = e.clientX;
      lastY = e.clientY;
      renderer.updatePanPreview(panDx, panDy);
      return;
    }
    // 悬停：报告世界坐标 + 房间
    if (opts.onHover) {
      const rect = container.getBoundingClientRect();
      const sx = e.clientX - rect.left;
      const sy = e.clientY - rect.top;
      const world = renderer.screenToWorld(sx, sy);
      opts.onHover(world, e.clientX, e.clientY);
    }
  }, true);

  window.addEventListener("mouseup", (e) => {
    if (!dragging) return;
    if (dragButton !== null && e.button !== dragButton) return;
    e.preventDefault();
    e.stopPropagation();
    e.stopImmediatePropagation();
    stopPan();
  }, true);

  window.addEventListener("blur", () => {
    if (dragging) stopPan();
  });

  container.addEventListener("mouseleave", () => {
    if (opts.onHoverLeave) opts.onHoverLeave();
  });

  // 缩放按钮
  if (opts.zoomInBtn) {
    opts.zoomInBtn.addEventListener("click", () => {
      const rect = container.getBoundingClientRect();
      const centerX = rect.left + rect.width / 2;
      const centerY = rect.top + rect.height / 2;
      zoomToPoint(centerX, centerY, 1.5);
    });
  }
  if (opts.zoomOutBtn) {
    opts.zoomOutBtn.addEventListener("click", () => {
      const rect = container.getBoundingClientRect();
      const centerX = rect.left + rect.width / 2;
      const centerY = rect.top + rect.height / 2;
      zoomToPoint(centerX, centerY, 1 / 1.5);
    });
  }
}
