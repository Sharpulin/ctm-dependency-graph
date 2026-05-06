"""
src/api/routers/jobs.py
=======================
Endpoints centrados en un job individual: detalle, vecinos, impacto y busqueda.
"""

from __future__ import annotations

from typing import List, Optional

from fastapi import APIRouter, HTTPException, Path, Query

from src.api.schemas import ImpactResult, JobDetail, JobNeighbors, JobSearchResult
from src.graph import loader as graph_loader
from src.graph import metrics

router = APIRouter(prefix="/api/jobs", tags=["jobs"])


def _require_graph():
    store = graph_loader.get_graph_store()
    if not store.is_loaded:
        raise HTTPException(
            status_code=503,
            detail="Grafo no cargado. Llama POST /api/graph/load primero.",
        )
    return store


def _get_node_or_404(store, job_id: str) -> dict:
    if job_id not in store.graph:
        raise HTTPException(status_code=404, detail=f"Job '{job_id}' no encontrado")
    return store.graph.nodes[job_id]


# ---------------------------------------------------------------------------
# GET /api/jobs/search   (DEBE estar antes de los path-params)
# ---------------------------------------------------------------------------

@router.get(
    "/search",
    response_model=List[JobSearchResult],
    summary="Buscar jobs por atributo",
)
def search(
    jobname: Optional[str] = Query(default=None, description="Substring del JOBNAME"),
    application: Optional[str] = Query(default=None, description="Substring de APPLICATION"),
    datacenter: Optional[str] = Query(default=None, description="Substring del DATACENTER"),
    nodeid: Optional[str] = Query(default=None, description="Substring del NODEID"),
    limit: int = Query(default=100, ge=1, le=500),
) -> List[JobSearchResult]:
    """Busqueda case-insensitive por substring en atributos del job."""
    store = _require_graph()
    if not any([jobname, application, datacenter, nodeid]):
        raise HTTPException(
            status_code=422,
            detail="Se requiere al menos un criterio: jobname, application, datacenter o nodeid.",
        )
    results = metrics.search_jobs(
        store.graph,
        jobname=jobname,
        application=application,
        datacenter=datacenter,
        nodeid=nodeid,
        limit=limit,
    )
    return results


# ---------------------------------------------------------------------------
# Rutas con sufix fijo   (DEBEN estar antes del catch-all /{job_id:path})
# ---------------------------------------------------------------------------

@router.get(
    "/{job_id:path}/neighbors",
    response_model=JobNeighbors,
    summary="Vecinos directos de un job (un salto)",
)
def neighbors(
    job_id: str = Path(description="job_id completo"),
) -> JobNeighbors:
    """Retorna predecessors y successors inmediatos."""
    store = _require_graph()
    _get_node_or_404(store, job_id)
    result = metrics.degree_stats(store.graph, job_id)
    return JobNeighbors(**result)


@router.get(
    "/{job_id:path}/impact",
    response_model=ImpactResult,
    summary="Analisis de impacto transitivo",
)
def impact(
    job_id: str = Path(description="job_id completo"),
    direction: str = Query(
        default="descendants",
        description="'descendants' (impacto hacia adelante) o 'ancestors' (dependencias previas)",
    ),
    max_depth: Optional[int] = Query(
        default=None,
        ge=1,
        le=50,
        description="Profundidad maxima de busqueda (None = sin limite)",
    ),
) -> ImpactResult:
    """
    Calcula el conjunto transitivo de jobs afectados por job_id.

    direction='descendants': jobs que NO pueden correr si job_id falla.
    direction='ancestors': jobs que deben completar para que job_id pueda correr.
    """
    if direction not in ("descendants", "ancestors"):
        raise HTTPException(
            status_code=422,
            detail="direction debe ser 'descendants' o 'ancestors'",
        )
    store = _require_graph()
    _get_node_or_404(store, job_id)
    result = metrics.impact_analysis(
        store.graph, job_id, direction=direction, max_depth=max_depth
    )
    return ImpactResult(**result)


# ---------------------------------------------------------------------------
# GET /api/jobs/{job_id}   (catch-all — DEBE ser el ultimo)
# ---------------------------------------------------------------------------

@router.get(
    "/{job_id:path}",
    response_model=JobDetail,
    summary="Detalle de un job",
)
def get_job(
    job_id: str = Path(description="job_id completo ej. PROD_BCO::JOB001"),
) -> JobDetail:
    """Retorna todos los atributos del job."""
    store = _require_graph()
    attrs = _get_node_or_404(store, job_id)
    return JobDetail(job_id=job_id, **attrs)
