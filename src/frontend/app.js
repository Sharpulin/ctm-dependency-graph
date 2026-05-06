/**
 * app.js — Control-M 3D Dependency Graph v3
 *
 * Motor: 3d-force-graph (Three.js / WebGL)
 * Patron: grafo progresivo — se expande a medida que el usuario interactua.
 *
 * Estado principal:
 *   graphData.nodes / graphData.links  → datos del grafo
 *   loadedIds                          → Set de job_ids ya en el grafo
 *   highlightMap                       → Map(job_id → estado) para colores
 *   selectedId                         → job_id del nodo seleccionado
 */

"use strict";

// ---------------------------------------------------------------------------
// Paleta de colores
// ---------------------------------------------------------------------------

const DC_COLOR = {
  "PROD_BCO":   "#4a7de8",
  "PROD_FIFCH": "#3fb577",
  "PROD_FIFREG":"#d4774e",
  "EXTERNAL":   "#556",
};
const COLOR_DEFAULT    = "#4a7de8";
const COLOR_SELECTED   = "#ffffff";
const COLOR_ANCESTOR   = "#ffd166";
const COLOR_DESCENDANT = "#06d6a0";
const COLOR_FADED      = "#1e2035";

// Planos Z iniciales por datacenter (la simulacion los movera, pero ayuda a separar clusters)
const DC_Z = { "PROD_BCO": -250, "PROD_FIFCH": 0, "PROD_FIFREG": 250, "EXTERNAL": -450 };

// ---------------------------------------------------------------------------
// Estado global
// ---------------------------------------------------------------------------

let Graph         = null;
let graphData     = { nodes: [], links: [] };
let loadedIds     = new Set();
let loadedLinks   = new Set();
let highlightMap  = new Map();   // id → 'selected' | 'ancestor' | 'descendant' | 'faded' | ''
let selectedId    = null;
let graphLoaded   = false;

// ---------------------------------------------------------------------------
// Arranque
// ---------------------------------------------------------------------------

document.addEventListener("DOMContentLoaded", async () => {
  initGraph();
  bindUI();
  await boot();
});

async function boot() {
  try {
    const stats = await apiFetch("/api/graph/stats");
    graphLoaded = stats.loaded;

    if (!stats.loaded) {
      setStatus("error", "Grafo no cargado — ejecuta el parser primero");
      return;
    }

    setStatus("ok", `${fmt(stats.nodes)} nodos | ${fmt(stats.edges)} aristas`);
    id("graph-info").textContent =
      `${fmt(stats.nodes)} nodos totales | ${fmt(stats.edges)} aristas` +
      (stats.betweenness_ready ? "" : " | betweenness calculando...");

    // Poblar filtros
    await loadSummary();

    // Vista inicial: top-100 cuellos de botella
    await loadBottlenecksIntoGraph(100);

  } catch (e) {
    setStatus("error", "API no disponible: " + e.message);
  }
}

// ---------------------------------------------------------------------------
// Inicializar 3d-force-graph
// ---------------------------------------------------------------------------

function initGraph() {
  const container = id("cy");

  Graph = ForceGraph3D()(container)
    .graphData(graphData)
    .nodeId("id")
    .nodeLabel(n => `<div style="font-size:12px;line-height:1.5">[${n.datacenter}]<br/><b>${n.jobname}</b><br/>${n.application||""}</div>`)
    .nodeColor(nodeColor)
    .nodeVal(nodeSize)
    .nodeOpacity(0.9)
    .linkSource("source")
    .linkTarget("target")
    .linkColor(linkColor)
    .linkOpacity(0.5)
    .linkWidth(l => l.cross_datacenter ? 1.8 : 0.6)
    .linkDirectionalArrowLength(4)
    .linkDirectionalArrowRelPos(1)
    .linkDirectionalParticles(l => l.cross_datacenter ? 2 : 0)
    .linkDirectionalParticleSpeed(0.005)
    .onNodeClick(onNodeClick)
    .onNodeHover(onNodeHover)
    .backgroundColor("#0a0c14")
    .showNavInfo(false);

  // Fuerza de gravedad leve para mantener clusters juntos
  Graph.d3Force("charge").strength(-60);

  // Actualizar badge de nodos visibles
  Graph.onEngineStop(() => updateNodeCountBadge());

  // Resize
  window.addEventListener("resize", () => {
    Graph.width(container.clientWidth);
    Graph.height(container.clientHeight);
  });
}

