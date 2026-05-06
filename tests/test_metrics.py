"""
tests/test_metrics.py
=====================
Tests para src/graph/metrics.py usando un grafo pequeno en memoria.
No requiere cargar los JSON de produccion.
"""

import pytest
import networkx as nx

from src.graph.metrics import (
    bottleneck_scores,
    cross_dc_edges,
    degree_stats,
    impact_analysis,
    jobs_in_cycles,
    path_between,
    search_jobs,
)


# ---------------------------------------------------------------------------
# Fixture: grafo de prueba
# ---------------------------------------------------------------------------

@pytest.fixture
def small_graph():
    """
    Grafo de 6 nodos:

      A -> B -> D -> F
      A -> C -> D
      C -> E
      E -> C  (ciclo C <-> E)

    Cross-DC: A esta en DC1, el resto en DC2.
    """
    g = nx.DiGraph()

    nodes = [
        ("DC1::A", {"jobname": "A", "datacenter": "DC1", "application": "APP1",
                    "sub_application": "", "nodeid": "node1", "folder": "F1",
                    "tasktype": "JOB", "critical": "1", "run_as": "user", "is_virtual": False}),
        ("DC2::B", {"jobname": "B", "datacenter": "DC2", "application": "APP1",
                    "sub_application": "", "nodeid": "node2", "folder": "F2",
                    "tasktype": "JOB", "critical": "0", "run_as": "user", "is_virtual": False}),
        ("DC2::C", {"jobname": "C", "datacenter": "DC2", "application": "APP2",
                    "sub_application": "SUB1", "nodeid": "node2", "folder": "F2",
                    "tasktype": "JOB", "critical": "0", "run_as": "user", "is_virtual": False}),
        ("DC2::D", {"jobname": "D", "datacenter": "DC2", "application": "APP1",
                    "sub_application": "", "nodeid": "node3", "folder": "F2",
                    "tasktype": "JOB", "critical": "0", "run_as": "user", "is_virtual": False}),
        ("DC2::E", {"jobname": "E", "datacenter": "DC2", "application": "APP2",
                    "sub_application": "SUB1", "nodeid": "node3", "folder": "F2",
                    "tasktype": "JOB", "critical": "0", "run_as": "user", "is_virtual": False}),
        ("DC2::F", {"jobname": "F", "datacenter": "DC2", "application": "APP1",
                    "sub_application": "", "nodeid": "node4", "folder": "F3",
                    "tasktype": "JOB", "critical": "0", "run_as": "user", "is_virtual": False}),
    ]
    for node_id, attrs in nodes:
        g.add_node(node_id, **attrs)

    edges = [
        ("DC1::A", "DC2::B", {"condition_name": "A-TO-B", "condition_type": "A-TO-B",
                               "cross_datacenter": True,  "and_or": "A", "odate": "ODAT",
                               "edge_id": "e1"}),
        ("DC1::A", "DC2::C", {"condition_name": "A-TO-C", "condition_type": "A-TO-B",
                               "cross_datacenter": True,  "and_or": "A", "odate": "ODAT",
                               "edge_id": "e2"}),
        ("DC2::B", "DC2::D", {"condition_name": "B-TO-D", "condition_type": "A-TO-B",
                               "cross_datacenter": False, "and_or": "A", "odate": "ODAT",
                               "edge_id": "e3"}),
        ("DC2::C", "DC2::D", {"condition_name": "C-TO-D", "condition_type": "A-TO-B",
                               "cross_datacenter": False, "and_or": "A", "odate": "ODAT",
                               "edge_id": "e4"}),
        ("DC2::C", "DC2::E", {"condition_name": "C-TO-E", "condition_type": "A-TO-B",
                               "cross_datacenter": False, "and_or": "A", "odate": "ODAT",
                               "edge_id": "e5"}),
        ("DC2::E", "DC2::C", {"condition_name": "E-TO-C", "condition_type": "A-TO-B",
                               "cross_datacenter": False, "and_or": "A", "odate": "ODAT",
                               "edge_id": "e6"}),
        ("DC2::D", "DC2::F", {"condition_name": "D-TO-F", "condition_type": "A-TO-B",
                               "cross_datacenter": False, "and_or": "A", "odate": "ODAT",
                               "edge_id": "e7"}),
    ]
    for src, tgt, data in edges:
        g.add_edge(src, tgt, **data)

    return g


# ---------------------------------------------------------------------------
# Tests de degree_stats
# ---------------------------------------------------------------------------

class TestDegreeStats:
    def test_nodo_existente(self, small_graph):
        result = degree_stats(small_graph, "DC1::A")
        assert result["in_degree"] == 0
        assert result["out_degree"] == 2
        assert set(result["successors"]) == {"DC2::B", "DC2::C"}
        assert result["predecessors"] == []

    def test_nodo_intermedio(self, small_graph):
        result = degree_stats(small_graph, "DC2::D")
        assert result["in_degree"] == 2
        assert result["out_degree"] == 1

    def test_nodo_no_existe(self, small_graph):
        result = degree_stats(small_graph, "DC1::Z")
        assert "error" in result


# ---------------------------------------------------------------------------
# Tests de impact_analysis
# ---------------------------------------------------------------------------

