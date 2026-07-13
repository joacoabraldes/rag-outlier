# -*- coding: utf-8 -*-
"""Centralized configuration from environment variables."""

import os

OPENAI_API_KEY = os.environ.get("OPENAI_API_KEY", "")
OPENAI_MODEL = os.environ.get("OPENAI_MODEL", "gpt-5-mini")
OPENAI_MODEL_FAST = os.environ.get("OPENAI_MODEL_FAST", "gpt-4.1-nano")
EMBEDDING_MODEL = os.environ.get(
    "EMBEDDING_MODEL",
    "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2",
)
# Postgres + pgvector es el único backend vectorial. La interfaz pública de
# core/vectorstore.py (add/query/summary/delete) es lo único que el resto
# del servicio conoce — si hay que migrar de store, se reescribe solo ese
# módulo.
DATABASE_URL = os.environ.get("DATABASE_URL", "")

# --- Fuente de documentos: bucket GCS curado (read-only para este servicio) ---
GCS_BUCKET = os.environ.get("GCS_BUCKET", "outlier-informes-clean-production")
# Prefijo opcional dentro del bucket (ej. "informes/"). Vacío = raíz.
GCS_PREFIX = os.environ.get("GCS_PREFIX", "")
# Vencimiento de las signed URLs que consume la app para mostrar el PDF.
SIGNED_URL_TTL_S = int(os.environ.get("SIGNED_URL_TTL_S", "900"))

# --- Ingesta incremental ---
# Si un blob desaparece del bucket, ¿borramos sus chunks del índice?
# El bucket es curado (escriben solo el curador y STL), así que un borrado
# ahí es intencional — default true.
INGEST_DELETE_MISSING = os.environ.get(
    "INGEST_DELETE_MISSING", "true"
).strip().lower() in ("1", "true", "yes")

# --- Auth ---
# CSV de API keys válidas para el header X-API-Key. Vacío = auth deshabilitada
# (solo para desarrollo local; en deploy SIEMPRE setearla).
API_KEYS = [
    k.strip()
    for k in os.environ.get("API_KEYS", "").split(",")
    if k.strip()
]

SIMILARITY_THRESHOLD = float(os.environ.get("SIMILARITY_THRESHOLD", "0.75"))
TOP_K = int(os.environ.get("TOP_K", "8"))
RERANK_TOP_N = int(os.environ.get("RERANK_TOP_N", "5"))

# Token-aware semantic chunking. Sentences keep being grouped by cosine
# similarity, but a new chunk is forced once the running total reaches the
# target, and never exceeds the max.
CHUNK_TARGET_TOKENS = int(os.environ.get("CHUNK_TARGET_TOKENS", "400"))
CHUNK_MAX_TOKENS = int(os.environ.get("CHUNK_MAX_TOKENS", "700"))

# Hybrid retrieval: keep up to TOP_K chunks AND drop anything below this
# cosine similarity. Tuned empirically against the golden set.
SIMILARITY_THRESHOLD_RETRIEVAL = float(
    os.environ.get("SIMILARITY_THRESHOLD_RETRIEVAL", "0.30")
)

# CORS allowlist (CSV of origins). Empty defaults to localhost only.
ALLOWED_ORIGINS = [
    o.strip()
    for o in os.environ.get(
        "ALLOWED_ORIGINS", "http://localhost:8000,http://127.0.0.1:8000"
    ).split(",")
    if o.strip()
]

# Postgres statement timeout per connection (seconds).
DB_STATEMENT_TIMEOUT_S = int(os.environ.get("DB_STATEMENT_TIMEOUT_S", "15"))

# Logging format: "pretty" for dev (colorized), "json" for prod (GCP-friendly).
LOG_FORMAT = os.environ.get("LOG_FORMAT", "pretty").lower()


class ConfigError(RuntimeError):
    """Raised when required configuration is missing or invalid."""


def validate_config() -> None:
    """Fail-fast validation called at startup. Raises ConfigError on issues."""
    problems: list[str] = []

    if not OPENAI_API_KEY:
        problems.append("OPENAI_API_KEY no está seteada")
    if not DATABASE_URL:
        problems.append("DATABASE_URL no está seteada")
    if not GCS_BUCKET:
        problems.append("GCS_BUCKET no está seteada")

    if not (0.0 <= SIMILARITY_THRESHOLD <= 1.0):
        problems.append(
            f"SIMILARITY_THRESHOLD fuera de rango [0,1]: {SIMILARITY_THRESHOLD}"
        )
    if not (0.0 <= SIMILARITY_THRESHOLD_RETRIEVAL <= 1.0):
        problems.append(
            "SIMILARITY_THRESHOLD_RETRIEVAL fuera de rango [0,1]: "
            f"{SIMILARITY_THRESHOLD_RETRIEVAL}"
        )
    if TOP_K < 1:
        problems.append(f"TOP_K debe ser >=1: {TOP_K}")
    if RERANK_TOP_N < 1 or RERANK_TOP_N > TOP_K:
        problems.append(
            f"RERANK_TOP_N debe estar en [1, TOP_K={TOP_K}]: {RERANK_TOP_N}"
        )
    if CHUNK_TARGET_TOKENS < 50 or CHUNK_TARGET_TOKENS > CHUNK_MAX_TOKENS:
        problems.append(
            "CHUNK_TARGET_TOKENS debe estar en [50, CHUNK_MAX_TOKENS]: "
            f"{CHUNK_TARGET_TOKENS}"
        )
    if CHUNK_MAX_TOKENS < CHUNK_TARGET_TOKENS:
        problems.append(
            f"CHUNK_MAX_TOKENS < CHUNK_TARGET_TOKENS: {CHUNK_MAX_TOKENS} < "
            f"{CHUNK_TARGET_TOKENS}"
        )
    if SIGNED_URL_TTL_S < 60:
        problems.append(f"SIGNED_URL_TTL_S debe ser >=60: {SIGNED_URL_TTL_S}")
    if DB_STATEMENT_TIMEOUT_S < 1:
        problems.append(
            f"DB_STATEMENT_TIMEOUT_S debe ser >=1: {DB_STATEMENT_TIMEOUT_S}"
        )
    if LOG_FORMAT not in ("pretty", "json"):
        problems.append(f"LOG_FORMAT debe ser 'pretty' o 'json': {LOG_FORMAT}")

    if problems:
        raise ConfigError(
            "Configuración inválida:\n  - " + "\n  - ".join(problems)
        )