// ---------------------------------------------------------------------------
// Accesores de color y tamaño (leen de highlightMap)
// ---------------------------------------------------------------------------

function nodeColor(n) {
  const state = highlightMap.get(n.id);
  if (state === "selected")   return COLOR_SELECTED;
  if (state === "ancestor")   return COLOR_ANCESTOR;
  if (state === "descendant") return COLOR_DESCENDANT;
  if (state === "faded")      return COLOR_FADED;
  return DC_COLOR[n.datacenter] || COLOR_DEFAULT;
}

function nodeSize(n) {
  const score = n.bottleneck_score || 0;
  const base  = n.critical === "1" ? 4 : 2;
  return base + score * 25;
}

function linkColor(l) {
  if (l.cross_datacenter) return "#e09b52";
  const srcState = highlightMap.get(typeof l.source === "object" ? l.source.id : l.source);
  const tgtState = highlightMap.get(typeof l.target === "object" ? l.target.id : l.target);
  if (srcState === "ancestor" && tgtState === "ancestor") return "#ffd166";
  if (srcState === "descendant" && tgtState === "descendant") return "#06d6a0";
  if (srcState === "selected" || tgtState === "selected") return "#ffffff";
  if (highlightMap.size > 0 && !srcState && !tgtState) return "#1a1c2e";
  return "#2e3360";
}

// ---------------------------------------------------------------------------
// Agregar nodos y aristas al grafo (sin duplicar)
// ---------------------------------------------------------------------------

function addToGraph(nodes, links) {
  let added = 0;
  for (const n of nodes) {
    if (loadedIds.has(n.id)) continue;
    loadedIds.add(n.id);
    // Posicion inicial en el plano Z del datacenter
    if (!n.z) {
      n.z = (DC_Z[n.datacenter] || 0) + (Math.random() - 0.5) * 100;
      n.x = (Math.random() - 0.5) * 400;
      n.y = (Math.random() - 0.5) * 400;
    }
    graphData.nodes.push(n);
    added++;
  }

  let addedLinks = 0;
  for (const l of links) {
    const key = `${l.source}>${l.target}`;
    if (loadedLinks.has(key)) continue;
    loadedLinks.add(key);
    graphData.links.push(l);
    addedLinks++;
  }

  if (added > 0 || addedLinks > 0) {
    // Clonar para que 3d-force-graph detecte el cambio
    Graph.graphData({ nodes: [...graphData.nodes], links: [...graphData.links] });
    updateNodeCountBadge();
  }
  return added;
}

function updateNodeCountBadge() {
  const b = id("node-count-badge");
  if (b) b.textContent = `Visibles: ${fmt(graphData.nodes.length)} | Links: ${fmt(graphData.links.length)}`;
}

// ---------------------------------------------------------------------------
// Refrescar colores sin reconstruir el grafo
// ---------------------------------------------------------------------------

function refreshColors() {
  // Reasignar el accessor con la misma funcion fuerza re-evaluacion en 3d-force-graph
  Graph.nodeColor(nodeColor).linkColor(linkColor);
}

// ---------------------------------------------------------------------------
// Click en nodo → ruta completa + expansion de vecinos
// ---------------------------------------------------------------------------

