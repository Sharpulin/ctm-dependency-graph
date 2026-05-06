#!/usr/bin/env python3
"""
test_ctm_parser.py
==================
Tests unitarios para ctm_parser.

Ejecutar sin pytest:
    python test_ctm_parser.py

Ejecutar con pytest:
    python -m pytest test_ctm_parser.py -v
"""

import os
import sys
import tempfile
import unittest
from dataclasses import asdict

sys.path.insert(0, os.path.dirname(__file__))
from ctm_parser import (
    CTYPE_A_TO_B,
    CTYPE_ENDED,
    CTYPE_EXTERNAL,
    CTYPE_JOBNAME,
    CtmGraphParser,
    _classify,
    _job_id,
)


# ---------------------------------------------------------------------------
# XML de muestra: cubre los cuatro patrones de condicion
# ---------------------------------------------------------------------------

# Patron 1 (JOBNAME): JOB001 -> JOB002
# Patron 2 (A-TO-B internal): JOB002 -> JOB003 via "JOB002-TO-JOB003"
# Patron 3 (ENDED): JOB002 -> JOB004 via "JOB002-ENDED"
# Patron 4 (external): EXTSERVER-EXTJOB (virtual) -> JOB005
# OUTCOND SIGN="-" en JOB002 debe ser ignorado para aristas
SAMPLE_PATRONES = """\
<?xml version="1.0" encoding="utf-8"?>
<DEFTABLE>
  <FOLDER DATACENTER="DC_TEST" FOLDER_NAME="MALLA_A">
    <JOB JOBNAME="JOB001" APPLICATION="APP1" SUB_APPLICATION="SUB1"
         NODEID="host1" TASKTYPE="Dummy" CRITICAL="0" RUN_AS="u1">
      <OUTCOND NAME="JOB001" ODATE="ODAT" SIGN="+" />
    </JOB>
    <JOB JOBNAME="JOB002" APPLICATION="APP1" SUB_APPLICATION="SUB1"
         NODEID="host1" TASKTYPE="Job" CRITICAL="0" RUN_AS="u1">
      <INCOND NAME="JOB001" ODATE="ODAT" AND_OR="A" />
      <OUTCOND NAME="JOB002-ENDED" ODATE="ODAT" SIGN="+" />
      <OUTCOND NAME="JOB002-TO-JOB003" ODATE="ODAT" SIGN="+" />
      <OUTCOND NAME="JOB001" ODATE="ODAT" SIGN="-" />
    </JOB>
    <JOB JOBNAME="JOB003" APPLICATION="APP2" SUB_APPLICATION="SUB2"
         NODEID="host2" TASKTYPE="Job" CRITICAL="1" RUN_AS="u2">
      <INCOND NAME="JOB002-TO-JOB003" ODATE="ODAT" AND_OR="A" />
      <OUTCOND NAME="JOB003" ODATE="ODAT" SIGN="+" />
    </JOB>
    <JOB JOBNAME="JOB004" APPLICATION="APP2" SUB_APPLICATION="SUB2"
         NODEID="host2" TASKTYPE="Job" CRITICAL="0" RUN_AS="u2">
      <INCOND NAME="JOB002-ENDED" ODATE="ODAT" AND_OR="A" />
      <OUTCOND NAME="JOB004" ODATE="ODAT" SIGN="+" />
    </JOB>
    <JOB JOBNAME="JOB005" APPLICATION="APP3" SUB_APPLICATION="SUB3"
         NODEID="host3" TASKTYPE="Job" CRITICAL="0" RUN_AS="u3">
      <INCOND NAME="EXTSERVER-EXTJOB-TO-JOB005" ODATE="ODAT" AND_OR="A" />
      <OUTCOND NAME="JOB005" ODATE="ODAT" SIGN="+" />
    </JOB>
  </FOLDER>
</DEFTABLE>"""

