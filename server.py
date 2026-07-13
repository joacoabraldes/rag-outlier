# -*- coding: utf-8 -*-
"""FastAPI entry point — servicio RAG headless (cero UI, solo endpoints).

Rutas:
- /health, /ready                 (sin auth — probes de infra)
- /chat, /search, /collections    (auth por X-API-Key)
- /documents, /documents/{}/url   (auth por X-API-Key)
- /reindex, /reindex/status       (auth por X-API-Key)

El contrato completo queda documentado en el OpenAPI automático (/docs).
"""

import logging
from contextlib import asynccontextmanager

from dotenv import load_dotenv

load_dotenv()

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from api.auth import require_api_key, warn_if_disabled
from api.documents import router as documents_router
from api.health import router as health_router
from api.reindex import router as reindex_router
from api.routes import router as chat_router
from api.search import router as search_router
from core.config import ALLOWED_ORIGINS

log = logging.getLogger("rag")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Preload ML models + open DB pool at startup to avoid cold-start."""
    from core.config import validate_config

    validate_config()
    warn_if_disabled()
    log.info("Precargando modelos y pool de conexiones...")
    from core.db import close_pool, init_pool
    from core.embedder import get_model as get_embedder
    from core.reranker import get_model as get_reranker
    from core.vectorstore import get_collection_summary

    # Open the pool first so the summary call below reuses it.
    init_pool(min_size=2, max_size=10)
    get_embedder()
    get_reranker()
    # Warm the collection-summary cache so the first request doesn't pay the scan.
    try:
        summary = get_collection_summary()
        log.info(
            "Colección: %d docs, %d chunks, fechas %s -> %s",
            summary.get("total_docs", 0),
            summary.get("total_chunks", 0),
            summary.get("date_min"),
            summary.get("date_max"),
        )
    except Exception:
        log.exception("No se pudo precomputar el resumen de la colección")
    log.info("Modelos cargados.")
    try:
        yield
    finally:
        close_pool()


app = FastAPI(
    title="Outlier RAG Service",
    description=(
        "Servicio RAG headless sobre los informes del bucket curado. "
        "Todos los endpoints (salvo /health y /ready) requieren el header "
        "X-API-Key."
    ),
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-API-Key"],
    allow_credentials=True,
)

# Probes sin auth — Cloud Run / k8s / uptime checks.
app.include_router(health_router)

# Todo lo demás detrás de la API key.
_protected = [Depends(require_api_key)]
app.include_router(chat_router, dependencies=_protected)
app.include_router(search_router, dependencies=_protected)
app.include_router(documents_router, dependencies=_protected)
app.include_router(reindex_router, dependencies=_protected)