async function onNodeClick(node) {
  if (!node) return;
  selectedId = node.id;

  // 1. Resaltar inmediatamente el nodo seleccionado
  highlightMap.clear();
  highlightMap.set(node.id, "selected");
  refreshColors();

  // 2. Camara vuela al nodo
  const dist = 180;
  const { x = 0, y = 0, z = 0 } = node;
  Graph.cameraPosition(
    { x: x + dist * 0.6, y: y + dist * 0.4, z: z + dist },
    { x, y, z },
    1200
  );

  // 3. Detalle del job desde API
  showDetailLoading(node.jobname);
  const jobDetail = await safeFetch(`/api/jobs/${encodeURIComponent(node.id)}`);
  if (jobDetail) renderDetailPanel(jobDetail);

  // 4. Impacto en paralelo: ancestros + descendientes
  showToast("Calculando ruta completa...", 60000);
  const [ancRes, descRes] = await Promise.all([
    safeFetch(`/api/jobs/${encodeURIComponent(node.id)}/impact?direction=ancestors`),
    safeFetch(`/api/jobs/${encodeURIComponent(node.id)}/impact?direction=descendants`),
  ]);

  const ancestorIds   = ancRes  ? ancRes.jobs  : [];
  const descendantIds = descRes ? descRes.jobs : [];

  // 5. Marcar estados en el mapa
  ancestorIds.forEach(jid   => highlightMap.set(jid, "ancestor"));
  descendantIds.forEach(jid => highlightMap.set(jid, "descendant"));
  // Todo lo demas: faded
  graphData.nodes.forEach(n => {
    if (!highlightMap.has(n.id)) highlightMap.set(n.id, "faded");
  });
  refreshColors();

  // 6. Cargar el subgrafo (ruta completa + vecinos directos del seleccionado)
  const allIds = [node.id, ...ancestorIds.slice(0, 300), ...descendantIds.slice(0, 300)];
  const subg = await safeFetch(buildSubgraphUrl(allIds, true, 500));
  hideToast();

  if (subg) {
    const newNodes = subgNodes(subg.nodes, { ancestorIds, descendantIds, selectedId: node.id });
    const newLinks = subg.edges.map(edgeToLink);
    addToGraph(newNodes, newLinks);

    // Marcar nuevos nodos en highlightMap tambien
    subg.nodes.forEach(n => {
      if (!highlightMap.has(n.job_id)) {
        if (ancestorIds.includes(n.job_id)) highlightMap.set(n.job_id, "ancestor");
        else if (descendantIds.includes(n.job_id)) highlightMap.set(n.job_id, "descendant");
        else highlightMap.set(n.job_id, "faded");
      }
    });
    refreshColors();
  }

  // 7. Actualizar stats en panel
  id("detail-stats").innerHTML = `
    <span class="stat-item ancestor-color">Ancestros: ${fmt(ancestorIds.length)}</span>
    <span class="stat-item descendant-color">Impacto: ${fmt(descendantIds.length)}</span>`;
}

function onNodeHover(node) {
  document.body.style.cursor = node ? "pointer" : "default";
}

// ---------------------------------------------------------------------------
// Convertir nodos/links del API al formato de 3d-force-graph
// ---------------------------------------------------------------------------

function subgNodes(apiNodes, { ancestorIds = [], descendantIds = [], selectedId = null } = {}) {
  const ancSet  = new Set(ancestorIds);
  const descSet = new Set(descendantIds);
  return apiNodes.map(n => ({
    id:               n.job_id,
    jobname:          n.jobname          || n.job_id.split("::")[1] || n.job_id,
    datacenter:       n.datacenter       || "EXTERNAL",
    folder:           n.folder           || "",
    application:      n.application      || "",
    sub_application:  n.sub_application  || "",
    nodeid:           n.nodeid           || "",
    tasktype:         n.tasktype         || "",
    critical:         n.critical         || "0",
    run_as:           n.run_as           || "",
    is_virtual:       n.is_virtual       || false,
    bottleneck_score: n.score            || 0,
  }));
}

function edgeToLink(e) {
  return {
    source:           e.source_id,
    target:           e.target_id,
    condition_name:   e.condition_name  || "",
    condition_type:   e.condition_type  || "",
    cross_datacenter: e.cross_datacenter || false,
    and_or:           e.and_or          || "A",
  };
}

// ---------------------------------------------------------------------------
// Carga inicial: cuellos de botella
// ---------------------------------------------------------------------------