# Ciclo simple: CICLO001 -> CICLO002 -> CICLO003 -> CICLO001
SAMPLE_CICLO = """\
<?xml version="1.0" encoding="utf-8"?>
<DEFTABLE>
  <FOLDER DATACENTER="DC_CICLO" FOLDER_NAME="MALLA_CICLO">
    <JOB JOBNAME="CICLO001" APPLICATION="APP1" SUB_APPLICATION="S1"
         NODEID="h1" TASKTYPE="Job" CRITICAL="0" RUN_AS="u1">
      <INCOND NAME="CICLO003" ODATE="ODAT" AND_OR="A" />
      <OUTCOND NAME="CICLO001" ODATE="ODAT" SIGN="+" />
    </JOB>
    <JOB JOBNAME="CICLO002" APPLICATION="APP1" SUB_APPLICATION="S1"
         NODEID="h1" TASKTYPE="Job" CRITICAL="0" RUN_AS="u1">
      <INCOND NAME="CICLO001" ODATE="ODAT" AND_OR="A" />
      <OUTCOND NAME="CICLO002" ODATE="ODAT" SIGN="+" />
    </JOB>
    <JOB JOBNAME="CICLO003" APPLICATION="APP1" SUB_APPLICATION="S1"
         NODEID="h1" TASKTYPE="Job" CRITICAL="0" RUN_AS="u1">
      <INCOND NAME="CICLO002" ODATE="ODAT" AND_OR="A" />
      <OUTCOND NAME="CICLO003" ODATE="ODAT" SIGN="+" />
    </JOB>
  </FOLDER>
</DEFTABLE>"""

# XML intencionalmente malformado (cierre de tag incorrecto)
SAMPLE_MALFORMADO = """\
<?xml version="1.0" encoding="utf-8"?>
<DEFTABLE>
  <FOLDER DATACENTER="DC_OK" FOLDER_NAME="F1">
    <JOB JOBNAME="JOBOK" APPLICATION="APP1" SUB_APPLICATION="S1"
         NODEID="h1" TASKTYPE="Job" CRITICAL="0" RUN_AS="u1">
      <OUTCOND NAME="JOBOK" ODATE="ODAT" SIGN="+" />
    </JOB>
  </FOLDER>
  </DEFTABLE_INCORRECTO>"""

# Dos XML para validar cross-datacenter
SAMPLE_DC_A = """\
<?xml version="1.0" encoding="utf-8"?>
<DEFTABLE>
  <FOLDER DATACENTER="DC_A" FOLDER_NAME="FOLDER_A">
    <JOB JOBNAME="JOB_A1" APPLICATION="APP_A" SUB_APPLICATION="SA"
         NODEID="hA" TASKTYPE="Job" CRITICAL="0" RUN_AS="uA">
      <OUTCOND NAME="JOB_A1-TO-JOB_B1" ODATE="ODAT" SIGN="+" />
    </JOB>
  </FOLDER>
</DEFTABLE>"""

SAMPLE_DC_B = """\
<?xml version="1.0" encoding="utf-8"?>
<DEFTABLE>
  <FOLDER DATACENTER="DC_B" FOLDER_NAME="FOLDER_B">
    <JOB JOBNAME="JOB_B1" APPLICATION="APP_B" SUB_APPLICATION="SB"
         NODEID="hB" TASKTYPE="Job" CRITICAL="0" RUN_AS="uB">
      <INCOND NAME="JOB_A1-TO-JOB_B1" ODATE="ODAT" AND_OR="A" />
      <OUTCOND NAME="JOB_B1" ODATE="ODAT" SIGN="+" />
    </JOB>
  </FOLDER>
</DEFTABLE>"""


# ---------------------------------------------------------------------------
# Utilidades de test
# ---------------------------------------------------------------------------

def _parse_xml_strings(*xml_contents: str) -> CtmGraphParser:
    """Escribe cada string como archivo temporal y los parsea juntos."""
    parser = CtmGraphParser()
    tmp_paths = []
    try:
        for xml in xml_contents:
            tmp = tempfile.NamedTemporaryFile(
                mode="w", suffix=".xml", encoding="utf-8", delete=False
            )
            tmp.write(xml)
            tmp.close()
            tmp_paths.append(tmp.name)
        parser.parse_files(tmp_paths)
    finally:
        for p in tmp_paths:
            try:
                os.unlink(p)
            except OSError:
                pass
    return parser


