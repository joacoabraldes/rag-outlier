# -*- coding: utf-8 -*-
"""Liveness and readiness probes.

GCP Cloud Run / Kubernetes hits these:
- /health: process is alive (cheap, never touches deps).
- /ready: dependencies are reachable — DB pool returns SELECT 1, collection
  summary is cached, embedder/reranker are loaded. Returns 503 if anything
  is missing so the load balancer stops sending traffic.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter
from fastapi.responses import JSONResponse

log = logging.getLogger("rag.health")

router = APIRouter()


@router.get("/health")
def health() -> dict:
    """Liveness — only checks the process is up."""
    return {"status": "ok"}


@router.get("/ready")
def ready() -> JSONResponse:
    """Readiness — checks DB, models, summary cache."""
    checks: dict = {}
    healthy = True

    # DB pool
    try:
        from core.db import get_pool

        pool = get_pool()
        with pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1")
                cur.fetchone()
        checks["db"] = "ok"
    except Exception as e:
        checks["db"] = f"error: {type(e).__name__}: {e}"
        healthy = False

    # Embedder loaded
    try:
        from core.embedder import get_model as get_embedder

        get_embedder()
        checks["embedder"] = "ok"
    except Exception as e:
        checks["embedder"] = f"error: {type(e).__name__}: {e}"
        healthy = False

    # Reranker loaded
    try:
        from core.reranker import get_model as get_reranker

        get_reranker()
        checks["reranker"] = "ok"
    except Exception as e:
        checks["reranker"] = f"error: {type(e).__name__}: {e}"
        healthy = False

    # Collection summary (cached, cheap if warm)
    try:
        from core.vectorstore import get_collection_summary

        summary = get_collection_summary()
        checks["summary"] = {
            "total_docs": summary.get("total_docs", 0),
            "total_chunks": summary.get("total_chunks", 0),
        }
    except Exception as e:
        checks["summary"] = f"error: {type(e).__name__}: {e}"
        healthy = False

    body = {"status": "ok" if healthy else "degraded", "checks": checks}
    return JSONResponse(content=body, status_code=200 if healthy else 503)
