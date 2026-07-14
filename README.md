# rag-outlier — Servicio RAG headless

Servicio **sin UI** que indexa los informes en PDF del bucket curado
`gs://outlier-informes-clean-production/` (extracción de texto + metadata +
embeddings **incrementales**) y expone endpoints para que otra app (la
terminal) consulte los documentos, chatee sobre ellos y muestre el informe
original.

Extraído del repo `rag_chatbot`: mismo pipeline de retrieval (híbrido
RRF vec+BM25, filtros de metadata, re-ranking con cross-encoder), sin la
UI ni la capa de datos duros fx/forex.

## Arquitectura

```
gs://outlier-informes-clean-production/   (read-only: escriben curador/STL)
        │  POST /reindex (o cron / CLI)
        ▼
ingestion/runner.py  ── diff incremental contra ingest_manifest (generation/md5)
        │  pdfplumber → chunking semántico → secciones + topic tags (LLM)
        ▼
Postgres + pgvector (outlier_chunks + ingest_manifest)
        │
        ▼
API FastAPI ── /chat (SSE o JSON) · /search · /documents · signed URLs
        │
        ▼
Terminal / app consumidora (header X-API-Key)
```

- **Vector store**: Postgres + pgvector con retrieval híbrido
  [RRF](https://dl.acm.org/doi/10.1145/1571941.1572114) (cosine HNSW + FTS
  español). La interfaz está aislada en `core/vectorstore.py` — si hubiera
  que migrar de backend, se reescribe solo ese módulo.
- **Embeddings**: `paraphrase-multilingual-MiniLM-L12-v2` local (384 dims,
  sin costo por token, los PDFs no salen de la infra).
- **LLM**: `gpt-5-mini` para respuestas, `gpt-4.1-nano` para clasificación
  de intención, reescritura de queries, secciones y topic tags.

## Setup

```bash
pip install -r requirements.txt
# Crear .env con las variables de la sección "Variables de entorno" (abajo)

# Migraciones (idempotentes)
psql "$DATABASE_URL" -f schema/00_setup.sql
psql "$DATABASE_URL" -f schema/01_fts.sql
psql "$DATABASE_URL" -f schema/02_manifest.sql

# Primera ingesta (incremental — solo procesa lo nuevo/cambiado)
python scripts/ingest.py                  # contra el bucket GCS
python scripts/ingest.py --pdf-dir ./docs # modo dev con PDFs locales

# Servidor
uvicorn server:app --host 0.0.0.0 --port 8000
```

Docker: `docker build -t rag-outlier . && docker run --env-file .env -p 8000:8000 rag-outlier`

### Credenciales GCS

Service account con `roles/storage.objectViewer` sobre el bucket. Para las
signed URLs el SA necesita clave privada: bajar el JSON y apuntar
`GOOGLE_APPLICATION_CREDENTIALS` a ese archivo (o correr con ADC +
`iam.serviceAccounts.signBlob`).

## Contrato de endpoints

OpenAPI completo en `/docs`. Todos menos `/health` y `/ready` requieren el
header `X-API-Key` (keys válidas en la env `API_KEYS`, CSV).

| Método | Ruta | Descripción |
|---|---|---|
| GET | `/health` | Liveness (sin deps) |
| GET | `/ready` | Readiness: DB + modelos + summary (503 si algo falta) |
| POST | `/chat` | Pipeline RAG completo. `stream=true` → SSE; `stream=false` → JSON |
| POST | `/search` | Retrieval puro: chunks + metadata + scores + ruta `gs://` |
| GET | `/documents` | Documentos indexados (fecha, n_chunks, estado) |
| GET | `/documents/{blob}/url` | Signed URL con TTL para mostrar el PDF |
| POST | `/reindex` | Dispara ingesta incremental en background (202 / 409) |
| GET | `/reindex/status` | Estado/resultado de la última corrida |
| GET | `/collections` | Colecciones disponibles (una fija) |

### POST /chat

```jsonc
// Request
{
  "query": "¿Qué pasó con el dólar en abril?",
  "show_sources": true,     // citas [N] en la respuesta + payload de fuentes
  "history": [{"role": "user", "content": "..."}],  // opcional, máx 20
  "stream": true,           // false → JSON único
  "followups": false        // true → 3 preguntas sugeridas (LLM call extra)
}
```

