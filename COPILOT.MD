# COPILOT.MD — Contexto del Proyecto para LLM

Este archivo es la memoria persistente del proyecto. Actualizar al final de cada sesion.

---

## Que es este proyecto

Herramienta de analisis estructural de mallas de jobs Control-M para un banco
latinoamericano. Lee XML exportados del Control-M Enterprise Manager y construye
un grafo de dependencias en memoria (NetworkX DiGraph). Expone una API REST (FastAPI)
y una UI con Cytoscape.js para analisis interactivo.

**NO es:**
- Monitoreo en tiempo real (Fase 2)
- Integracion con Control-M Automation API (Fase 2)
- Editor o desplegador de jobs

---

## Fuentes de datos verificadas

| Archivo XML | DATACENTER | Jobs | Folders |
|---|---|---|---|
| PROD_BCO_Complete Workspace.xml | PROD_BCO | 6,738 | 111 |
| PROD_FIFCH_Complete Workspace.xml | PROD_FIFCH | 31,591 | 76 |
| PROD_FIFREG_Complete Workspace.xml | PROD_FIFREG | 27,402 | 34 |
| **Total** | — | **65,731** | **221** |

Exportados el 2026-05-05. Version del Control-M Server: 9.21 (VERSION="921" en XML).

---

## Patrones de condicion (verificados en XML reales)

Control-M expresa dependencias entre jobs mediante condiciones nombradas.
Hay tres patrones en estos XML:

1. **A-TO-B** (58.6% de INCONDs): `GCFIFCL-CBFCBA0364-TO-ACC00001AHE`
   - Formato: `<source_jobname>-TO-<target_jobname>`
   - El source puede estar en otro Control-M Server (prefijos GCFIFCL-*, GCCL-*)
   - Usar `rfind("-TO-")` para manejar jobnames con guiones

2. **JOBNAME** (40.7%): `AFTCFA0001`
   - El job con JOBNAME=X produce OUTCOND NAME=X SIGN="+"
   - Los jobs que lo esperan tienen INCOND NAME=X
   - Predomina en PROD_FIFCH y PROD_FIFREG

3. **JOBNAME-ENDED** (0.68%): `ACC00001AHE-ENDED`
   - El job ACC00001AHE produce OUTCOND NAME="ACC00001AHE-ENDED" SIGN="+"
   - Predomina en PROD_BCO
   - 679 OUTCONDs con este patron verificados

**OUTCOND con SIGN="-":** son limpieza de token consumido. NO crean aristas.
**Condiciones `.sch-ENDED`:** referencian objetos de scheduling de CTM, no jobs.
   Son las 125 condiciones no resueltas. Requieren exportar XML de tipo Schedule.

---

## Riesgos conocidos y estado

| Riesgo | Estado | Mitigacion aplicada |
|---|---|---|
| R1: Falsos ciclos por resolucion JOBNAME cross-DC | Corregido en v0.2.0 | Priorizar mismo datacenter en resolucion |
| R2: SIGN="-" OUTCONDs pueden esconder deps implicitas | Abierto | Registrado en JobNode para auditoria futura |
| R3: Betweenness exacto inviable en 65K nodos | Mitigado | k=200 aprox; calculo en background |
| R4: 125 condiciones .sch-ENDED no resolubles | Abierto | Reportado en /api/graph/stats |
| R5: Browser no renderiza 65K nodos | Mitigado | Limite 500 nodos en frontend; clustering |
| R6: 4to servidor (GCFIFCL-*, GCCL-*) no exportado | Abierto | 122 nodos virtuales EXTERNAL::* |
| R7: XML exportados en momentos distintos | Abierto | Documentado; exportar juntos en produccion |

---

## Estructura del proyecto

```
src/parser/   models.py (dataclasses) + ctm_parser.py (parser stdlib)
src/graph/    loader.py (GraphStore singleton) + metrics.py (funciones puras)
src/api/      main.py + schemas.py + routers/graph.py + routers/jobs.py
src/frontend/ index.html + app.js + styles.css (Cytoscape.js via CDN)
tests/        test_parser.py (24 tests OK) + test_metrics.py + test_api.py
data/xml/     XML fuente (no commitear)
data/graph/   nodes.json (22MB) + edges.json (28MB) + stats.json
```

---

## Comandos utiles

```bash
# Parsear XML y generar grafo
python3 -m src.parser.ctm_parser data/xml/ data/graph/

# Arrancar API
uvicorn src.api.main:app --reload --port 8000

# Tests
pytest tests/ -v

# Ver stats rapido
python3 -c "import json; s=json.load(open('data/graph/stats.json')); [print(k,v) for k,v in s.items() if not isinstance(v, list)]"
```

---

## Contexto tecnico importante para el LLM

- El JOBNAME es unico dentro de un DATACENTER pero puede repetirse entre DATACENTERs.
  La clave global es "DATACENTER::JOBNAME".
- Los XML pueden tener jobs definidos en un DATACENTER que producen condiciones
  consumidas por otro DATACENTER (cross-server). Estos son las 363 aristas cross-DC.
- El atributo NODEID es el agente de ejecucion, no el servidor de Control-M.
  Hay 113 NODEIDs distintos abarcando Chile (.cl), Colombia (.co), Peru (.pe), Mexico (.mx).
- TASKTYPE="Dummy" son jobs de sincronizacion sin carga real (usados como hitos).
- El grafo es un DiGraph; las aristas van de SOURCE a TARGET (TARGET depende de SOURCE).
- NetworkX: usar nx.descendants() para impacto, nx.ancestors() para predecesores.
- Betweenness: usar k=200 como aproximacion; guardar en cache al cargar el grafo.

---

## Historial de sesiones

| Fecha | Descripcion |
|---|---|
| 2026-05-05 | Sesion inicial: analisis de XML, MVP architecture document (11 secciones), parser v0.1.0 (24 tests OK), ejecucion sobre datos reales |
| 2026-05-05 | Sesion 2: plan de implementacion, estructura SOLID/DRY, inicio de v0.2.0 |
| 2026-05-05 | Sesion 3: MVP completo v0.2.0 — fix-cycles (Tarjan SCC), refactor-parser, install-deps, graph-loader, graph-metrics, api-schemas, api-routers, api-main, frontend (Cytoscape.js), 72 tests OK |

## Estado actual (v0.2.0 completo)

Todos los modulos implementados. 72 tests verdes. Para arrancar:
```bash
uvicorn src.api.main:app --reload --port 8000
# -> http://localhost:8000/app
```

Metricas corregidas:
- Ciclos reales (Tarjan SCC): 9,714 nodos en 63 SCCs (antes se reportaban 34,313 por Kahn)
- Nodos aguas abajo de ciclos: 24,599 (no en ciclo, pero bloqueados por uno)