class TestImpactAnalysis:
    def test_descendants_desde_raiz(self, small_graph):
        result = impact_analysis(small_graph, "DC1::A", "descendants")
        # A alcanza B, C, D, E, F (y el ciclo C<->E)
        assert result["count"] >= 4
        assert "DC2::D" in result["jobs"]
        assert "DC2::F" in result["jobs"]

    def test_ancestors_de_f(self, small_graph):
        result = impact_analysis(small_graph, "DC2::F", "ancestors")
        assert "DC1::A" in result["jobs"]
        assert "DC2::D" in result["jobs"]

    def test_nodo_no_existe(self, small_graph):
        result = impact_analysis(small_graph, "DC1::Z", "descendants")
        assert result["count"] == 0
        assert "error" in result

    def test_max_depth_limita_resultado(self, small_graph):
        result_full  = impact_analysis(small_graph, "DC1::A", "descendants")
        result_depth1 = impact_analysis(small_graph, "DC1::A", "descendants", max_depth=1)
        assert result_depth1["count"] <= result_full["count"]
        # Con max_depth=1 solo ve los hijos directos (B y C)
        assert result_depth1["count"] == 2


# ---------------------------------------------------------------------------
# Tests de jobs_in_cycles
# ---------------------------------------------------------------------------

class TestJobsInCycles:
    def test_detecta_ciclo_c_e(self, small_graph):
        result = jobs_in_cycles(small_graph)
        assert result["scc_count"] >= 1
        cycle_nodes = {n for scc in result["sccs"] for n in scc}
        assert "DC2::C" in cycle_nodes
        assert "DC2::E" in cycle_nodes

    def test_a_no_esta_en_ciclo(self, small_graph):
        result = jobs_in_cycles(small_graph)
        cycle_nodes = {n for scc in result["sccs"] for n in scc}
        assert "DC1::A" not in cycle_nodes

    def test_grafo_sin_ciclos(self):
        g = nx.DiGraph()
        g.add_edges_from([("X", "Y"), ("Y", "Z")])
        result = jobs_in_cycles(g)
        assert result["scc_count"] == 0
        assert result["nodes_in_cycles"] == 0


# ---------------------------------------------------------------------------
# Tests de bottleneck_scores
# ---------------------------------------------------------------------------

class TestBottleneckScores:
    def test_retorna_lista_no_vacia(self, small_graph):
        result = bottleneck_scores(small_graph, betweenness=None, top_n=10)
        assert len(result) > 0

    def test_limitado_por_top_n(self, small_graph):
        result = bottleneck_scores(small_graph, betweenness=None, top_n=2)
        assert len(result) == 2

    def test_score_positivo(self, small_graph):
        result = bottleneck_scores(small_graph, betweenness=None, top_n=10)
        for entry in result:
            assert entry["score"] >= 0

    def test_con_betweenness(self, small_graph):
        btw = {n: 0.1 for n in small_graph.nodes()}
        result = bottleneck_scores(small_graph, betweenness=btw, top_n=10)
        for entry in result:
            assert entry["betweenness"] is not None

    def test_grafo_vacio(self):
        result = bottleneck_scores(nx.DiGraph(), betweenness=None, top_n=10)
        assert result == []


# ---------------------------------------------------------------------------
# Tests de search_jobs
# ---------------------------------------------------------------------------

class TestSearchJobs:
    def test_busqueda_por_jobname(self, small_graph):
        result = search_jobs(small_graph, jobname="A")
        ids = [r["job_id"] for r in result]
        assert "DC1::A" in ids

    def test_busqueda_por_application(self, small_graph):
        result = search_jobs(small_graph, application="APP2")
        ids = [r["job_id"] for r in result]
        assert "DC2::C" in ids
        assert "DC2::E" in ids
        assert "DC1::A" not in ids

    def test_busqueda_por_datacenter(self, small_graph):
        result = search_jobs(small_graph, datacenter="DC1")
        assert all(r["datacenter"] == "DC1" for r in result)

    def test_limite_respetado(self, small_graph):
        result = search_jobs(small_graph, datacenter="DC2", limit=2)
        assert len(result) <= 2

    def test_case_insensitive(self, small_graph):
        result = search_jobs(small_graph, jobname="a")  # minuscula
        ids = [r["job_id"] for r in result]
        assert "DC1::A" in ids


# ---------------------------------------------------------------------------
# Tests de path_between
# ---------------------------------------------------------------------------

class TestPathBetween:
    def test_camino_existe(self, small_graph):
        result = path_between(small_graph, "DC1::A", "DC2::F")
        assert result["shortest_path"] is not None
        assert result["shortest_path"][0] == "DC1::A"
        assert result["shortest_path"][-1] == "DC2::F"

    def test_sin_camino(self, small_graph):
        result = path_between(small_graph, "DC2::F", "DC1::A")
        assert result["paths"] == []
        assert result["shortest_path"] is None

    def test_source_no_existe(self, small_graph):
        result = path_between(small_graph, "DC1::Z", "DC2::F")
        assert "error" in result

    def test_multiple_caminos(self, small_graph):
        result = path_between(small_graph, "DC1::A", "DC2::D", max_paths=5)
        # Hay al menos dos caminos: A->B->D y A->C->D
        assert len(result["paths"]) >= 2


# ---------------------------------------------------------------------------
# Tests de cross_dc_edges
# ---------------------------------------------------------------------------

class TestCrossDcEdges:
    def test_todas_las_cross_dc(self, small_graph):
        result = cross_dc_edges(small_graph)
        assert len(result) == 2  # A->B y A->C

    def test_filtro_por_dc(self, small_graph):
        result = cross_dc_edges(small_graph, datacenter="DC1")
        assert all("DC1" in (e["source_dc"] + e["target_dc"]) for e in result)

    def test_dc_sin_cross(self, small_graph):
        result = cross_dc_edges(small_graph, datacenter="DC99")
        assert result == []