async function loadBottlenecksIntoGraph(topN = 100) {
  showToast(`Cargando top ${topN} cuellos de botella...`, 60000);
  try {
    const res = await apiFetch(`/api/graph/bottlenecks?top_n=${topN}`);
    if (!res.betweenness_ready) showToast("Betweenness calculando; usando grados.");

    const ids = res.entries.map(e => e.job_id);
    const scoreMap = Object.fromEntries(res.entries.map(e => [e.job_id, e.score]));

    const subg = await apiFetch(buildSubgraphUrl(ids, true, 500));
    hideToast();

    // Enriquecer con score de bottleneck
    subg.nodes.forEach(n => { n.score = scoreMap[n.job_id] || 0; });
    addToGraph(subg.nodes.map(n => subgNodes([n])[0]), subg.edges.map(edgeToLink));

    if (!res.betweenness_ready) {
      showToast("Betweenness aun calculando; usa 'Cuellos de botella' mas tarde.");
    }
  } catch (e) {
    hideToast();
    showToast("Error carga inicial: " + e.message);
  }
}

// ---------------------------------------------------------------------------
// Botones de analisis
// ---------------------------------------------------------------------------

async function doSearch() {
  if (!graphLoaded) { showToast("Grafo no cargado."); return; }

  const jobname    = id("filter-job").value.trim();
  const application = id("filter-app").value.trim();
  const datacenter  = id("filter-dc").value;
  if (!jobname && !application && !datacenter) { showToast("Ingresa un criterio."); return; }

  showToast("Buscando...", 60000);
  try {
    const params = new URLSearchParams({ limit: "100" });
    if (jobname)      params.set("jobname", jobname);
    if (application)  params.set("application", application);
    if (datacenter)   params.set("datacenter", datacenter);

    const jobs = await apiFetch(`/api/jobs/search?${params}`);
    hideToast();
    if (!jobs.length) { showToast("Sin resultados."); return; }

    const ids  = jobs.map(j => j.job_id);
    const subg = await apiFetch(buildSubgraphUrl(ids, true, 400));
    addToGraph(subg.nodes.map(n => subgNodes([n])[0]), subg.edges.map(edgeToLink));

    // Seleccionar el primero
    if (jobs.length > 0) {
      const first = graphData.nodes.find(n => n.id === jobs[0].job_id);
      if (first) await onNodeClick(first);
    }
    showToast(`${jobs.length} jobs encontrados agregados al grafo.`);
  } catch (e) {
    hideToast();
    showToast("Error: " + e.message);
  }
}

async function loadBottlenecks() {
  if (!graphLoaded) { showToast("Grafo no cargado."); return; }
  await loadBottlenecksIntoGraph(120);
  showInfoPanel("Cuellos de botella cargados",
    ["Los nodos mas grandes son los mas criticos.",
     "Haz click en uno para ver su ruta completa."]);
}

async function loadCycles() {
  if (!graphLoaded) { showToast("Grafo no cargado."); return; }
  showToast("Detectando ciclos...", 60000);
  try {
    const res = await apiFetch("/api/graph/cycles");
    hideToast();
    if (!res.nodes_in_cycles) { showToast("Sin ciclos detectados."); return; }

    const ids  = res.sccs.flat().slice(0, 400);
    const subg = await apiFetch(buildSubgraphUrl(ids, false, 400));
    addToGraph(subg.nodes.map(n => subgNodes([n])[0]), subg.edges.map(edgeToLink));

    showInfoPanel(
      `${res.scc_count} ciclos — ${fmt(res.nodes_in_cycles)} nodos involucrados`,
      res.sccs.slice(0, 6).map((s, i) =>
        `Ciclo ${i + 1}: ${fmt(s.length)} nodos — ${s.slice(0, 2).join(", ")}`
      )
    );
  } catch (e) { hideToast(); showToast("Error: " + e.message); }
}

