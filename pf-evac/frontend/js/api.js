// api.js — 后端通信层
// 所有与 FastAPI 的 HTTP 交互集中在此，前端其余模块只调用这些函数。

const BASE = ""; // 同源托管，无需跨域前缀

function _detailText(detail) {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail.map(item => item && item.msg ? item.msg : JSON.stringify(item)).join("；");
  }
  if (detail && typeof detail === "object") return JSON.stringify(detail);
  return String(detail);
}

async function _json(resp, method = "GET") {
  if (!resp.ok) {
    let detail = `请求失败 (${resp.status})`;
    try {
      const body = await resp.json();
      if (body && body.detail) detail = _detailText(body.detail);
    } catch (_) { /* 忽略解析失败 */ }
    if (resp.status === 405) detail = `${method.toUpperCase()} ${resp.url}：${detail}`;
    throw new Error(detail);
  }
  return resp.json();
}

function _downloadFilename(disposition, fallback) {
  if (!disposition) return fallback;
  const encoded = disposition.match(/filename\*=UTF-8''([^;]+)/i);
  if (encoded && encoded[1]) {
    try {
      return decodeURIComponent(encoded[1]);
    } catch (_) { /* fall through */ }
  }
  const quoted = disposition.match(/filename="([^"]+)"/i);
  if (quoted && quoted[1]) return quoted[1];
  return fallback;
}

export async function loadReference() {
  const resp = await fetch(`${BASE}/api/load-reference`, { method: "POST" });
  return _json(resp, "POST");
}

export async function loadFile(file) {
  const form = new FormData();
  form.append("file", file);
  const resp = await fetch(`${BASE}/api/load`, { method: "POST", body: form });
  return _json(resp, "POST");
}

export async function fetchGrid(sessionId, size) {
  const url = `${BASE}/api/grid?session=${encodeURIComponent(sessionId)}&size=${size}`;
  const resp = await fetch(url);
  return _json(resp);
}

export async function fetchDistanceField(sessionId, size) {
  const url = `${BASE}/api/distance-field?session=${encodeURIComponent(sessionId)}&size=${size}`;
  const resp = await fetch(url);
  return _json(resp);
}

export async function createDivision(sessionId, params) {
  const body = { session_id: sessionId, ...params };
  const resp = await fetch(`${BASE}/api/regions/divide`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  return _json(resp, "POST");
}

export async function fetchRegions(sessionId, size = null) {
  const sizeParam = size == null ? "" : `&size=${encodeURIComponent(size)}`;
  const url = `${BASE}/api/regions?session=${encodeURIComponent(sessionId)}${sizeParam}`;
  const resp = await fetch(url);
  return _json(resp);
}

export async function deleteDivision(sessionId, divisionId) {
  const url = `${BASE}/api/regions/${encodeURIComponent(divisionId)}?session=${encodeURIComponent(sessionId)}`;
  const resp = await fetch(url, { method: "DELETE" });
  return _json(resp, "DELETE");
}

export async function fetchAnnotations(sessionId, size = null) {
  const sizeParam = size == null ? "" : `&size=${encodeURIComponent(size)}`;
  const url = `${BASE}/api/annotations?session=${encodeURIComponent(sessionId)}${sizeParam}`;
  const resp = await fetch(url);
  return _json(resp);
}

export async function exportScenario(sessionId, size) {
  const url = `${BASE}/api/exports/scenario?session=${encodeURIComponent(sessionId)}&size=${encodeURIComponent(size)}`;
  const resp = await fetch(url);
  if (!resp.ok) await _json(resp);
  const filename = _downloadFilename(
    resp.headers.get("content-disposition"),
    "scenario.json"
  );
  return { blob: await resp.blob(), filename };
}

export async function exportScenarioTxt(sessionId, size) {
  const url = `${BASE}/api/exports/scenario-txt?session=${encodeURIComponent(sessionId)}&size=${encodeURIComponent(size)}`;
  const resp = await fetch(url);
  if (!resp.ok) await _json(resp);
  const filename = _downloadFilename(
    resp.headers.get("content-disposition"),
    "scenario.txt"
  );
  return { blob: await resp.blob(), filename };
}

export async function exportLegacyAnnotation(sessionId) {
  const url = `${BASE}/api/exports/legacy-annotation?session=${encodeURIComponent(sessionId)}`;
  const resp = await fetch(url);
  if (!resp.ok) await _json(resp);
  const filename = _downloadFilename(
    resp.headers.get("content-disposition"),
    "map.annotations.json"
  );
  return { blob: await resp.blob(), filename };
}

export async function importNtcaAnnotation(sessionId, file) {
  const form = new FormData();
  form.append("session", sessionId);
  form.append("file", file);
  const resp = await fetch(`${BASE}/api/annotations/formal/import`, {
    method: "POST",
    body: form,
  });
  return _json(resp, "POST");
}

export async function exportNtcaAnnotation(sessionId) {
  const url = `${BASE}/api/exports/annotation?session=${encodeURIComponent(sessionId)}`;
  const resp = await fetch(url);
  if (!resp.ok) await _json(resp);
  const filename = _downloadFilename(
    resp.headers.get("content-disposition"),
    "map.ntca.json"
  );
  return { blob: await resp.blob(), filename };
}

export async function fetchNtcaParameterDefaults() {
  const resp = await fetch(`${BASE}/api/formal/parameters/defaults`);
  return _json(resp);
}

export async function saveAnnotations(sessionId) {
  const resp = await fetch(`${BASE}/api/annotations/save`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ session_id: sessionId }),
  });
  return _json(resp, "POST");
}

