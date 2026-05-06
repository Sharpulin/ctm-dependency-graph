"""
src/api/routers/graph.py
========================
Endpoints de nivel de grafo: carga, estadisticas, ciclos,
cuellos de botella, rutas, aristas cross-datacenter, subgrafo.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query

from src.api.schemas import (
    BottleneckResult,
    CrossDcEdge,
    CycleResult,
    GraphStats,
    LoadRequest,
    LoadResult,
    PathResult,
)
from src.graph import loader as graph_loader
from src.graph import metrics

router = APIRouter(prefix="/api/graph", tags=["graph"])


def _require_graph():
    """Retorna el store cargado o lanza 503."""
    store = graph_loader.get_graph_store()
    if not store.is_loaded:
        raise HTTPException(
            status_code=503,
            detail="Grafo no cargado. Llama POST /api/graph/load primero.",
        )
    return store


# ---------------------------------------------------------------------------
# POST /api/graph/load
# ---------------------------------------------------------------------------

@router.post("/load", response_model=LoadResult, summary="Cargar o recargar el grafo")
def load_graph(body: LoadRequest) -> LoadResult:
    """
    Carga (o recarga) el grafo desde los archivos JSON generados por el parser.
    El calculo de betweenness se ejecuta en background tras la carga.
    """
    store = graph_loader.get_graph_store()
    store.load(body.nodes_path, body.edges_path, body.stats_path)

    if store.load_error:
        return LoadResult(loaded=False, nodes=0, edges=0, error=store.load_error)

    return LoadResult(
        loaded=True,
        nodes=store.graph.number_of_nodes(),
        edges=store.graph.number_of_edges(),
    )


# ---------------------------------------------------------------------------
# GET /api/graph/stats
# ---------------------------------------------------------------------------

@router.get("/stats", response_model=GraphStats, summary="Estado del grafo en memoria")
def graph_stats() -> GraphStats:
    """Retorna tamano del grafo y si betweenness ya esta disponible."""
    store = graph_loader.get_graph_store()
    return GraphStats(
        loaded=store.is_loaded,
        betweenness_ready=store.betweenness is not None,
        nodes=store.graph.number_of_nodes() if store.is_loaded else 0,
        edges=store.graph.number_of_edges() if store.is_loaded else 0,
        parse_stats=store.stats_raw or None,
    )


# ---------------------------------------------------------------------------
# GET /api/graph/summary
# ---------------------------------------------------------------------------

@router.get("/summary", summary="Resumen por datacenter y aplicacion")
def graph_summary() -> Dict[str, Any]:
    """
    Retorna conteos agrupados por datacenter y las aplicaciones mas frecuentes.
    Util para poblar filtros en la UI.
    """
    store = _require_graph()
    g = store.graph

    dc_counts: Dict[str, int] = {}
    app_counts: Dict[str, int] = {}

    for _, attrs in g.nodes(data=True):
        dc = attrs.get("datacenter", "")
        app = attrs.get("application", "")
        if dc:
            dc_counts[dc] = dc_counts.get(dc, 0) + 1
        if app:
            app_counts[app] = app_counts.get(app, 0) + 1

    top_apps = sorted(app_counts.items(), key=lambda x: -x[1])[:30]

    return {
        "datacenters": [
            {"name": dc, "count": cnt}
            for dc, cnt in sorted(dc_counts.items(), key=lambda x: -x[1])
        ],
        "top_applications": [
            {"name": app, "count": cnt} for app, cnt in top_apps
        ],
    }


# ---------------------------------------------------------------------------
# GET /api/graph/subgraph
# ---------------------------------------------------------------------------

@router.get("/subgraph", summary="Subgrafo para un conjunto de jobs")
def subgraph(
    job_ids: List[str] = Query(
        description="Lista de job_ids a incluir. Formato: DATACENTER::JOBNAME"
    ),
    include_neighbors: bool = Query(
        default=False,
        description="Si True, incluye vecinos directos de cada job_id",
    ),
    max_nodes: int = Query(
        default=500, ge=1, le=1000,
        description="Limite de nodos en la respuesta",
    ),
) -> Dict[str, Any]:
    """
    Retorna nodos y aristas para un subconjunto del grafo.

    Incluye todas las aristas entre los nodos solicitados.
    Si include_neighbors=True, agrega tambien los vecinos directos de cada nodo.

    Uso tipico: resultado de /api/jobs/search -> /api/graph/subgraph
    """
    store = _require_graph()
    g = store.graph

    node_set = set(job_ids)

    if include_neighbors:
        extra = set()
        for jid in job_ids:
            if jid in g:
                extra.update(g.predecessors(jid))
                extra.update(g.successors(jid))
        node_set.update(extra)

    # Limitar
    truncated = False
    if len(node_set) > max_nodes:
        node_set = set(list(node_set)[:max_nodes])
        truncated = True

    nodes_out = []
    for nid in node_set:
        if nid in g:
            nodes_out.append({"job_id": nid, **g.nodes[nid]})
        else:
            # Nodo pedido pero no en el grafo
            nodes_out.append({"job_id": nid, "jobname": nid.split("::")[-1],
                               "datacenter": nid.split("::")[0]})

    edges_out = []
    for src, tgt, data in g.edges(data=True):
        if src in node_set and tgt in node_set:
            edges_out.append({"source_id": src, "target_id": tgt, **data})

    return {
        "nodes": nodes_out,
        "edges": edges_out,
        "truncated": truncated,
        "total_requested": len(job_ids),
        "nodes_returned": len(nodes_out),
        "edges_returned": len(edges_out),
    }


# ---------------------------------------------------------------------------
# GET /api/graph/bottlenecks
# ---------------------------------------------------------------------------

@router.get(
    "/bottlenecks",
    response_model=BottleneckResult,
    summary="Ranking de cuellos de botella",
)
def bottlenecks(
    top_n: int = Query(default=50, ge=1, le=500, description="Cantidad de resultados"),
) -> BottleneckResult:
    """
    Retorna los jobs con mayor riesgo de ser cuello de botella.
    Si betweenness_ready es False, el score usa solo grados (in/out-degree).
    """
    store = _require_graph()
    entries = metrics.bottleneck_scores(store.graph, store.betweenness, top_n=top_n)
    return BottleneckResult(
        betweenness_ready=store.betweenness is not None,
        entries=entries,
    )


# ---------------------------------------------------------------------------
# GET /api/graph/cycles
# ---------------------------------------------------------------------------

@router.get("/cycles", response_model=CycleResult, summary="Ciclos detectados")
def cycles() -> CycleResult:
    """
    Retorna las SCCs con ciclos reales (mas de un nodo).
    Complejidad O(V+E), puede tardar 2-3 s en el grafo completo.
    """
    store = _require_graph()
    result = metrics.jobs_in_cycles(store.graph)
    return CycleResult(**result)


# ---------------------------------------------------------------------------
# GET /api/graph/paths
# ---------------------------------------------------------------------------

@router.get("/paths", response_model=PathResult, summary="Caminos entre dos jobs")
def paths(
    source: str = Query(description="job_id origen  ej. PROD_BCO::JOB001"),
    target: str = Query(description="job_id destino ej. PROD_BCO::JOB002"),
    max_paths: int = Query(default=5, ge=1, le=20),
) -> PathResult:
    """Encuentra hasta max_paths caminos simples entre source y target."""
    store = _require_graph()
    result = metrics.path_between(store.graph, source, target, max_paths=max_paths)
    return PathResult(**result)


# ---------------------------------------------------------------------------
# GET /api/graph/cross-datacenter
# ---------------------------------------------------------------------------

@router.get(
    "/cross-datacenter",
    response_model=List[CrossDcEdge],
    summary="Aristas que cruzan fronteras de datacenter",
)
def cross_datacenter(
    datacenter: Optional[str] = Query(
        default=None,
        description="Filtrar por datacenter (ej. PROD_BCO)",
    )
) -> List[CrossDcEdge]:
    """Retorna aristas cross-datacenter, opcionalmente filtradas."""
    store = _require_graph()
    result = metrics.cross_dc_edges(store.graph, datacenter=datacenter)
    return result