async function loadCrossDc() {
  if (!graphLoaded) { showToast("Grafo no cargado."); return; }
  const dc  = id("filter-dc").value || "";
  const url = dc
    ? `/api/graph/cross-datacenter?datacenter=${encodeURIComponent(dc)}`
    : "/api/graph/cross-datacenter";

  showToast("Cargando aristas cross-datacenter...", 60000);
  try {
    const edges = await apiFetch(url);
    hideToast();
    if (!edges.length) { showToast("Sin aristas cross-DC para ese filtro."); return; }

    const ids  = [...new Set(edges.flatMap(e => [e.source_id, e.target_id]))];
    const subg = await apiFetch(buildSubgraphUrl(ids, false, 400));
    addToGraph(subg.nodes.map(n => subgNodes([n])[0]), subg.edges.map(edgeToLink));

    showInfoPanel(
      `${fmt(edges.length)} aristas cross-datacenter` + (dc ? ` (${dc})` : ""),
      edges.slice(0, 12).map(e =>
        `[${e.source_dc}] → [${e.target_dc}]  ${e.source_id.split("::")[1] || ""} → ${e.target_id.split("::")[1] || ""}`
      )
    );
  } catch (e) { hideToast(); showToast("Error: " + e.message); }
}

async function doImpact(direction) {
  if (!selectedId) { showToast("Selecciona un job primero (click en un nodo)."); return; }
  const label = direction === "descendants" ? "descendientes" : "ancestros";
  showToast(`Cargando ${label}...`, 60000);
  try {
    const res  = await apiFetch(`/api/jobs/${encodeURIComponent(selectedId)}/impact?direction=${direction}`);
    hideToast();
    if (!res.count) { showToast(`Sin ${label}.`); return; }

    const subg = await apiFetch(buildSubgraphUrl([selectedId, ...res.jobs.slice(0, 400)], true, 400));
    addToGraph(subg.nodes.map(n => subgNodes([n])[0]), subg.edges.map(edgeToLink));

    // Actualizar colores
    res.jobs.forEach(jid => {
      const state = direction === "descendants" ? "descendant" : "ancestor";
      if (!highlightMap.has(jid) || highlightMap.get(jid) === "faded") {
        highlightMap.set(jid, state);
      }
    });
    refreshColors();
    showToast(`${fmt(res.count)} ${label} agregados.`);
  } catch (e) { hideToast(); showToast("Error: " + e.message); }
}

async function expandNeighbors() {
  if (!selectedId) { showToast("Selecciona un job primero."); return; }
  showToast("Expandiendo vecinos...", 60000);
  try {
    const subg = await apiFetch(buildSubgraphUrl([selectedId], true, 300));
    hideToast();
    const added = addToGraph(subg.nodes.map(n => subgNodes([n])[0]), subg.edges.map(edgeToLink));
    showToast(`${added} nodos nuevos agregados.`);
  } catch (e) { hideToast(); showToast("Error: " + e.message); }
}

// ---------------------------------------------------------------------------
// Panel de detalle
// ---------------------------------------------------------------------------

function showDetailLoading(jobname) {
  id("detail-title").textContent = jobname;
  id("detail-body").innerHTML = "<em>Cargando...</em>";
  id("detail-panel").classList.add("open");
}

function renderDetailPanel(job) {
  id("detail-title").textContent = job.jobname || job.job_id.split("::")[1];
  id("detail-body").innerHTML = `
    <table class="detail-table">
      <tr><td>Datacenter</td><td>${esc(job.datacenter || "")}</td></tr>
      <tr><td>Folder</td><td>${esc(job.folder || "")}</td></tr>
      <tr><td>Application</td><td>${esc(job.application || "")}</td></tr>
      <tr><td>Sub-appl.</td><td>${esc(job.sub_application || "")}</td></tr>
      <tr><td>NODEID</td><td>${esc(job.nodeid || "")}</td></tr>
      <tr><td>TASKTYPE</td><td>${esc(job.tasktype || "")}</td></tr>
      <tr><td>RUN_AS</td><td>${esc(job.run_as || "")}</td></tr>
      <tr><td>Critico</td><td class="${job.critical === '1' ? 'val-yes' : ''}">${job.critical === '1' ? 'SI' : 'No'}</td></tr>
      <tr><td>Virtual</td><td>${job.is_virtual ? 'Si' : 'No'}</td></tr>
    </table>`;
}

