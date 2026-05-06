# CHANGELOG

Todos los cambios notables siguen el formato [Semantic Versioning](https://semver.org/lang/es/).

---

## [0.3.0] — 2026-05-05

### Added
- Frontend 3D completo reescrito con `3d-force-graph` (Three.js/WebGL)
  - Rotacion, orbita y zoom libre en 3D con el mouse
  - Nodos posicionados en planos Z distintos por datacenter al cargar
  - Tamano de nodo proporcional al bottleneck score
  - Aristas cross-datacenter con animacion de particulas fluyendo
- Interaccion progresiva al hacer click en un nodo:
  - Camara vuela suavemente al nodo seleccionado
  - Ancestros resaltados en amarillo; descendientes en verde
  - Resto del grafo atenuado (faded)
  - Nodos nuevos del path se agregan dinamicamente al grafo
  - Panel lateral deslizante con todos los atributos del job
- Nuevo endpoint `GET /api/graph/subgraph` — retorna nodos + aristas
  para un conjunto de job_ids; base del flujo search → render
- Nuevo endpoint `GET /api/graph/summary` — conteos por datacenter
  y top-30 aplicaciones para poblar filtros de la UI dinamicamente
- Autocompletar de aplicaciones en el campo de busqueda (datalist)
- Botones de expansion: "Ver impacto", "Ver dependencias", "Expandir vecinos"
- Badge de nodos/aristas visibles en tiempo real
- `3d-force-graph.min.js` descargado localmente (692KB, Three.js incluido)

### Fixed
- Render inicial: ya no intenta dibujar los 65K nodos en el canvas
  (carga top-100 bottlenecks como semilla; el resto se expande al explorar)
- Click en nodo: atributos obtenidos via `GET /api/jobs/{id}` en lugar de
  leer solo los datos del canvas local (que estaban incompletos)
- Filtros de datacenter y aplicacion ahora se pueblan desde la API

### Changed
- Frontend migrado completamente de Cytoscape.js a 3d-force-graph
- Modelo de interaccion: "grafo progresivo" en lugar de "render completo"

### Tests
- 9 tests nuevos para `/api/graph/subgraph` y `/api/graph/summary`
- Total: 81 tests, todos pasando

---

## [0.2.0] — 2026-05-05

### Added
- `src/parser/models.py` — dataclasses JobNode, DependencyEdge, ParseStats
- `src/parser/ctm_parser.py` — parser movido a src/, importa de models.py
- `src/graph/loader.py` — GraphStore singleton; betweenness en background thread
- `src/graph/metrics.py` — impact_analysis, bottleneck_scores, jobs_in_cycles,
  search_jobs, path_between, cross_dc_edges
- `src/api/schemas.py` — Pydantic v2 response models
- `src/api/routers/graph.py` — /api/graph/* (load, stats, bottlenecks, cycles, paths, cross-datacenter)
- `src/api/routers/jobs.py` — /api/jobs/* (search, detail, neighbors, impact)
- `src/api/main.py` — FastAPI app con lifespan, CORS, StaticFiles
- Estructura SOLID/DRY: src/parser, src/graph, src/api, src/frontend, tests/
- `tests/test_parser.py`, `tests/test_metrics.py`, `tests/test_api.py` — 72 tests

### Fixed
- Deteccion de ciclos: reemplazado Kahn por Tarjan SCC iterativo
  9,714 nodos en ciclos reales (antes: 34,313 falsos positivos con Kahn)
- Resolucion JOBNAME: prioriza mismo datacenter antes de expandir cross-DC
  Evita aristas falsas entre jobs homonimos en distintos servidores
- Orden de rutas FastAPI: /neighbors y /impact registradas ANTES del catch-all /{job_id:path}

---

## [0.1.0] — 2026-05-03

### Added
- `ctm_parser.py` — parser XML de Control-M (stdlib Python unicamente)
- Tres patrones de condicion: A-TO-B, JOBNAME, JOBNAME-ENDED
- Nodos virtuales EXTERNAL:: para fuentes no definidas en los XML
- Deteccion de ciclos via algoritmo de Kahn
- Reporte de condiciones no resueltas (125 verificadas en produccion)
- `test_ctm_parser.py` — 24 tests unitarios, todos pasando
- Analisis de 3 XML de produccion:
  65,692 jobs / 221 folders / 88,057 aristas / 122 nodos virtuales
- Global Conditions verificadas: 1,233 aristas GC-prefix, 356 cross-DC
