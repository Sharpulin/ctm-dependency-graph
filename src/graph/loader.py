"""
src/graph/loader.py
===================
GraphStore: singleton que mantiene el grafo NetworkX en memoria y coordina
la precarga de metricas costosas (betweenness) en un hilo de fondo.

Ciclo de vida tipico
---------------------
Al arrancar la app FastAPI:
    store = get_graph_store()
    store.load(nodes_path, edges_path)   # O(V+E) ~ 3-5 s
    # betweenness se calcula en background thread ~ 30-60 s

Despues:
    store.graph          -> nx.DiGraph listo
    store.betweenness    -> dict job_id -> float (None hasta que termina)
    store.stats_raw      -> dict con estadisticas del JSON de parseo
"""

from __future__ import annotations

import json
import logging
import threading
from pathlib import Path
from typing import Dict, List, Optional

import networkx as nx

logger = logging.getLogger(__name__)

# Semilla fija para reproducibilidad del betweenness aproximado
_BETWEENNESS_K = 200
_BETWEENNESS_SEED = 42


class GraphStore:
    """
    Almacen singleton del grafo de dependencias Control-M.

    Atributos publicos
    ------------------
    graph         : nx.DiGraph poblado tras load()
    betweenness   : dict job_id->float; None hasta que el thread termine
    is_loaded     : True si load() se completo sin errores
    stats_raw     : contenido de stats.json tal como fue parseado
    load_error    : mensaje de error si load() fallo, None si ok
    """

    def __init__(self) -> None:
        self.graph: nx.DiGraph = nx.DiGraph()
        self.betweenness: Optional[Dict[str, float]] = None
        self.is_loaded: bool = False
        self.stats_raw: Dict = {}
        self.load_error: Optional[str] = None
        self._lock = threading.Lock()

    # ------------------------------------------------------------------
    # Carga publica
    # ------------------------------------------------------------------

    def load(
        self,
        nodes_path: str | Path,
        edges_path: str | Path,
        stats_path: Optional[str | Path] = None,
    ) -> None:
        """
        Carga nodes.json y edges.json en el grafo NetworkX.
        Lanza el calculo de betweenness en un hilo separado.

        Puede llamarse de nuevo para recargar (hot-reload).
        """
        nodes_path = Path(nodes_path)
        edges_path = Path(edges_path)

        logger.info("Cargando grafo desde %s y %s", nodes_path, edges_path)

        try:
            with nodes_path.open(encoding="utf-8") as f:
                nodes: List[Dict] = json.load(f)
            with edges_path.open(encoding="utf-8") as f:
                edges: List[Dict] = json.load(f)
        except (OSError, json.JSONDecodeError) as exc:
            self.load_error = str(exc)
            logger.error("Error cargando grafo: %s", exc)
            return

        if stats_path:
            try:
                with Path(stats_path).open(encoding="utf-8") as f:
                    self.stats_raw = json.load(f)
            except (OSError, json.JSONDecodeError) as exc:
                logger.warning("No se pudo cargar stats: %s", exc)

        new_graph = self._build_graph(nodes, edges)

        with self._lock:
            self.graph = new_graph
            self.betweenness = None
            self.is_loaded = True
            self.load_error = None

        logger.info(
            "Grafo cargado: %d nodos, %d aristas",
            new_graph.number_of_nodes(),
            new_graph.number_of_edges(),
        )

        threading.Thread(
            target=self._compute_betweenness,
            args=(new_graph,),
            daemon=True,
            name="betweenness-worker",
        ).start()

    def reload(
        self,
        nodes_path: str | Path,
        edges_path: str | Path,
        stats_path: Optional[str | Path] = None,
    ) -> None:
        """Alias semantico de load(); util para endpoints de recarga."""
        self.load(nodes_path, edges_path, stats_path)

    # ------------------------------------------------------------------
    # Construccion interna
    # ------------------------------------------------------------------

    @staticmethod
    def _build_graph(nodes: List[Dict], edges: List[Dict]) -> nx.DiGraph:
        """Construye un DiGraph a partir de las listas de dicts del parser."""
        g = nx.DiGraph()

        for node in nodes:
            jid = node["job_id"]
            g.add_node(jid, **node)

        for edge in edges:
            g.add_edge(
                edge["source_id"],
                edge["target_id"],
                **{k: v for k, v in edge.items() if k not in ("source_id", "target_id")},
            )

        return g

    # ------------------------------------------------------------------
    # Betweenness en background
    # ------------------------------------------------------------------

    def _compute_betweenness(self, graph: nx.DiGraph) -> None:
        """
        Calcula betweenness centrality aproximada (k muestras, O(k*E)).
        Resultado se escribe atomicamente en self.betweenness.
        """
        logger.info(
            "Calculando betweenness centrality (k=%d, %d nodos)...",
            _BETWEENNESS_K,
            graph.number_of_nodes(),
        )
        try:
            result = nx.betweenness_centrality(
                graph,
                k=_BETWEENNESS_K,
                seed=_BETWEENNESS_SEED,
                normalized=True,
            )
            with self._lock:
                self.betweenness = result
            logger.info("Betweenness calculado para %d nodos.", len(result))
        except Exception as exc:  # pragma: no cover
            logger.error("Error calculando betweenness: %s", exc)


# ---------------------------------------------------------------------------
# Singleton global
# ---------------------------------------------------------------------------

_store: Optional[GraphStore] = None
_store_lock = threading.Lock()


def get_graph_store() -> GraphStore:
    """Retorna (o crea) el singleton GraphStore."""
    global _store
    if _store is None:
        with _store_lock:
            if _store is None:
                _store = GraphStore()
    return _store
