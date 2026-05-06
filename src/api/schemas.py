"""
src/api/schemas.py
==================
Modelos Pydantic v2 para las respuestas de la API REST.

Todos los modelos usan model_config con populate_by_name=True para
compatibilidad con los dicts producidos por las funciones de metrics.py.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field


# ---------------------------------------------------------------------------
# Configuracion base compartida
# ---------------------------------------------------------------------------

class _Base(BaseModel):
    model_config = ConfigDict(populate_by_name=True)


# ---------------------------------------------------------------------------
# Job / Nodo
# ---------------------------------------------------------------------------

class JobDetail(_Base):
    """Atributos completos de un nodo del grafo."""

    job_id: str
    jobname: str
    datacenter: str
    folder: str = ""
    application: str = ""
    sub_application: str = ""
    nodeid: str = ""
    tasktype: str = ""
    critical: str = "0"
    run_as: str = ""
    is_virtual: bool = False


class JobNeighbors(_Base):
    """Job con sus vecinos directos (un salto)."""

    job_id: str
    in_degree: int
    out_degree: int
    predecessors: List[str]
    successors: List[str]


class JobSearchResult(_Base):
    """Resultado de busqueda de jobs."""

    job_id: str
    jobname: str
    datacenter: str
    application: str = ""
    sub_application: str = ""
    nodeid: str = ""
    is_virtual: bool = False


# ---------------------------------------------------------------------------
# Impacto
# ---------------------------------------------------------------------------

class ImpactResult(_Base):
    """Resultado de analisis de impacto transitivo."""

    job_id: str
    direction: str = Field(description="'descendants' o 'ancestors'")
    count: int
    jobs: List[str]
    error: Optional[str] = None


# ---------------------------------------------------------------------------
# Cuellos de botella
# ---------------------------------------------------------------------------

class BottleneckEntry(_Base):
    job_id: str
    jobname: str
    datacenter: str
    application: str = ""
    in_degree: int
    out_degree: int
    betweenness: Optional[float] = None
    score: float


class BottleneckResult(_Base):
    betweenness_ready: bool = Field(
        description="False si betweenness aun se esta calculando"
    )
    entries: List[BottleneckEntry]


# ---------------------------------------------------------------------------
# Ciclos
# ---------------------------------------------------------------------------

class CycleResult(_Base):
    scc_count: int
    nodes_in_cycles: int
    sccs: List[List[str]]


# ---------------------------------------------------------------------------
# Caminos
# ---------------------------------------------------------------------------

class PathResult(_Base):
    source: str
    target: str
    shortest_path: Optional[List[str]] = None
    shortest_length: Optional[int] = None
    paths: List[List[str]] = []
    error: Optional[str] = None


# ---------------------------------------------------------------------------
# Aristas cross-datacenter
# ---------------------------------------------------------------------------

class CrossDcEdge(_Base):
    source_id: str
    target_id: str
    source_dc: str
    target_dc: str
    condition_name: str
    condition_type: str


# ---------------------------------------------------------------------------
# Carga / estadisticas del grafo
# ---------------------------------------------------------------------------

class LoadRequest(_Base):
    nodes_path: str = Field(default="data/graph/nodes.json")
    edges_path: str = Field(default="data/graph/edges.json")
    stats_path: Optional[str] = Field(default="data/graph/stats.json")


class LoadResult(_Base):
    loaded: bool
    nodes: int
    edges: int
    error: Optional[str] = None


class GraphStats(_Base):
    """Estadisticas del grafo actualmente cargado en memoria."""

    loaded: bool
    betweenness_ready: bool
    nodes: int
    edges: int
    parse_stats: Optional[Dict[str, Any]] = None