# ---------------------------------------------------------------------------
# Casos de prueba
# ---------------------------------------------------------------------------

class TestClasificacion(unittest.TestCase):
    """Prueba la funcion _classify con los tres patrones del dominio."""

    def test_patron_a_to_b_simple(self):
        ctype, src, tgt = _classify("SRCA-TO-TGTB")
        self.assertEqual(ctype, CTYPE_A_TO_B)
        self.assertEqual(src, "SRCA")
        self.assertEqual(tgt, "TGTB")

    def test_patron_a_to_b_con_guiones(self):
        """Nombres con guiones en el source (ej. GCFIFCL-CBFCBA0364-TO-ACC001)."""
        ctype, src, tgt = _classify("GCFIFCL-CBFCBA0364-TO-ACC00001AHE")
        self.assertEqual(ctype, CTYPE_A_TO_B)
        self.assertEqual(src, "GCFIFCL-CBFCBA0364")
        self.assertEqual(tgt, "ACC00001AHE")

    def test_patron_ended(self):
        ctype, src, tgt = _classify("ACC00001AHE-ENDED")
        self.assertEqual(ctype, CTYPE_ENDED)
        self.assertEqual(src, "ACC00001AHE")
        self.assertIsNone(tgt)

    def test_patron_jobname(self):
        ctype, src, tgt = _classify("AFTCFA0001")
        self.assertEqual(ctype, CTYPE_JOBNAME)
        self.assertEqual(src, "AFTCFA0001")
        self.assertIsNone(tgt)

    def test_ended_no_confunde_con_jobname(self):
        """Condicion que contiene ENDED en el medio no es patron ENDED."""
        ctype, _, _ = _classify("ENDED-FALSO")
        self.assertEqual(ctype, CTYPE_JOBNAME)


class TestParseoBasico(unittest.TestCase):
    """Prueba que se parseen jobs y condiciones correctamente."""

    def setUp(self):
        self.parser = _parse_xml_strings(SAMPLE_PATRONES)

    def test_jobs_totales(self):
        # 5 jobs reales + 1 nodo virtual (EXTSERVER-EXTJOB)
        self.assertEqual(self.parser.stats.jobs_total, 5)

    def test_nodos_incluyen_virtual(self):
        nodes = {n["job_id"]: n for n in self.parser.nodes_as_dicts()}
        self.assertIn("DC_TEST::JOB001", nodes)
        self.assertIn("EXTERNAL::EXTSERVER-EXTJOB", nodes)
        self.assertTrue(nodes["EXTERNAL::EXTSERVER-EXTJOB"]["is_virtual"])

    def test_nodo_critico(self):
        nodes = {n["job_id"]: n for n in self.parser.nodes_as_dicts()}
        self.assertEqual(nodes["DC_TEST::JOB003"]["critical"], "1")


