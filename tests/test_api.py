"""
tests/test_api.py
=================
Tests de integracion para la API FastAPI usando TestClient.
Usa un grafo pequeno en memoria para no depender de los JSON de produccion.
"""

import json
import pytest
import networkx as nx

from fastapi.testclient import TestClient


# ---------------------------------------------------------------------------
# Fixture: patch del GraphStore con un grafo de prueba
# ---------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def mock_store(monkeypatch):
    """
    Reemplaza el singleton GraphStore con uno precargado con un grafo pequeno.
    """
    from src.graph.loader import GraphStore
    import src.graph.loader as loader_module

    store = GraphStore()

    # Grafo minimo: 4 nodos, 3 aristas
    g = nx.DiGraph()
    g.add_node("DC1::JOB_A", jobname="JOB_A", datacenter="DC1", folder="F1",
               application="APP1", sub_application="", nodeid="node1",
               tasktype="JOB", critical="1", run_as="user", is_virtual=False)
    g.add_node("DC1::JOB_B", jobname="JOB_B", datacenter="DC1", folder="F1",
               application="APP1", sub_application="", nodeid="node1",
               tasktype="JOB", critical="0", run_as="user", is_virtual=False)
    g.add_node("DC2::JOB_C", jobname="JOB_C", datacenter="DC2", folder="F2",
               application="APP2", sub_application="", nodeid="node2",
               tasktype="JOB", critical="0", run_as="user", is_virtual=False)
    g.add_node("EXTERNAL::EXT", jobname="EXT", datacenter="EXTERNAL", folder="",
               application="", sub_application="", nodeid="",
               tasktype="", critical="0", run_as="", is_virtual=True)

    g.add_edge("DC1::JOB_A", "DC1::JOB_B",
               edge_id="e1", condition_name="JOB_A-TO-JOB_B", condition_type="A-TO-B",
               odate="ODAT", and_or="A", cross_datacenter=False)
    g.add_edge("DC1::JOB_B", "DC2::JOB_C",
               edge_id="e2", condition_name="JOB_B-TO-JOB_C", condition_type="A-TO-B",
               odate="ODAT", and_or="A", cross_datacenter=True)
    g.add_edge("EXTERNAL::EXT", "DC1::JOB_A",
               edge_id="e3", condition_name="EXT-TO-JOB_A", condition_type="external",
               odate="ODAT", and_or="A", cross_datacenter=False)

    store.graph = g
    store.is_loaded = True
    store.betweenness = {"DC1::JOB_A": 0.5, "DC1::JOB_B": 0.8, "DC2::JOB_C": 0.1, "EXTERNAL::EXT": 0.0}
    store.stats_raw = {"jobs_total": 4, "edges_total": 3}

    monkeypatch.setattr(loader_module, "_store", store)
    return store


@pytest.fixture
def client():
    from src.api.main import app
    return TestClient(app, raise_server_exceptions=True)


# ---------------------------------------------------------------------------
# GET /api/graph/stats
# ---------------------------------------------------------------------------

class TestGraphStats:
    def test_status_ok(self, client):
        resp = client.get("/api/graph/stats")
        assert resp.status_code == 200
        data = resp.json()
        assert data["loaded"] is True
        assert data["nodes"] == 4
        assert data["edges"] == 3
        assert data["betweenness_ready"] is True

    def test_campos_presentes(self, client):
        data = client.get("/api/graph/stats").json()
        assert "nodes" in data
        assert "edges" in data
        assert "betweenness_ready" in data


# ---------------------------------------------------------------------------
# POST /api/graph/load
# ---------------------------------------------------------------------------

class TestLoadEndpoint:
    def test_error_archivo_inexistente(self, client):
        resp = client.post("/api/graph/load", json={
            "nodes_path": "/no/existe/nodes.json",
            "edges_path": "/no/existe/edges.json",
        })
        assert resp.status_code == 200
        data = resp.json()
        assert data["loaded"] is False
        assert data["error"] is not None