export async function fetchTopologyNodes(sessionId) {
  const url = `${BASE}/api/topology/nodes?session=${encodeURIComponent(sessionId)}`;
  const resp = await fetch(url);
  return _json(resp);
}

export async function fetchTopologyEdges(sessionId, size = null) {
  const sizeParam = size == null ? "" : `&size=${encodeURIComponent(size)}`;
  const url = `${BASE}/api/topology/edges?session=${encodeURIComponent(sessionId)}${sizeParam}`;
  const resp = await fetch(url);
  return _json(resp);
}

export async function createTopologyNode(sessionId, params) {
  const body = { session_id: sessionId, ...params };
  const resp = await fetch(`${BASE}/api/topology/nodes`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  return _json(resp, "POST");
}

export async function moveTopologyNode(sessionId, nodeId, params) {
  const body = { session_id: sessionId, ...params };
  const resp = await fetch(`${BASE}/api/topology/nodes/${encodeURIComponent(nodeId)}/move`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  return _json(resp, "POST");
}

export async function updateTopologyConnectorOverrides(sessionId, nodeId, params) {
  const body = { session_id: sessionId, ...params };
  const resp = await fetch(`${BASE}/api/topology/nodes/${encodeURIComponent(nodeId)}/connector-overrides`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  return _json(resp, "POST");
}

export async function deleteTopologyNode(sessionId, nodeId) {
  const url = `${BASE}/api/topology/nodes/${encodeURIComponent(nodeId)}?session=${encodeURIComponent(sessionId)}`;
  const resp = await fetch(url, { method: "DELETE" });
  return _json(resp, "DELETE");
}

export async function previewTopologyEdge(sessionId, params) {
  const body = { session_id: sessionId, ...params };
  const resp = await fetch(`${BASE}/api/topology/edges/preview`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  return _json(resp, "POST");
}

export async function createTopologyEdge(sessionId, params) {
  const body = { session_id: sessionId, ...params };
  const resp = await fetch(`${BASE}/api/topology/edges`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  return _json(resp, "POST");
}

export async function previewManualTopologyEdge(sessionId, params) {
  const body = { session_id: sessionId, ...params };
  const resp = await fetch(`${BASE}/api/topology/edges/manual-preview`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  return _json(resp, "POST");
}

export async function createManualTopologyEdge(sessionId, params) {
  const body = { session_id: sessionId, ...params };
  const resp = await fetch(`${BASE}/api/topology/edges/manual`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  return _json(resp, "POST");
}

export async function compileTopology(sessionId, params) {
  const body = { session_id: sessionId, ...params };
  const resp = await fetch(`${BASE}/api/topology/compile`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  return _json(resp, "POST");
}

export async function deleteTopologyEdge(sessionId, edgeId) {
  const url = `${BASE}/api/topology/edges/${encodeURIComponent(edgeId)}?session=${encodeURIComponent(sessionId)}`;
  const resp = await fetch(url, { method: "DELETE" });
  return _json(resp, "DELETE");
}
