# -*- coding: utf-8 -*-
"""POST /reindex — dispara la ingesta incremental en background.

El trabajo pesado (descarga + chunking + embeddings + LLM tags) corre en
un thread para no bloquear el event loop. Estado en memoria — con una
réplica alcanza; si algún día hay varias, el advisory lock de Postgres
en el runner ya impide corridas simultáneas.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, HTTPException

from api.models import ReindexRequest
from ingestion.runner import IngestLockedError, run_ingest

log = logging.getLogger("rag.reindex")

router = APIRouter()

_state: dict = {
    "status": "idle",  # idle | running | done | error
    "started_at": None,
    "finished_at": None,
    "result": None,
    "error": None,
}
_task: Optional[asyncio.Task] = None


async def _run_background(opts: ReindexRequest) -> None:
    global _state
    try:
        result = await asyncio.to_thread(
            run_ingest,
            force=opts.force,
            skip_tags=opts.skip_tags,
            skip_sections=opts.skip_sections,
        )
        _state.update(
            status="done",
            finished_at=datetime.now(timezone.utc).isoformat(),
            result=result,
            error=None,
        )
    except IngestLockedError as e:
        _state.update(
            status="error",
            finished_at=datetime.now(timezone.utc).isoformat(),
            error=str(e),
        )
    except Exception as e:
        log.exception("Reindex background task failed")
        _state.update(
            status="error",
            finished_at=datetime.now(timezone.utc).isoformat(),
            error=f"{type(e).__name__}: {e}",
        )


@router.post("/reindex", status_code=202)
async def reindex(opts: ReindexRequest | None = None) -> dict:
    """Arranca una corrida incremental. 409 si ya hay una en curso."""
    global _task, _state
    if _state["status"] == "running":
        raise HTTPException(
            status_code=409,
            detail="Ya hay una ingesta en curso. Ver GET /reindex/status.",
        )
    opts = opts or ReindexRequest()
    _state = {
        "status": "running",
        "started_at": datetime.now(timezone.utc).isoformat(),
        "finished_at": None,
        "result": None,
        "error": None,
    }
    _task = asyncio.create_task(_run_background(opts))
    log.info(
        "[REINDEX] corrida lanzada (force=%s, skip_tags=%s, skip_sections=%s)",
        opts.force,
        opts.skip_tags,
        opts.skip_sections,
    )
    return {"status": "started", "detail": "Consultá GET /reindex/status."}


@router.get("/reindex/status")
def reindex_status() -> dict:
    """Estado/resultado de la última corrida."""
    return _state
