"""
src/graph/metrics.py
====================
Funciones puras de analisis sobre un nx.DiGraph de Control-M.

Todas las funciones reciben el grafo como primer argumento y retornan
dicts o listas serializables a JSON. No tienen efectos secundarios.

Complejidades indicadas para V=65K nodos, E=88K aristas.
"""

from __future__ import annotations

from typing import Dict, List, Optional

import networkx as nx


# ---------------------------------------------------------------------------
# Analisis de impacto
# ---------------------------------------------------------------------------

def impact_analysis(
    graph: nx.DiGraph,
    job_id: str,
    direction: str = "descendants",
    max_depth: Optional[int] = None,
) -> Dict:
    """
    Calcula el conjunto de jobs afectados por un job dado.

    direction:
      "descendants" -> jobs que NO pueden correr si job_id falla (impacto hacia adelante)
      "ancestors"   -> jobs que deben completar para que job_id pueda correr (dependencias previas)

    Complejidad: O(V + E) via BFS.

    Returns dict con:
      job_id, direction, count, jobs (lista de job_id)
    """
    if job_id not in graph:
        return {"job_id": job_id, "direction": direction, "count": 0, "jobs": [], "error": "job no encontrado"}

    if direction == "descendants":
        if max_depth is None:
            reachable = nx.descendants(graph, job_id)
        else:
            reachable = set(nx.descendants_at_distance(graph, job_id, 1))
            for d in range(2, max_depth + 1):
                reachable |= set(nx.descendants_at_distance(graph, job_id, d))
    else:
        if max_depth is None:
            reachable = nx.ancestors(graph, job_id)
        else:
            rev = graph.reverse(copy=False)
            reachable = set(nx.descendants_at_distance(rev, job_id, 1))
            for d in range(2, max_depth + 1):
                reachable |= set(nx.descendants_at_distance(rev, job_id, d))

    return {
        "job_id": job_id,
        "direction": direction,
        "count": len(reachable),
        "jobs": sorted(reachable),
    }


# ---------------------------------------------------------------------------
# Metricas de grado
# ---------------------------------------------------------------------------

def degree_stats(graph: nx.DiGraph, job_id: str) -> Dict:
    """
    Retorna in-degree y out-degree de un job.

    in-degree  -> cuantos jobs deben terminar antes que este (cola de espera)
    out-degree -> cuantos jobs dependen directamente de este (fan-out)

    Complejidad: O(1).
    """
    if job_id not in graph:
        return {"job_id": job_id, "error": "job no encontrado"}
    return {
        "job_id": job_id,
        "in_degree": graph.in_degree(job_id),
        "out_degree": graph.out_degree(job_id),
        "predecessors": list(graph.predecessors(job_id)),
        "successors": list(graph.successors(job_id)),
    }


# ---------------------------------------------------------------------------
# Cuellos de botella
# ---------------------------------------------------------------------------

def bottleneck_scores(
    graph: nx.DiGraph,
    betweenness: Optional[Dict[str, float]],
    top_n: int = 50,
) -> List[Dict]:
    """
    Clasifica los jobs con mayor riesgo de ser cuello de botella.

    Criterio combinado (todos normalizados 0-1):
      score = 0.4 * betweenness + 0.35 * out_degree_norm + 0.25 * in_degree_norm

    Si betweenness no esta disponible aun, usa solo grados (pesos ajustados).

    Complejidad: O(V) sobre datos ya calculados.

    Returns lista de dicts ordenada por score desc.
    """
    if graph.number_of_nodes() == 0:
        return []

    max_in  = max((d for _, d in graph.in_degree()),  default=1) or 1
    max_out = max((d for _, d in graph.out_degree()), default=1) or 1
    max_btw = max(betweenness.values(), default=1) or 1 if betweenness else 1

    results = []
    for node in graph.nodes():
        ind  = graph.in_degree(node)
        outd = graph.out_degree(node)
        btw  = (betweenness.get(node, 0) / max_btw) if betweenness else None

        if btw is not None:
            score = 0.40 * btw + 0.35 * (outd / max_out) + 0.25 * (ind / max_in)
        else:
            score = 0.60 * (outd / max_out) + 0.40 * (ind / max_in)

        attrs = graph.nodes[node]
        results.append({
            "job_id": node,
            "jobname": attrs.get("jobname", ""),
            "datacenter": attrs.get("datacenter", ""),
            "application": attrs.get("application", ""),
            "in_degree": ind,
            "out_degree": outd,
            "betweenness": betweenness.get(node) if betweenness else None,
            "score": round(score, 6),
        })

    results.sort(key=lambda x: x["score"], reverse=True)
    return results[:top_n]


