# -*- coding: utf-8 -*-
"""Estado de la ingesta incremental — tabla ``ingest_manifest``.

Una fila por blob del bucket. El runner compara ``gcs_generation`` /
``md5_hash`` del listado contra esta tabla para decidir qué reprocesar.
"""

from __future__ import annotations

from typing import Dict, List, Optional

from core.db import get_pool


def get_manifest() -> Dict[str, Dict]:
    """Full manifest keyed by blob_name."""
    pool = get_pool()
    out: Dict[str, Dict] = {}
    with pool.connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT blob_name, source_file, gcs_generation, md5_hash,
                   pub_date, n_chunks, status, error, indexed_at
            FROM ingest_manifest
            """
        )
        for row in cur.fetchall():
            out[row[0]] = {
                "blob_name": row[0],
                "source_file": row[1],
                "gcs_generation": row[2],
                "md5_hash": row[3] or "",
                "pub_date": row[4].isoformat() if row[4] else None,
                "n_chunks": row[5],
                "status": row[6],
                "error": row[7],
                "indexed_at": row[8].isoformat() if row[8] else None,
            }
    return out


def upsert_row(
    blob_name: str,
    source_file: str,
    gcs_generation: Optional[int],
    md5_hash: str,
    pub_date: Optional[str],
    n_chunks: int,
    status: str = "ok",
    error: Optional[str] = None,
) -> None:
    pool = get_pool()
    with pool.connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO ingest_manifest (
                blob_name, source_file, gcs_generation, md5_hash,
                pub_date, n_chunks, status, error, indexed_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, now())
            ON CONFLICT (blob_name) DO UPDATE SET
                source_file    = EXCLUDED.source_file,
                gcs_generation = EXCLUDED.gcs_generation,
                md5_hash       = EXCLUDED.md5_hash,
                pub_date       = EXCLUDED.pub_date,
                n_chunks       = EXCLUDED.n_chunks,
                status         = EXCLUDED.status,
                error          = EXCLUDED.error,
                indexed_at     = now()
            """,
            (
                blob_name,
                source_file,
                gcs_generation,
                md5_hash,
                pub_date or None,
                n_chunks,
                status,
                error,
            ),
        )
        conn.commit()


def delete_row(blob_name: str) -> None:
    pool = get_pool()
    with pool.connection() as conn, conn.cursor() as cur:
        cur.execute(
            "DELETE FROM ingest_manifest WHERE blob_name = %s", (blob_name,)
        )
        conn.commit()


def list_documents() -> List[Dict]:
    """Listado para GET /documents — ordenado por fecha descendente."""
    pool = get_pool()
    out: List[Dict] = []
    with pool.connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT blob_name, source_file, pub_date, n_chunks, status,
                   error, indexed_at
            FROM ingest_manifest
            ORDER BY pub_date DESC NULLS LAST, source_file
            """
        )
        for row in cur.fetchall():
            out.append(
                {
                    "blob_name": row[0],
                    "source_file": row[1],
                    "pub_date": row[2].isoformat() if row[2] else None,
                    "n_chunks": row[3],
                    "status": row[4],
                    "error": row[5],
                    "indexed_at": row[6].isoformat() if row[6] else None,
                }
            )
    return out