// ---------------------------------------------------------------------------
// Summary para poblar filtros
// ---------------------------------------------------------------------------

async function loadSummary() {
  try {
    const s = await apiFetch("/api/graph/summary");

    const dcSel = id("filter-dc");
    dcSel.innerHTML = '<option value="">Todos</option>';
    s.datacenters.forEach(({ name }) => {
      if (name === "EXTERNAL") return;
      const opt = document.createElement("option");
      opt.value = opt.textContent = name;
      dcSel.appendChild(opt);
    });

    const dl = id("app-list");
    dl.innerHTML = "";
    s.top_applications.forEach(({ name }) => {
      const opt = document.createElement("option");
      opt.value = name;
      dl.appendChild(opt);
    });
  } catch { /* no critico */ }
}

// ---------------------------------------------------------------------------
// Eventos UI
// ---------------------------------------------------------------------------

function bindUI() {
  id("btn-search").addEventListener("click", doSearch);
  id("btn-bottlenecks").addEventListener("click", loadBottlenecks);
  id("btn-cycles").addEventListener("click", loadCycles);
  id("btn-cross-dc").addEventListener("click", loadCrossDc);
  id("btn-impact-fwd").addEventListener("click", () => doImpact("descendants"));
  id("btn-impact-bwd").addEventListener("click", () => doImpact("ancestors"));
  id("btn-expand-neighbors").addEventListener("click", expandNeighbors);
  id("btn-reset-cam").addEventListener("click", () => Graph.cameraPosition({ x: 0, y: 0, z: 600 }, {x:0,y:0,z:0}, 1000));
  id("btn-clear-colors").addEventListener("click", () => { highlightMap.clear(); refreshColors(); });
  id("btn-clear-all").addEventListener("click", () => {
    graphData = { nodes: [], links: [] };
    loadedIds.clear(); loadedLinks.clear(); highlightMap.clear(); selectedId = null;
    Graph.graphData(graphData);
    id("detail-panel").classList.remove("open");
    id("info-panel").style.display = "none";
    updateNodeCountBadge();
  });
  id("detail-close").addEventListener("click", () => id("detail-panel").classList.remove("open"));
  id("info-close").addEventListener("click", () => id("info-panel").style.display = "none");

  ["filter-job", "filter-app"].forEach(fid => {
    id(fid).addEventListener("keydown", e => { if (e.key === "Enter") doSearch(); });
  });
}

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

function buildSubgraphUrl(ids, includeNeighbors = false, maxNodes = 500) {
  let url = `/api/graph/subgraph?include_neighbors=${includeNeighbors}&max_nodes=${maxNodes}`;
  ids.slice(0, 500).forEach(jid => { url += "&job_ids=" + encodeURIComponent(jid); });
  return url;
}

function showInfoPanel(title, lines) {
  id("info-content").innerHTML =
    `<h3>${esc(title)}</h3><ul>${lines.map(l => `<li>${esc(l)}</li>`).join("")}</ul>`;
  id("info-panel").style.display = "block";
}

function setStatus(type, text) {
  id("status-indicator").className = `status-dot ${type}`;
  id("status-text").textContent = text;
}

let _toastTimer = null;
function showToast(msg, ms = 3500) {
  if (_toastTimer) clearTimeout(_toastTimer);
  const el = id("toast");
  el.textContent = msg; el.style.display = "block";
  if (ms < 60000) _toastTimer = setTimeout(hideToast, ms);
}
function hideToast() {
  if (_toastTimer) { clearTimeout(_toastTimer); _toastTimer = null; }
  id("toast").style.display = "none";
}

async function safeFetch(url) {
  try { return await apiFetch(url); } catch { return null; }
}

async function apiFetch(path) {
  const r = await fetch(path);
  if (!r.ok) throw new Error(`${r.status} ${(await r.text()).slice(0, 80)}`);
  return r.json();
}

function fmt(n) { return Number(n).toLocaleString("es-CL"); }
function esc(s) { return String(s).replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;"); }
function id(s)  { return document.getElementById(s); }