# ---------------------------------------------------------------------------
# Deteccion de ciclos
# ---------------------------------------------------------------------------

def jobs_in_cycles(graph: nx.DiGraph) -> Dict:
    """
    Retorna los nodos que pertenecen a ciclos reales (SCC > 1 nodo).

    Usa nx.strongly_connected_components (Tarjan interno de NetworkX).
    Complejidad: O(V + E).

    Returns dict con:
      scc_count, nodes_in_cycles, sccs (lista de listas, ordenadas por tamano desc)
    """
    sccs = [
        sorted(scc)
        for scc in nx.strongly_connected_components(graph)
        if len(scc) > 1
    ]
    sccs.sort(key=len, reverse=True)
    all_nodes = [n for scc in sccs for n in scc]

    return {
        "scc_count": len(sccs),
        "nodes_in_cycles": len(all_nodes),
        "sccs": sccs,
    }


# ---------------------------------------------------------------------------
# Busqueda de jobs
# ---------------------------------------------------------------------------

def search_jobs(
    graph: nx.DiGraph,
    *,
    jobname: Optional[str] = None,
    application: Optional[str] = None,
    datacenter: Optional[str] = None,
    nodeid: Optional[str] = None,
    limit: int = 200,
) -> List[Dict]:
    """
    Filtra jobs por atributos (busqueda case-insensitive por substring).

    Complejidad: O(V).
    """
    results = []
    jname_q  = jobname.upper()       if jobname       else None
    app_q    = application.upper()   if application   else None
    dc_q     = datacenter.upper()    if datacenter    else None
    nodeid_q = nodeid.upper()        if nodeid        else None

    for node, attrs in graph.nodes(data=True):
        if jname_q  and jname_q  not in attrs.get("jobname", "").upper():
            continue
        if app_q    and app_q    not in attrs.get("application", "").upper():
            continue
        if dc_q     and dc_q     not in attrs.get("datacenter", "").upper():
            continue
        if nodeid_q and nodeid_q not in attrs.get("nodeid", "").upper():
            continue
        results.append({"job_id": node, **attrs})
        if len(results) >= limit:
            break

    return results


# ---------------------------------------------------------------------------
# Caminos entre jobs
# ---------------------------------------------------------------------------

def path_between(
    graph: nx.DiGraph,
    source_id: str,
    target_id: str,
    max_paths: int = 5,
) -> Dict:
    """
    Encuentra hasta max_paths caminos simples entre source y target.

    Complejidad: O(paths * V) en el peor caso; acotado por max_paths.

    Returns dict con paths (lista de listas de job_id) y shortest_path.
    """
    if source_id not in graph:
        return {"error": f"source '{source_id}' no encontrado"}
    if target_id not in graph:
        return {"error": f"target '{target_id}' no encontrado"}

    try:
        shortest = nx.shortest_path(graph, source_id, target_id)
    except nx.NetworkXNoPath:
        return {"source": source_id, "target": target_id, "paths": [], "shortest_path": None}
    except nx.NodeNotFound as exc:
        return {"error": str(exc)}

    all_paths = []
    try:
        gen = nx.all_simple_paths(graph, source_id, target_id, cutoff=20)
        for p in gen:
            all_paths.append(p)
            if len(all_paths) >= max_paths:
                break
    except Exception:
        all_paths = [shortest]

    return {
        "source": source_id,
        "target": target_id,
        "shortest_path": shortest,
        "shortest_length": len(shortest) - 1,
        "paths": all_paths,
    }


# ---------------------------------------------------------------------------
# Aristas cross-datacenter
# ---------------------------------------------------------------------------

def cross_dc_edges(graph: nx.DiGraph, datacenter: Optional[str] = None) -> List[Dict]:
    """
    Retorna aristas que cruzan fronteras de datacenter.

    Si datacenter se especifica, filtra solo las aristas que involucran ese DC.
    Complejidad: O(E).
    """
    results = []
    for src, tgt, data in graph.edges(data=True):
        if not data.get("cross_datacenter"):
            continue
        src_dc = src.split("::")[0]
        tgt_dc = tgt.split("::")[0]
        if datacenter and datacenter.upper() not in (src_dc.upper(), tgt_dc.upper()):
            continue
        results.append({
            "source_id": src,
            "target_id": tgt,
            "source_dc": src_dc,
            "target_dc": tgt_dc,
            "condition_name": data.get("condition_name", ""),
            "condition_type": data.get("condition_type", ""),
        })
    return results