**`stream=true`** — SSE (`text/event-stream`), eventos `data:` en orden:
tokens JSON-encoded → `[DONE]` → `[META] {...}` → `[SOURCES] [...]` (si
`show_sources`) → `[FOLLOWUPS] [...]` (si `followups`) → `[END]`.

**`stream=false`** — un JSON:

```jsonc
{
  "answer": "…",
  "meta": {"request_id": "…", "retrieve": true, "chunks": 5, "cost_usd": 0.0012, ...},
  "sources": [{"index": 1, "source_file": "…", "pub_date": "…", "page_number": 2, "text": "…"}],
  "followups": []
}
```

### POST /search

```jsonc
// Request
{
  "query": "brecha cambiaria",
  "k": 8,
  "where": {"section": {"$in": ["fx"]}},  // opcional, sintaxis estilo Chroma
  "rerank": true,
  "auto_filter": false   // true → extraer filtros de la query con LLM
}
// Response: {"results": [{"chunk_id", "text", "metadata", "similarity",
//   "rrf_score", "rerank_score", "blob_name", "gs_path"}], ...}
```

### Ingesta incremental

Estado por blob en la tabla `ingest_manifest` (generation/md5 de GCS). En
cada corrida: se listan los PDFs del bucket, se procesan solo los nuevos o
cambiados (delete-then-insert de sus chunks), y los que desaparecieron del
bucket se eliminan del índice (`INGEST_DELETE_MISSING=false` para
conservarlos). Un advisory lock de Postgres impide corridas simultáneas.

Trigger recomendado: cron externo pegándole a `POST /reindex` (o el CLI
`scripts/ingest.py` en un scheduler). Evolucionable a GCS → Pub/Sub.

## Evaluación y observabilidad

```bash
python scripts/eval.py             # golden set: router/recall/file-hit/filtros
python scripts/trace_stats.py      # p50/p95 por etapa, costo, tokens (logs/traces.jsonl)
python -m unittest discover tests  # unit tests
```

Cada request de `/chat` escribe un trace JSONL en `logs/traces.jsonl` con
spans por etapa, tokens reales por modelo y costo estimado.

## Variables de entorno

Obligatorias (`validate_config()` corta el arranque si faltan):

| Variable | Descripción |
|---|---|
| `OPENAI_API_KEY` | Key de OpenAI (respuestas + clasificación) |
| `DATABASE_URL` | Postgres con pgvector (`postgresql://user:pass@host:5432/db`) |
| `GCS_BUCKET` | Bucket de PDFs (default `outlier-informes-clean-production`) |

Necesarias en cualquier deploy real:

| Variable | Descripción |
|---|---|
| `API_KEYS` | CSV de keys válidas para `X-API-Key`. Vacía = auth off (solo dev) |
| `GOOGLE_APPLICATION_CREDENTIALS` | JSON del service account (ingesta + signed URLs). Sin esto, la ingesta usa ADC y las signed URLs fallan |

Opcionales (defaults en `core/config.py`):

| Variable | Default | Descripción |
|---|---|---|
| `OPENAI_MODEL` | `gpt-5-mini` | LLM de respuestas |
| `OPENAI_MODEL_FAST` | `gpt-4.1-nano` | Router, rewriter, secciones, tags, filtros |
| `EMBEDDING_MODEL` | `paraphrase-multilingual-MiniLM-L12-v2` | Embedder local (384 dims) |
| `GCS_PREFIX` | *(vacío)* | Subcarpeta del bucket |
| `SIGNED_URL_TTL_S` | `900` | Vencimiento de las signed URLs |
| `INGEST_DELETE_MISSING` | `true` | Borrar del índice los blobs que desaparecen del bucket |
| `TOP_K` / `RERANK_TOP_N` | `8` / `5` | Candidatos de retrieval / sobrevivientes del rerank |
| `SIMILARITY_THRESHOLD_RETRIEVAL` | `0.30` | Piso de similitud coseno para chunks solo-vec |
| `CHUNK_TARGET_TOKENS` / `CHUNK_MAX_TOKENS` | `400` / `700` | Tamaño del chunking semántico |
| `ALLOWED_ORIGINS` | localhost | CSV de orígenes CORS |
| `DB_STATEMENT_TIMEOUT_S` | `15` | Timeout de statements en Postgres |
| `LOG_FORMAT` | `pretty` | `json` para prod (GCP-friendly) |