# ---------------------------------------------------------------------------
# GET /api/graph/bottlenecks
# ---------------------------------------------------------------------------

class TestBottlenecks:
    def test_retorna_lista(self, client):
        resp = client.get("/api/graph/bottlenecks")
        assert resp.status_code == 200
        data = resp.json()
        assert "entries" in data
        assert len(data["entries"]) > 0

    def test_top_n_respetado(self, client):
        resp = client.get("/api/graph/bottlenecks?top_n=2")
        assert resp.status_code == 200
        assert len(resp.json()["entries"]) <= 2

    def test_top_n_invalido(self, client):
        resp = client.get("/api/graph/bottlenecks?top_n=0")
        assert resp.status_code == 422


# ---------------------------------------------------------------------------
# GET /api/graph/cycles
# ---------------------------------------------------------------------------

class TestCycles:
    def test_sin_ciclos(self, client):
        resp = client.get("/api/graph/cycles")
        assert resp.status_code == 200
        data = resp.json()
        assert data["scc_count"] == 0
        assert data["nodes_in_cycles"] == 0


# ---------------------------------------------------------------------------
# GET /api/graph/paths
# ---------------------------------------------------------------------------

class TestPaths:
    def test_camino_existe(self, client):
        resp = client.get(
            "/api/graph/paths",
            params={"source": "DC1::JOB_A", "target": "DC2::JOB_C"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["shortest_path"] is not None
        assert data["shortest_path"][0] == "DC1::JOB_A"
        assert data["shortest_path"][-1] == "DC2::JOB_C"

    def test_sin_camino_inverso(self, client):
        resp = client.get(
            "/api/graph/paths",
            params={"source": "DC2::JOB_C", "target": "DC1::JOB_A"},
        )
        assert resp.status_code == 200
        assert resp.json()["paths"] == []


# ---------------------------------------------------------------------------
# GET /api/graph/cross-datacenter
# ---------------------------------------------------------------------------

class TestCrossDc:
    def test_retorna_aristas(self, client):
        resp = client.get("/api/graph/cross-datacenter")
        assert resp.status_code == 200
        edges = resp.json()
        assert len(edges) == 1  # solo JOB_B -> JOB_C

    def test_filtro_dc(self, client):
        resp = client.get("/api/graph/cross-datacenter?datacenter=DC2")
        assert resp.status_code == 200
        edges = resp.json()
        assert all("DC2" in (e["source_dc"] + e["target_dc"]) for e in edges)


# ---------------------------------------------------------------------------
# GET /api/jobs/search
# ---------------------------------------------------------------------------

class TestJobSearch:
    def test_busqueda_por_jobname(self, client):
        resp = client.get("/api/jobs/search?jobname=JOB_A")
        assert resp.status_code == 200
        ids = [j["job_id"] for j in resp.json()]
        assert "DC1::JOB_A" in ids

    def test_sin_criterio_error(self, client):
        resp = client.get("/api/jobs/search")
        assert resp.status_code == 422

    def test_busqueda_por_dc(self, client):
        resp = client.get("/api/jobs/search?datacenter=DC1")
        assert resp.status_code == 200
        results = resp.json()
        assert all(r["datacenter"] == "DC1" for r in results)


# ---------------------------------------------------------------------------
# GET /api/jobs/{job_id}
# ---------------------------------------------------------------------------

class TestJobDetail:
    def test_job_existente(self, client):
        resp = client.get("/api/jobs/DC1::JOB_A")
        assert resp.status_code == 200
        data = resp.json()
        assert data["jobname"] == "JOB_A"
        assert data["critical"] == "1"

    def test_job_no_existe(self, client):
        resp = client.get("/api/jobs/DC1::NOEXISTE")
        assert resp.status_code == 404


# ---------------------------------------------------------------------------
# GET /api/jobs/{job_id}/neighbors
# ---------------------------------------------------------------------------

class TestJobNeighbors:
    def test_vecinos_de_job_a(self, client):
        resp = client.get("/api/jobs/DC1::JOB_A/neighbors")
        assert resp.status_code == 200
        data = resp.json()
        assert data["out_degree"] == 1
        assert "DC1::JOB_B" in data["successors"]

    def test_job_sin_sucesores(self, client):
        resp = client.get("/api/jobs/DC2::JOB_C/neighbors")
        assert resp.status_code == 200
        assert resp.json()["out_degree"] == 0


# ---------------------------------------------------------------------------
# GET /api/jobs/{job_id}/impact
# ---------------------------------------------------------------------------

class TestJobImpact:
    def test_impacto_descendants(self, client):
        resp = client.get("/api/jobs/DC1::JOB_A/impact?direction=descendants")
        assert resp.status_code == 200
        data = resp.json()
        assert data["count"] >= 2
        assert "DC2::JOB_C" in data["jobs"]

    def test_impacto_ancestors(self, client):
        resp = client.get("/api/jobs/DC2::JOB_C/impact?direction=ancestors")
        assert resp.status_code == 200
        data = resp.json()
        assert "DC1::JOB_A" in data["jobs"]

    def test_direction_invalida(self, client):
        resp = client.get("/api/jobs/DC1::JOB_A/impact?direction=invalid")
        assert resp.status_code == 422


# ---------------------------------------------------------------------------
# GET /api/graph/summary
# ---------------------------------------------------------------------------

class TestGraphSummary:
    def test_estructura(self, client):
        resp = client.get("/api/graph/summary")
        assert resp.status_code == 200
        data = resp.json()
        assert "datacenters" in data
        assert "top_applications" in data

    def test_contiene_dc1_dc2(self, client):
        data = client.get("/api/graph/summary").json()
        dc_names = {d["name"] for d in data["datacenters"]}
        assert "DC1" in dc_names
        assert "DC2" in dc_names

    def test_contiene_aplicaciones(self, client):
        data = client.get("/api/graph/summary").json()
        app_names = {a["name"] for a in data["top_applications"]}
        assert "APP1" in app_names
        assert "APP2" in app_names


# ---------------------------------------------------------------------------
# GET /api/graph/subgraph
# ---------------------------------------------------------------------------

class TestSubgraph:
    def test_subgrafo_un_nodo(self, client):
        resp = client.get("/api/graph/subgraph?job_ids=DC1::JOB_A")
        assert resp.status_code == 200
        data = resp.json()
        assert data["nodes_returned"] == 1
        assert data["edges_returned"] == 0  # sin vecinos, sin aristas internas

    def test_subgrafo_con_vecinos(self, client):
        resp = client.get(
            "/api/graph/subgraph",
            params={"job_ids": ["DC1::JOB_A"], "include_neighbors": "true"},
        )
        assert resp.status_code == 200
        data = resp.json()
        # JOB_A + JOB_B (sucesor) + EXT (predecesor)
        ids = {n["job_id"] for n in data["nodes"]}
        assert "DC1::JOB_A" in ids
        assert "DC1::JOB_B" in ids

    def test_subgrafo_dos_nodos_con_arista(self, client):
        resp = client.get(
            "/api/graph/subgraph",
            params={"job_ids": ["DC1::JOB_A", "DC1::JOB_B"]},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["edges_returned"] == 1  # arista A->B incluida

    def test_subgrafo_nodo_inexistente_no_falla(self, client):
        resp = client.get("/api/graph/subgraph?job_ids=DC1::NO_EXISTE")
        assert resp.status_code == 200
        data = resp.json()
        assert data["nodes_returned"] == 1  # nodo stub devuelto igual

    def test_subgrafo_sin_ids_error(self, client):
        resp = client.get("/api/graph/subgraph")
        assert resp.status_code == 422

    def test_truncado(self, client):
        # max_nodes=1 con 2 IDs → truncado
        resp = client.get(
            "/api/graph/subgraph",
            params={"job_ids": ["DC1::JOB_A", "DC1::JOB_B"], "max_nodes": "1"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["truncated"] is True
        assert data["nodes_returned"] == 1
