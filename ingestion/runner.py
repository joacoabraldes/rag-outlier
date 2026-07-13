# -*- coding: utf-8 -*-
"""Orquestador de la ingesta incremental.

Cada corrida:
1. Lista los PDFs del bucket (o de un directorio local en modo dev).
2. Diff contra ``ingest_manifest`` por ``generation`` (y ``md5`` como
   segunda línea de defensa): solo se procesan blobs nuevos o cambiados.
3. Por cada blob a procesar: descarga → ``process_pdf`` →
   ``delete_chunks_by_file`` + ``add_chunks`` → upsert del manifest.
4. Blobs que desaparecieron del bucket: se borran sus chunks y su fila
   (configurable con ``INGEST_DELETE_MISSING`` — el bucket es curado, un
   borrado ahí es intencional).

Un advisory lock de Postgres garantiza una sola corrida a la vez aunque
haya varias réplicas del servicio o un cron externo pegándole a /reindex.
"""

from __future__ import annotations

import base64
import hashlib
import logging
import tempfile
import time
from pathlib import Path
from typing import Dict, List, Optional

from core.config import (
    INGEST_DELETE_MISSING,
    OPENAI_MODEL_FAST,
    SIMILARITY_THRESHOLD,
)
from core.db import get_pool
from core.vectorstore import add_chunks, delete_chunks_by_file
from ingestion import manifest
from ingestion.extract import infer_date_from_filename, process_pdf

log = logging.getLogger("rag.ingest")

# Advisory lock key — arbitrario pero fijo; identifica "la ingesta" en toda
# la base. Session-level: se toma y libera sobre la misma conexión.
_LOCK_KEY = 743_291_058


class IngestLockedError(RuntimeError):
    """Otra corrida de ingesta está en curso."""


def _local_pseudo_blobs(pdf_dir: str) -> List[Dict]:
    """Modo dev sin bucket: trata un directorio local como listado de blobs.

    ``md5_hash`` se calcula sobre el contenido (mismo formato base64 que
    GCS) así el diff incremental funciona igual que contra el bucket.
    """
    out: List[Dict] = []
    for p in sorted(Path(pdf_dir).glob("**/*.pdf")):
        digest = hashlib.md5(p.read_bytes()).digest()
        out.append(
            {
                "blob_name": p.name,
                "source_file": p.name,
                "generation": None,
                "md5_hash": base64.b64encode(digest).decode("ascii"),
                "local_path": str(p),
            }
        )
    return out


def _needs_processing(blob: Dict, row: Optional[Dict], force: bool) -> bool:
    if force or row is None:
        return True
    if row.get("status") != "ok":
        return True  # corridas fallidas se reintentan siempre
    if blob.get("generation") is not None:
        return blob["generation"] != row.get("gcs_generation")
    return (blob.get("md5_hash") or "") != (row.get("md5_hash") or "")


def run_ingest(
    force: bool = False,
    pdf_dir: Optional[str] = None,
    skip_tags: bool = False,
    skip_sections: bool = False,
    delete_missing: Optional[bool] = None,
) -> Dict:
    """Corre una pasada incremental completa. Devuelve un resumen dict.

    ``pdf_dir`` activa el modo local (dev sin bucket). ``force`` reprocesa
    todo ignorando el manifest.
    """
    t0 = time.perf_counter()
    if delete_missing is None:
        delete_missing = INGEST_DELETE_MISSING

    pool = get_pool()
    # La conexión del lock se mantiene abierta durante toda la corrida —
    # los advisory locks son por sesión y deben liberarse en la misma conn.
    with pool.connection() as lock_conn:
        with lock_conn.cursor() as cur:
            cur.execute("SELECT pg_try_advisory_lock(%s)", (_LOCK_KEY,))
            if not cur.fetchone()[0]:
                raise IngestLockedError(
                    "Ya hay una ingesta en curso (advisory lock ocupado)."
                )
        try:
            return _run_locked(
                force=force,
                pdf_dir=pdf_dir,
                skip_tags=skip_tags,
                skip_sections=skip_sections,
                delete_missing=delete_missing,
                t0=t0,
            )
        finally:
            with lock_conn.cursor() as cur:
                cur.execute("SELECT pg_advisory_unlock(%s)", (_LOCK_KEY,))


