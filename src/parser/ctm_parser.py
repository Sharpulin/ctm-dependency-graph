"""
src/parser/ctm_parser.py
========================
Parser de mallas Control-M exportadas como XML (formato DEFTABLE).

Produce colecciones serializables a JSON:
  - nodes : lista de JobNode (jobs reales + nodos virtuales para fuentes externas)
  - edges : lista de DependencyEdge (dependencias dirigidas)
  - stats : ParseStats con contadores y diagnosticos de consistencia

Patrones de condicion soportados
---------------------------------
A-TO-B    : nombre contiene "-TO-"  ej. "GCFIFCL-CBFCBA0364-TO-ACC00001AHE"
JOBNAME   : nombre coincide con el JOBNAME del job productor  ej. "AFTCFA0001"
ENDED     : nombre = JOBNAME + "-ENDED"  ej. "ACC00001AHE-ENDED"
external  : fuente no encontrada en ningun XML -> nodo virtual EXTERNAL::* creado

Dependencias externas (solo biblioteca estandar):
  xml.etree.ElementTree, json, os, re, logging, collections, dataclasses, typing
"""

from __future__ import annotations

import json
import logging
import os
import sys
from collections import defaultdict, deque
from dataclasses import asdict
from typing import Dict, List, Optional, Tuple
from xml.etree import ElementTree as ET

