# -*- coding: utf-8 -*-
"""Wrapper de Google Cloud Storage para el bucket curado de informes.

El bucket es READ-ONLY para este servicio: ahí escriben solo el curador y
STL. Nosotros listamos, bajamos PDFs para indexar y generamos signed URLs
para que la app consumidora muestre el informe original.

Auth: Application Default Credentials (ADC) o GOOGLE_APPLICATION_CREDENTIALS
apuntando al JSON del service account. Para signed URLs el SA necesita
clave privada (JSON) o permiso ``iam.serviceAccounts.signBlob``.
"""

from __future__ import annotations

import logging
from datetime import timedelta
from pathlib import Path
from typing import Dict, List, Optional

from google.cloud import storage

from core.config import GCS_BUCKET, GCS_PREFIX, SIGNED_URL_TTL_S

log = logging.getLogger("rag.gcs")

_client: Optional[storage.Client] = None


def get_client() -> storage.Client:
    """Lazy singleton — el client abre conexiones recién en el primer uso."""
    global _client
    if _client is None:
        _client = storage.Client()
    return _client


def get_bucket() -> storage.Bucket:
    return get_client().bucket(GCS_BUCKET)


def list_pdf_blobs() -> List[Dict]:
    """List all PDFs under GCS_PREFIX in the bucket.

    Returns [{"blob_name", "source_file", "generation", "md5_hash",
    "size", "updated"}, ...]. ``source_file`` es el basename — es lo que
    se persiste en outlier_chunks.source_file.
    """
    out: List[Dict] = []
    for blob in get_client().list_blobs(GCS_BUCKET, prefix=GCS_PREFIX or None):
        if not blob.name.lower().endswith(".pdf"):
            continue
        out.append(
            {
                "blob_name": blob.name,
                "source_file": blob.name.rsplit("/", 1)[-1],
                "generation": blob.generation,
                "md5_hash": blob.md5_hash or "",
                "size": blob.size,
                "updated": blob.updated.isoformat() if blob.updated else None,
            }
        )
    return out


def download_blob(blob_name: str, dest_dir: str) -> str:
    """Download one blob to ``dest_dir``. Returns the local file path."""
    dest = Path(dest_dir) / blob_name.rsplit("/", 1)[-1]
    get_bucket().blob(blob_name).download_to_filename(str(dest))
    return str(dest)


def generate_signed_url(blob_name: str, ttl_s: int | None = None) -> str:
    """V4 signed URL para que la app muestre el PDF sin acceso al bucket."""
    blob = get_bucket().blob(blob_name)
    return blob.generate_signed_url(
        version="v4",
        expiration=timedelta(seconds=ttl_s or SIGNED_URL_TTL_S),
        method="GET",
    )


def blob_exists(blob_name: str) -> bool:
    return get_bucket().blob(blob_name).exists()