class TestResolucionAristas(unittest.TestCase):
    """Prueba que los cuatro patrones de condicion generan aristas correctas."""

    def setUp(self):
        self.parser = _parse_xml_strings(SAMPLE_PATRONES)
        self.edges_by_src_tgt = {
            (e["source_id"], e["target_id"]): e
            for e in self.parser.edges_as_dicts()
        }

    def test_arista_jobname(self):
        """JOB001 -> JOB002 via condicion JOBNAME."""
        edge = self.edges_by_src_tgt.get(("DC_TEST::JOB001", "DC_TEST::JOB002"))
        self.assertIsNotNone(edge, "Arista JOBNAME no encontrada")
        self.assertEqual(edge["condition_type"], CTYPE_JOBNAME)

    def test_arista_a_to_b_interna(self):
        """JOB002 -> JOB003 via condicion A-TO-B interna."""
        edge = self.edges_by_src_tgt.get(("DC_TEST::JOB002", "DC_TEST::JOB003"))
        self.assertIsNotNone(edge, "Arista A-TO-B interna no encontrada")
        self.assertEqual(edge["condition_type"], CTYPE_A_TO_B)

    def test_arista_ended(self):
        """JOB002 -> JOB004 via condicion ENDED."""
        edge = self.edges_by_src_tgt.get(("DC_TEST::JOB002", "DC_TEST::JOB004"))
        self.assertIsNotNone(edge, "Arista ENDED no encontrada")
        self.assertEqual(edge["condition_type"], CTYPE_ENDED)

    def test_arista_externa(self):
        """EXTERNAL::EXTSERVER-EXTJOB -> JOB005 via condicion externa."""
        edge = self.edges_by_src_tgt.get(
            ("EXTERNAL::EXTSERVER-EXTJOB", "DC_TEST::JOB005")
        )
        self.assertIsNotNone(edge, "Arista externa no encontrada")
        self.assertEqual(edge["condition_type"], CTYPE_EXTERNAL)

    def test_sign_negativo_no_crea_arista(self):
        """OUTCOND SIGN='-' en JOB002 no debe generar arista JOB002->JOB001."""
        # JOB001 no depende de JOB002
        edge = self.edges_by_src_tgt.get(("DC_TEST::JOB002", "DC_TEST::JOB001"))
        self.assertIsNone(edge, "SIGN='-' genero arista incorrecta")

    def test_aristas_totales(self):
        """Deben existir exactamente 4 aristas."""
        self.assertEqual(self.parser.stats.edges_total, 4)

    def test_sin_condiciones_no_resueltas(self):
        self.assertEqual(self.parser.stats.conditions_unresolved, 0)

    def test_contadores_por_tipo(self):
        s = self.parser.stats
        self.assertEqual(s.edges_a_to_b, 1)
        self.assertEqual(s.edges_jobname, 1)
        self.assertEqual(s.edges_ended, 1)
        self.assertEqual(s.edges_external, 1)


class TestCrossDatacenter(unittest.TestCase):
    """Prueba dependencias entre dos datacenters distintos."""

    def setUp(self):
        self.parser = _parse_xml_strings(SAMPLE_DC_A, SAMPLE_DC_B)
        self.edges = self.parser.edges_as_dicts()

    def test_arista_cross_dc(self):
        self.assertEqual(len(self.edges), 1)
        edge = self.edges[0]
        self.assertEqual(edge["source_id"], "DC_A::JOB_A1")
        self.assertEqual(edge["target_id"], "DC_B::JOB_B1")
        self.assertTrue(edge["cross_datacenter"])

    def test_contador_cross_datacenter(self):
        self.assertEqual(self.parser.stats.edges_cross_datacenter, 1)


class TestDeteccionCiclos(unittest.TestCase):
    """Prueba que el ciclo de tres nodos sea detectado."""

    def setUp(self):
        self.parser = _parse_xml_strings(SAMPLE_CICLO)

    def test_ciclo_detectado(self):
        self.assertGreater(self.parser.stats.nodes_in_cycles, 0)

    def test_todos_los_nodos_del_ciclo_reportados(self):
        # Los tres nodos del ciclo deben estar en la muestra
        sample = set(self.parser.stats.cycles_sample)
        expected = {
            "DC_CICLO::CICLO001",
            "DC_CICLO::CICLO002",
            "DC_CICLO::CICLO003",
        }
        self.assertTrue(
            expected.issubset(sample),
            f"Ciclo no completo. Muestra: {sample}",
        )


class TestArchivoMalformado(unittest.TestCase):
    """XML malformado no debe abortar el proceso; se reporta en xml_errors."""

    def test_error_registrado_sin_excepcion(self):
        parser = CtmGraphParser()
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".xml", encoding="utf-8", delete=False
        ) as tmp:
            tmp.write(SAMPLE_MALFORMADO)
            tmp_path = tmp.name
        try:
            parser.parse_files([tmp_path])
        finally:
            os.unlink(tmp_path)

        self.assertEqual(parser.stats.files_with_errors, 1)
        self.assertEqual(len(parser.stats.xml_errors), 1)
        # El proceso no debe haber generado ningun nodo del XML malformado
        self.assertEqual(parser.stats.jobs_total, 0)