from .models import (
    CTYPE_A_TO_B,
    CTYPE_ENDED,
    CTYPE_EXTERNAL,
    CTYPE_JOBNAME,
    DependencyEdge,
    JobNode,
    ParseStats,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Funciones auxiliares
# ---------------------------------------------------------------------------

def _job_id(datacenter: str, jobname: str) -> str:
    """Construye la clave global unica de un job."""
    return f"{datacenter}::{jobname}"


def _classify(cond_name: str) -> Tuple[str, Optional[str], Optional[str]]:
    """
    Clasifica el nombre de una condicion e infiere los jobs involucrados.

    Usa rfind para manejar nombres de jobs con guiones (ej. GCFIFCL-CBFCBA0364).

    Returns:
        (ctype, source_jobname_or_None, target_jobname_or_None)
    """
    idx = cond_name.rfind("-TO-")
    if 0 < idx < len(cond_name) - 4:
        return CTYPE_A_TO_B, cond_name[:idx], cond_name[idx + 4:]
    if cond_name.endswith("-ENDED") and len(cond_name) > 6:
        return CTYPE_ENDED, cond_name[:-6], None
    return CTYPE_JOBNAME, cond_name, None


# ---------------------------------------------------------------------------
# Parser principal
# ---------------------------------------------------------------------------

class CtmGraphParser:
    """
    Parser de mallas Control-M en formato XML DEFTABLE.

    Proceso en dos pasadas:
      Pasada 1 - Extraccion: lee todos los XML, construye el registro de
                 jobs y el mapa de productores de condiciones (OUTCOND SIGN="+").
                 Los OUTCOND con SIGN="-" se ignoran: son limpieza de tokens,
                 no nuevas dependencias.
      Pasada 2 - Resolucion: para cada INCOND de cada job, determina el
                 job productor y crea la arista dirigida correspondiente.

    Uso::

        parser = CtmGraphParser()
        parser.parse_directory("/ruta/a/xmls")
        nodes = parser.nodes_as_dicts()   # serializable a JSON
        edges = parser.edges_as_dicts()   # serializable a JSON
        stats = parser.stats
    """

    def __init__(self) -> None:
        self._nodes: Dict[str, JobNode] = {}
        self._edges: Dict[str, DependencyEdge] = {}
        # cond_name -> [job_ids que la producen con SIGN="+"]
        self._producers: Dict[str, List[str]] = defaultdict(list)
        # job_id -> [(cond_name, odate, and_or)]
        self._pending_inconds: Dict[str, List[Tuple[str, str, str]]] = defaultdict(list)
        self.stats = ParseStats()

    # ---- API publica ----

    def parse_directory(self, directory: str) -> None:
        """
        Parsea todos los archivos .xml en el directorio indicado (no recursivo).
        Llama internamente a parse_files tras enumerar los .xml encontrados.
        """
        xml_files = sorted(
            os.path.join(directory, f)
            for f in os.listdir(directory)
            if f.lower().endswith(".xml")
            and os.path.isfile(os.path.join(directory, f))
        )
        if not xml_files:
            logger.warning("No se encontraron archivos .xml en: %s", directory)
        self.parse_files(xml_files)

    def parse_files(self, paths: List[str]) -> None:
        """
        Parsea una lista explicita de archivos XML.
        Ejecuta las dos pasadas en orden: extraccion y luego resolucion.
        """
        for path in paths:
            self._parse_file(path)
        self._resolve_all()
        self._detect_cycles()

    def nodes_as_dicts(self) -> List[Dict]:
        """Retorna nodos como lista de dicts JSON-serializables."""
        return [asdict(n) for n in self._nodes.values()]

    def edges_as_dicts(self) -> List[Dict]:
        """Retorna aristas como lista de dicts JSON-serializables."""
        return [asdict(e) for e in self._edges.values()]

    # ---- Pasada 1: extraccion ----

    def _parse_file(self, path: str) -> None:
        """Lee un archivo XML; registra error sin abortar si esta malformado."""
        try:
            tree = ET.parse(path)
        except ET.ParseError as exc:
            msg = f"{path}: {exc}"
            logger.error("XML malformado - %s", msg)
            self.stats.xml_errors.append(msg)
            self.stats.files_with_errors += 1
            return

        self.stats.files_processed += 1
        root = tree.getroot()

        for folder in root.iter("FOLDER"):
            dc = folder.get("DATACENTER", "UNKNOWN")
            fn = folder.get("FOLDER_NAME", "UNKNOWN")
            self.stats.folders_total += 1
            for job_elem in folder.findall("JOB"):
                self._process_job(job_elem, dc, fn)

    def _process_job(self, elem: ET.Element, dc: str, folder: str) -> None:
        """Extrae atributos de un JOB y registra sus condiciones."""
        jobname = elem.get("JOBNAME", "").strip()
        if not jobname:
            logger.debug("JOB sin JOBNAME en %s/%s - omitido", dc, folder)
            return

        jid = _job_id(dc, jobname)
        self._nodes[jid] = JobNode(
            job_id=jid,
            jobname=jobname,
            datacenter=dc,
            folder=folder,
            application=elem.get("APPLICATION", ""),
            sub_application=elem.get("SUB_APPLICATION", ""),
            nodeid=elem.get("NODEID", ""),
            tasktype=elem.get("TASKTYPE", ""),
            critical=elem.get("CRITICAL", "0"),
            run_as=elem.get("RUN_AS", ""),
        )
        self.stats.jobs_total += 1

        for oc in elem.findall("OUTCOND"):
            self.stats.outconds_total += 1
            name = oc.get("NAME", "").strip()
            # SIGN="-" son limpiezas de token consumido, no crean dependencias
            if name and oc.get("SIGN", "+") == "+":
                self._producers[name].append(jid)

        for ic in elem.findall("INCOND"):
            self.stats.inconds_total += 1
            name = ic.get("NAME", "").strip()
            if name:
                self._pending_inconds[jid].append(
                    (name, ic.get("ODATE", "ODAT"), ic.get("AND_OR", "A"))
                )

    # ---- Pasada 2: resolucion ----

    def _resolve_all(self) -> None:
        """Itera todos los INCONDs pendientes y crea aristas."""
        for target_id, incond_list in self._pending_inconds.items():
            target_dc = target_id.split("::")[0]
            for cond_name, odate, and_or in incond_list:
                sources = self._resolve_condition(cond_name, target_dc)
                if not sources:
                    self.stats.conditions_unresolved += 1
                    if len(self.stats.unresolved_sample) < 50:
                        self.stats.unresolved_sample.append(
                            {"target": target_id, "condition": cond_name}
                        )
                else:
                    for src_id, ctype in sources:
                        self._add_edge(src_id, target_id, cond_name, ctype, odate, and_or)

    def _resolve_condition(
        self, cond_name: str, target_dc: str
    ) -> List[Tuple[str, str]]:
        """
        Determina el/los job(s) productores de una condicion.

        Estrategia (en orden):
        1. Buscar en _producers (cubre todos los patrones internos).
           Si hay multiples productores, priorizar los del mismo datacenter
           que el target para evitar aristas cross-DC falsas por colision de nombres.
        2. Si no encontrado, clasificar el nombre y buscar por JOBNAME:
           a. Primero en el mismo datacenter (target_dc).
           b. Solo si no hay resultado, expandir a todos los datacenters.
           Esto evita ciclos falsos causados por jobs homonimos en distintos servidores.
        3. A-TO-B sin resolver: crear nodo virtual EXTERNAL::source_jobname.
        4. Sin resultado: condicion no resuelta.

        Returns:
            Lista de (job_id, condition_type). Vacia si no se resuelve.
        """
        if cond_name in self._producers:
            ctype, _, _ = _classify(cond_name)
            all_producers = self._producers[cond_name]
            # Preferir productores en el mismo datacenter para evitar cross-DC falso
            same_dc = [s for s in all_producers if s.startswith(f"{target_dc}::")]
            chosen = same_dc if same_dc else all_producers
            return [(src, ctype) for src in chosen]

        ctype, source_name, _ = _classify(cond_name)

        if source_name:
            # Paso a: mismo datacenter primero
            same_dc_key = _job_id(target_dc, source_name)
            if same_dc_key in self._nodes and not self._nodes[same_dc_key].is_virtual:
                return [(same_dc_key, ctype)]
            # Paso b: otros datacenters solo si no esta en el mismo
            other_dc = [
                jid for jid in self._nodes
                if jid.endswith(f"::{source_name}")
                and not jid.startswith(f"{target_dc}::")
                and not self._nodes[jid].is_virtual
            ]
            if other_dc:
                return [(c, ctype) for c in other_dc]

        # Solo A-TO-B sin resolver crea nodo virtual (fuente definitivamente externa)
        if ctype == CTYPE_A_TO_B and source_name:
            vid = _job_id("EXTERNAL", source_name)
            if vid not in self._nodes:
                self._nodes[vid] = JobNode(
                    job_id=vid,
                    jobname=source_name,
                    datacenter="EXTERNAL",
                    folder="",
                    application="",
                    sub_application="",
                    nodeid="",
                    tasktype="",
                    critical="0",
                    run_as="",
                    is_virtual=True,
                )
                self.stats.virtual_nodes += 1
            return [(vid, CTYPE_EXTERNAL)]

        return []

    def _add_edge(
        self,
        src: str,
        tgt: str,
        cond: str,
        ctype: str,
        odate: str,
        and_or: str,
    ) -> None:
        """Registra una arista, evitando duplicados."""
        eid = f"{src}>{tgt}:{cond}"
        if eid in self._edges:
            return

        src_dc = src.split("::")[0]
        tgt_dc = tgt.split("::")[0]
        cross = src_dc != tgt_dc and src_dc != "EXTERNAL"

        self._edges[eid] = DependencyEdge(
            edge_id=eid,
            source_id=src,
            target_id=tgt,
            condition_name=cond,
            condition_type=ctype,
            odate=odate,
            and_or=and_or,
            cross_datacenter=cross,
        )
        self.stats.edges_total += 1

        if ctype == CTYPE_A_TO_B:
            self.stats.edges_a_to_b += 1
        elif ctype == CTYPE_JOBNAME:
            self.stats.edges_jobname += 1
        elif ctype == CTYPE_ENDED:
            self.stats.edges_ended += 1
        elif ctype == CTYPE_EXTERNAL:
            self.stats.edges_external += 1

        if cross:
            self.stats.edges_cross_datacenter += 1

    # ---- Deteccion de ciclos ----

    def _detect_cycles(self) -> None:
        """
        Detecta ciclos con dos algoritmos complementarios:

        1. Tarjan SCC iterativo (O(V+E)): identifica los nodos que
           participan directamente en un ciclo (SCC con mas de un nodo).
           Reportado en nodes_in_cycles y sccs_with_cycles.

        2. Kahn BFS (O(V+E)): identifica ademas los nodos aguas abajo
           de un ciclo (in_degree > 0 al terminar el sort topologico).
           La diferencia Kahn_total - Tarjan = nodes_downstream_of_cycles.

        Ambos operan solo sobre nodos internos (no virtuales).
        """
        internal: set = {nid for nid, n in self._nodes.items() if not n.is_virtual}
        adj: Dict[str, List[str]] = defaultdict(list)

        for e in self._edges.values():
            s, t = e.source_id, e.target_id
            if s in internal and t in internal:
                adj[s].append(t)

        # --- Tarjan SCC iterativo -------------------------------------------
        idx_counter = [0]
        index_map: Dict[str, int] = {}
        lowlink: Dict[str, int] = {}
        on_stack: Dict[str, bool] = {}
        scc_stack: List[str] = []
        cycle_nodes: List[str] = []
        scc_count = 0

        def _tarjan(root: str) -> None:
            nonlocal scc_count
            work = [(root, iter(adj[root]))]
            index_map[root] = lowlink[root] = idx_counter[0]
            idx_counter[0] += 1
            scc_stack.append(root)
            on_stack[root] = True

            while work:
                v, children = work[-1]
                try:
                    w = next(children)
                    if w not in index_map:
                        index_map[w] = lowlink[w] = idx_counter[0]
                        idx_counter[0] += 1
                        scc_stack.append(w)
                        on_stack[w] = True
                        work.append((w, iter(adj[w])))
                    elif on_stack.get(w):
                        lowlink[v] = min(lowlink[v], index_map[w])
                except StopIteration:
                    work.pop()
                    if work:
                        parent = work[-1][0]
                        lowlink[parent] = min(lowlink[parent], lowlink[v])
                    if lowlink[v] == index_map[v]:
                        scc: List[str] = []
                        while True:
                            w = scc_stack.pop()
                            on_stack[w] = False
                            scc.append(w)
                            if w == v:
                                break
                        if len(scc) > 1:
                            scc_count += 1
                            cycle_nodes.extend(scc)

        for node in internal:
            if node not in index_map:
                _tarjan(node)

        # --- Kahn para contar nodos downstream --------------------------------
        in_deg: Dict[str, int] = {nid: 0 for nid in internal}
        for e in self._edges.values():
            s, t = e.source_id, e.target_id
            if s in internal and t in internal:
                in_deg[t] += 1

        queue: deque = deque(n for n in internal if in_deg[n] == 0)
        while queue:
            node = queue.popleft()
            for nxt in adj[node]:
                in_deg[nxt] -= 1
                if in_deg[nxt] == 0:
                    queue.append(nxt)

        kahn_blocked = [n for n in internal if in_deg[n] > 0]
        cycle_set = set(cycle_nodes)

        self.stats.nodes_in_cycles = len(cycle_nodes)
        self.stats.sccs_with_cycles = scc_count
        self.stats.nodes_downstream_of_cycles = sum(
            1 for n in kahn_blocked if n not in cycle_set
        )
        self.stats.cycles_sample = cycle_nodes[:10]


# ---------------------------------------------------------------------------
# Funcion de nivel superior
# ---------------------------------------------------------------------------

def parse_directory(directory: str) -> Tuple[List[Dict], List[Dict], ParseStats]:
    """
    Lee todos los XML en directory y retorna (nodes, edges, stats).

    Ejemplo::

        nodes, edges, stats = parse_directory("/datos/ctm_xmls")
        with open("nodes.json", "w", encoding="utf-8") as f:
            json.dump(nodes, f, ensure_ascii=False, indent=2)
    """
    parser = CtmGraphParser()
    parser.parse_directory(directory)
    return parser.nodes_as_dicts(), parser.edges_as_dicts(), parser.stats


# ---------------------------------------------------------------------------
# CLI (ejecutable desde src/parser/ o via root shim)
# ---------------------------------------------------------------------------

def _main(argv: List[str]) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    if len(argv) < 2:
        print(f"Uso: python {argv[0]} <directorio_xml> [prefijo_salida]")
        return 1

    directory = argv[1]
    prefix = argv[2] if len(argv) > 2 else "ctm_graph"

    nodes, edges, stats = parse_directory(directory)
    stats_dict = asdict(stats)

    for name, data in (("nodes", nodes), ("edges", edges), ("stats", stats_dict)):
        path = f"{prefix}_{name}.json"
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
        count = len(data) if isinstance(data, list) else 1
        logger.info("Escrito: %s  (%d registros)", path, count)

    print(f"\nResumen")
    print(f"  Archivos procesados:      {stats.files_processed}")
    print(f"  Errores XML:              {stats.files_with_errors}")
    print(f"  Folders:                  {stats.folders_total:>10,}")
    print(f"  Jobs totales:             {stats.jobs_total:>10,}")
    print(f"  INCONDs leidos:           {stats.inconds_total:>10,}")
    print(f"  OUTCONDs leidos:          {stats.outconds_total:>10,}")
    print(f"  Aristas totales:          {stats.edges_total:>10,}")
    print(f"    A-TO-B (internos):      {stats.edges_a_to_b:>10,}")
    print(f"    JOBNAME:                {stats.edges_jobname:>10,}")
    print(f"    JOBNAME-ENDED:          {stats.edges_ended:>10,}")
    print(f"    Externas:               {stats.edges_external:>10,}")
    print(f"    Cross-datacenter:       {stats.edges_cross_datacenter:>10,}")
    print(f"  Nodos virtuales (ext):    {stats.virtual_nodes:>10,}")
    print(f"  Condiciones no resueltas: {stats.conditions_unresolved:>10,}")
    print(f"  SCCs con ciclo real:      {stats.sccs_with_cycles:>10,}")
    print(f"  Nodos en ciclos reales:   {stats.nodes_in_cycles:>10,}")
    print(f"  Nodos aguas abajo:        {stats.nodes_downstream_of_cycles:>10,}")
    if stats.xml_errors:
        print("\n  Errores XML:")
        for err in stats.xml_errors:
            print(f"    {err}")
    if stats.unresolved_sample:
        print(f"\n  Muestra de condiciones no resueltas (primeras {len(stats.unresolved_sample)}):")
        for item in stats.unresolved_sample[:5]:
            print(f"    {item['target']}  <-  {item['condition']}")

    return 0


if __name__ == "__main__":
    sys.exit(_main(sys.argv))
