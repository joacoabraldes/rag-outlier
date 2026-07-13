# -*- coding: utf-8 -*-
"""GET /documents — listado de lo indexado + signed URLs para mostrar PDFs.

La app consumidora nunca toca el bucket: pide acá una URL firmada con
vencimiento y renderiza el informe original.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException

from core.config import GCS_BUCKET, SIGNED_URL_TTL_S
from ingestion import manifest

log = logging.getLogger("rag.documents")

router = APIRouter()


@router.get("/documents")
def list_documents() -> dict:
    """Documentos indexados según el manifest (fecha, chunks, estado)."""
    docs = manifest.list_documents()
    return {
        "bucket": GCS_BUCKET,
        "total": len(docs),
        "documents": docs,
    }


@router.get("/documents/{blob_name:path}/url")
def document_url(blob_name: str) -> dict:
    """Signed URL (V4, GET) para el PDF. 404 si el blob no está indexado."""
    known = manifest.get_manifest()
    if blob_name not in known:
        # Permitir lookup por source_file (basename) como conveniencia.
        by_file = {r["source_file"]: r["blob_name"] for r in known.values()}
        if blob_name in by_file:
            blob_name = by_file[blob_name]
        else:
            raise HTTPException(
                status_code=404,
                detail=f"'{blob_name}' no está en el índice. Ver GET /documents.",
            )

    from ingestion.gcs import generate_signed_url

    try:
        url = generate_signed_url(blob_name)
    except Exception as e:
        log.exception("No se pudo firmar URL para %s", blob_name)
        raise HTTPException(
            status_code=502,
            detail=f"No se pudo generar la signed URL: {type(e).__name__}",
        )
    return {
        "blob_name": blob_name,
        "gs_path": f"gs://{GCS_BUCKET}/{blob_name}",
        "url": url,
        "expires_in_s": SIGNED_URL_TTL_S,
    }
