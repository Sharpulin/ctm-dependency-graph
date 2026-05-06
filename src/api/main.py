"""
src/api/main.py
===============
Aplicacion FastAPI principal.

Lifespan: carga el grafo al arrancar si los archivos JSON existen.
CORS: abierto en desarrollo; restringir en produccion.
Static: sirve src/frontend/ en /app para la SPA 3D (3d-force-graph/WebGL).
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from src.api.routers import graph as graph_router
from src.api.routers import jobs as jobs_router
from src.graph.loader import get_graph_store

logger = logging.getLogger(__name__)

# Rutas por defecto relativas al directorio de ejecucion
_DEFAULT_NODES = Path("data/graph/nodes.json")
_DEFAULT_EDGES = Path("data/graph/edges.json")
_DEFAULT_STATS = Path("data/graph/stats.json")
_FRONTEND_DIR  = Path(__file__).parent.parent / "frontend"


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Carga el grafo al iniciar si los JSON existen; no falla si no estan."""
    store = get_graph_store()
    if _DEFAULT_NODES.exists() and _DEFAULT_EDGES.exists():
        logger.info("Cargando grafo al arrancar...")
        store.load(
            _DEFAULT_NODES,
            _DEFAULT_EDGES,
            _DEFAULT_STATS if _DEFAULT_STATS.exists() else None,
        )
    else:
        logger.warning(
            "Archivos de grafo no encontrados en data/graph/. "
            "Ejecuta el parser primero o llama POST /api/graph/load."
        )
    yield
    # cleanup (no necesario para grafo en memoria)


app = FastAPI(
    title="Control-M Dependency Graph API",
    description=(
        "Analisis estructural de mallas Control-M: impacto transitivo, "
        "cuellos de botella, ciclos y dependencias cross-datacenter."
    ),
    version="0.2.0",
    lifespan=lifespan,
)

# ---------------------------------------------------------------------------
# CORS
# ---------------------------------------------------------------------------

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # restringir en produccion
    allow_methods=["*"],
    allow_headers=["*"],
)

# ---------------------------------------------------------------------------
# Routers
# ---------------------------------------------------------------------------

app.include_router(graph_router.router)
app.include_router(jobs_router.router)

# ---------------------------------------------------------------------------
# Frontend estatico
# ---------------------------------------------------------------------------

if _FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(_FRONTEND_DIR)), name="static")

    @app.get("/app", include_in_schema=False)
    async def serve_spa():
        return FileResponse(str(_FRONTEND_DIR / "index.html"))

    @app.get("/", include_in_schema=False)
    async def root_redirect():
        return FileResponse(str(_FRONTEND_DIR / "index.html"))


# ---------------------------------------------------------------------------
# Punto de entrada directo
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("src.api.main:app", host="0.0.0.0", port=8000, reload=True)
