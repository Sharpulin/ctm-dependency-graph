"""
src/parser/models.py
====================
Modelos de datos del grafo Control-M.

Todos los dataclasses son serializables con dataclasses.asdict().
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List


# ---------------------------------------------------------------------------
# Tipos de condicion (constantes de modulo)
# ---------------------------------------------------------------------------

CTYPE_A_TO_B   = "A-TO-B"
CTYPE_JOBNAME  = "JOBNAME"
CTYPE_ENDED    = "JOBNAME-ENDED"
CTYPE_EXTERNAL = "external"


# ---------------------------------------------------------------------------
# Dataclasses
# ---------------------------------------------------------------------------

@dataclass
class JobNode:
    """Nodo del grafo: un job de Control-M o una fuente externa virtual."""

    job_id: str          # "DATACENTER::JOBNAME" - clave global unica
    jobname: str
    datacenter: str
    folder: str
    application: str
    sub_application: str
    nodeid: str
    tasktype: str
    critical: str
    run_as: str
    is_virtual: bool = False  # True = fuente externa no definida en los XML


@dataclass
class DependencyEdge:
    """
    Arista dirigida source_id -> target_id.

    Semantica: target no puede iniciar hasta que source complete
    y deposite la condicion nombrada en el sistema de Control-M.
    El campo and_or refleja el atributo AND_OR del INCOND original:
      "A" = esta condicion se requiere junto con todas las demas (AND)
      "O" = basta con que esta condicion se cumpla (OR)
    Para analisis estructural de caminos, se tratan todas como AND.
    """

    edge_id: str
    source_id: str
    target_id: str
    condition_name: str
    condition_type: str   # uno de los CTYPE_* definidos arriba
    odate: str
    and_or: str
    cross_datacenter: bool


@dataclass
class ParseStats:
    """Metricas de parseo y consistencia del grafo."""

    files_processed: int = 0
    files_with_errors: int = 0
    jobs_total: int = 0
    folders_total: int = 0
    inconds_total: int = 0
    outconds_total: int = 0
    edges_total: int = 0
    edges_a_to_b: int = 0
    edges_jobname: int = 0
    edges_ended: int = 0
    edges_external: int = 0
    edges_cross_datacenter: int = 0
    virtual_nodes: int = 0
    conditions_unresolved: int = 0
    nodes_in_cycles: int = 0
    sccs_with_cycles: int = 0
    nodes_downstream_of_cycles: int = 0
    cycles_sample: List[str] = field(default_factory=list)
    xml_errors: List[str] = field(default_factory=list)
    unresolved_sample: List[Dict] = field(default_factory=list)