def _run_locked(
    force: bool,
    pdf_dir: Optional[str],
    skip_tags: bool,
    skip_sections: bool,
    delete_missing: bool,
    t0: float,
) -> Dict:
    if pdf_dir:
        blobs = _local_pseudo_blobs(pdf_dir)
        source = f"local:{pdf_dir}"
    else:
        from ingestion.gcs import list_pdf_blobs  # import tardío: modo local no requiere GCS

        blobs = list_pdf_blobs()
        from core.config import GCS_BUCKET

        source = f"gs://{GCS_BUCKET}"

    known = manifest.get_manifest()
    seen_blob_names = {b["blob_name"] for b in blobs}

    processed: List[Dict] = []
    errors: List[Dict] = []
    skipped = 0

    log.info("[INGEST] %s: %d PDFs listados, %d en manifest", source, len(blobs), len(known))

    with tempfile.TemporaryDirectory(prefix="rag_ingest_") as tmp_dir:
        for blob in blobs:
            row = known.get(blob["blob_name"])
            if not _needs_processing(blob, row, force):
                skipped += 1
                continue

            try:
                n = _process_one(blob, tmp_dir, skip_tags, skip_sections)
                processed.append(
                    {"blob_name": blob["blob_name"], "n_chunks": n}
                )
            except Exception as e:
                log.exception("[INGEST] error procesando %s", blob["blob_name"])
                errors.append(
                    {"blob_name": blob["blob_name"], "error": f"{type(e).__name__}: {e}"}
                )
                # generation/md5 en NULL para que la próxima corrida reintente.
                manifest.upsert_row(
                    blob_name=blob["blob_name"],
                    source_file=blob["source_file"],
                    gcs_generation=None,
                    md5_hash="",
                    pub_date=infer_date_from_filename(blob["source_file"]) or None,
                    n_chunks=0,
                    status="error",
                    error=f"{type(e).__name__}: {e}",
                )

    # Blobs que ya no están en el origen.
    deleted: List[str] = []
    for blob_name, row in known.items():
        if blob_name in seen_blob_names:
            continue
        if not delete_missing:
            log.info(
                "[INGEST] %s desapareció del origen (INGEST_DELETE_MISSING=false, se conserva)",
                blob_name,
            )
            continue
        n = delete_chunks_by_file(row["source_file"])
        manifest.delete_row(blob_name)
        deleted.append(blob_name)
        log.info("[INGEST] %s eliminado del índice (%d chunks)", blob_name, n)

    summary = {
        "source": source,
        "listed": len(blobs),
        "processed": processed,
        "skipped": skipped,
        "deleted": deleted,
        "errors": errors,
        "duration_s": round(time.perf_counter() - t0, 1),
    }
    log.info(
        "[INGEST] listo: %d procesados, %d sin cambios, %d borrados, %d errores (%.1fs)",
        len(processed),
        skipped,
        len(deleted),
        len(errors),
        summary["duration_s"],
    )
    return summary


def _process_one(
    blob: Dict,
    tmp_dir: str,
    skip_tags: bool,
    skip_sections: bool,
) -> int:
    """Descarga (si hace falta), procesa y persiste un PDF. Devuelve n_chunks."""
    if "local_path" in blob:
        local_path = blob["local_path"]
    else:
        from ingestion.gcs import download_blob

        local_path = download_blob(blob["blob_name"], tmp_dir)

    source_file = blob["source_file"]
    pub_date = infer_date_from_filename(source_file)
    if not pub_date:
        log.warning(
            "[INGEST] no se pudo inferir fecha de %s — queda sin pub_date",
            source_file,
        )

    chunks = process_pdf(
        local_path,
        pub_date,
        SIMILARITY_THRESHOLD,
        OPENAI_MODEL_FAST,
        skip_tags=skip_tags,
        skip_sections=skip_sections,
    )

    # Delete-then-insert: un re-chunk puede producir menos chunks que antes;
    # solo upsertear dejaría huérfanos.
    delete_chunks_by_file(source_file)
    if chunks:
        add_chunks(chunks)

    manifest.upsert_row(
        blob_name=blob["blob_name"],
        source_file=source_file,
        gcs_generation=blob.get("generation"),
        md5_hash=blob.get("md5_hash") or "",
        pub_date=pub_date or None,
        n_chunks=len(chunks),
        status="ok",
        error=None,
    )
    return len(chunks)
