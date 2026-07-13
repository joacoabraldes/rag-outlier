# -*- coding: utf-8 -*-
"""POST /search — retrieval puro, sin LLM de respuesta.

Para consumidores que arman su propio prompt (la terminal, otro agente).
Devuelve chunks con metadata completa, scores y la ruta gs:// del PDF de
origen para poder pedir la signed URL después.
"""

from __future__ import annotations

import logging
import time

from fastapi import APIRouter

from api.models import SearchRequest
from core.config import GCS_BUCKET, RERANK_TOP_N
from core.filter_extractor import extract_retrieval_filter
from core.reranker import rerank
from core.vectorstore import get_collection_summary_async, query_chunks_async
from ingestion import manifest

log = logging.getLogger("rag.search")

router = APIRouter()


@router.post("/search")
async def search(req: SearchRequest) -> dict:
    t0 = time.perf_counter()

    where = req.where
    extracted_filter: dict = {}
    if where is None and req.auto_filter:
        summary = await get_collection_summary_async()
        f_info = await extract_retrieval_filter(req.query, summary)
        where = f_info.get("where")
        extracted_filter = f_info.get("extracted", {})

    chunks = await query_chunks_async(req.query, k=req.k, where=where)

    used_fallback = False
    if not chunks and where is not None:
        chunks = await query_chunks_async(req.query, k=req.k, where=None)
        used_fallback = True

    if req.rerank and chunks:
        chunks = rerank(req.query, chunks, top_n=req.rerank_top_n or RERANK_TOP_N)

    # source_file -> blob_name para armar la ruta gs:// (el manifest es chico).
    blob_by_file = {
        row["source_file"]: row["blob_name"]
        for row in manifest.get_manifest().values()
    }

    results = []
    for chunk in chunks:
        md = chunk["metadata"]
        blob_name = blob_by_file.get(md.get("source_file", ""))
        results.append(
            {
                "chunk_id": chunk.get("id"),
                "text": chunk.get("text", ""),
                "metadata": md,
                "similarity": chunk.get("similarity"),
                "rrf_score": chunk.get("rrf_score"),
                "rerank_score": chunk.get("rerank_score"),
                "blob_name": blob_name,
                "gs_path": f"gs://{GCS_BUCKET}/{blob_name}" if blob_name else None,
            }
        )

    dt = (time.perf_counter() - t0) * 1000
    log.info(
        "\033[36m[SEARCH]\033[0m '%s' → %d chunks (%.0fms)%s",
        req.query[:60],
        len(results),
        dt,
        " [fallback sin filtros]" if used_fallback else "",
    )
    return {
        "query": req.query,
        "results": results,
        "where": where,
        "extracted_filter": extracted_filter,
        "used_fallback": used_fallback,
        "duration_ms": round(dt),
    }