class TestVirtualNodeDeduplicacion(unittest.TestCase):
    """Dos jobs que esperan la misma fuente externa no duplican el nodo virtual."""

    XML = """\
<?xml version="1.0" encoding="utf-8"?>
<DEFTABLE>
  <FOLDER DATACENTER="DC_X" FOLDER_NAME="F">
    <JOB JOBNAME="X001" APPLICATION="A" SUB_APPLICATION="S"
         NODEID="h" TASKTYPE="Job" CRITICAL="0" RUN_AS="u">
      <INCOND NAME="EXTGW-EXTJOB-TO-X001" ODATE="ODAT" AND_OR="A" />
      <OUTCOND NAME="X001" ODATE="ODAT" SIGN="+" />
    </JOB>
    <JOB JOBNAME="X002" APPLICATION="A" SUB_APPLICATION="S"
         NODEID="h" TASKTYPE="Job" CRITICAL="0" RUN_AS="u">
      <INCOND NAME="EXTGW-EXTJOB-TO-X002" ODATE="ODAT" AND_OR="A" />
      <OUTCOND NAME="X002" ODATE="ODAT" SIGN="+" />
    </JOB>
  </FOLDER>
</DEFTABLE>"""

    def test_un_solo_nodo_virtual_por_fuente(self):
        parser = _parse_xml_strings(self.XML)
        # EXTGW-EXTJOB aparece en dos condiciones con target distinto pero mismo source
        # -> se crean dos nodos virtuales distintos (EXTGW-EXTJOB != EXTGW-EXTJOB2)
        # porque los targets son distintos: EXTGW-EXTJOB-TO-X001 y EXTGW-EXTJOB-TO-X002
        # El source en ambos es EXTGW-EXTJOB (mismo nombre) -> 1 nodo virtual
        self.assertEqual(parser.stats.virtual_nodes, 1)

    XML_MISMO_SOURCE = """\
<?xml version="1.0" encoding="utf-8"?>
<DEFTABLE>
  <FOLDER DATACENTER="DC_X" FOLDER_NAME="F">
    <JOB JOBNAME="X001" APPLICATION="A" SUB_APPLICATION="S"
         NODEID="h" TASKTYPE="Job" CRITICAL="0" RUN_AS="u">
      <INCOND NAME="EXTGW-EXTJOB-TO-X001" ODATE="ODAT" AND_OR="A" />
      <OUTCOND NAME="X001" ODATE="ODAT" SIGN="+" />
    </JOB>
    <JOB JOBNAME="X002" APPLICATION="A" SUB_APPLICATION="S"
         NODEID="h" TASKTYPE="Job" CRITICAL="0" RUN_AS="u">
      <INCOND NAME="EXTGW-EXTJOB-TO-X001" ODATE="ODAT" AND_OR="A" />
      <OUTCOND NAME="X002" ODATE="ODAT" SIGN="+" />
    </JOB>
  </FOLDER>
</DEFTABLE>"""

    def test_mismo_source_no_duplica_nodo_virtual(self):
        """El mismo job externo que dispara dos targets genera un solo nodo virtual."""
        parser = _parse_xml_strings(self.XML_MISMO_SOURCE)
        self.assertEqual(parser.stats.virtual_nodes, 1)


class TestSerializacionJSON(unittest.TestCase):
    """Verifica que nodes y edges sean serializables sin error."""

    def test_serializable(self):
        import json
        parser = _parse_xml_strings(SAMPLE_PATRONES)
        # No debe lanzar excepcion
        json.dumps(parser.nodes_as_dicts(), ensure_ascii=False)
        json.dumps(parser.edges_as_dicts(), ensure_ascii=False)


if __name__ == "__main__":
    unittest.main(verbosity=2)
