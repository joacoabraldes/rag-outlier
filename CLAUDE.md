# rag-outlier — Servicio RAG Headless

## Descripción

Servicio **sin UI** (cero frontend, todo endpoints consumibles) que indexa los
informes económicos en PDF del bucket curado
`gs://outlier-informes-clean-production/` y expone una API para que la
"terminal" de la empresa (app externa) busque, chatee sobre los documentos y
muestre el informe original. Pedido por Juan Truffa; el código fue **extraído
del repo `rag_chatbot`** (el chatbot con UI que vive en
`C:\Users\Joaco\Desktop\rag_chatbot`), sin la UI ni la capa SQL de datos
duros fx/forex. Idioma: español únicamente.

## Stack

| Componente    | Tecnología                                             |
|---------------|--------------------------------------------------------|
| Backend       | Python + FastAPI (headless)                            |
| Fuente docs   | GCS `gs://outlier-informes-clean-production/` (read-only; escriben curador/STL) |
| Vector DB     | Postgres + pgvector (Supabase) — híbrido RRF vec+BM25  |
| Embeddings    | HuggingFace `paraphrase-multilingual-MiniLM-L12-v2` (local, 384 dims) |
| LLM respuesta | OpenAI `gpt-5-mini`                                    |
| LLM rápido    | OpenAI `gpt-4.1-nano` (router, rewriter, secciones, topic tags, filtros) |
| Re-ranking    | Cross-encoder `ms-marco-MiniLM-L-6-v2` (local)         |
| Auth          | Header `X-API-Key` contra env `API_KEYS` (CSV)         |

## Estructura

```
rag-outlier/
├── server.py            # FastAPI headless: health sin auth, resto con X-API-Key
├── api/
│   ├── auth.py          # Dependency require_api_key (vacío = auth off, solo dev)
│   ├── routes.py        # POST /chat — pipeline completo, SSE o JSON (stream=false)
│   ├── search.py        # POST /search — retrieval puro (chunks+metadata+scores+gs://)
│   ├── documents.py     # GET /documents + /documents/{blob}/url (signed URL)
│   ├── reindex.py       # POST /reindex (background) + GET /reindex/status
│   ├── health.py        # /health (liveness) + /ready (DB+modelos+summary)
│   └── models.py        # ChatRequest, SearchRequest, ReindexRequest
├── core/                # Portado de rag_chatbot casi intacto
│   ├── vectorstore.py   # RRF (pgvector HNSW + FTS spanish), where estilo Chroma,
│   │                    #   summary cacheado, delete_chunks_by_file (nuevo)
│   ├── llm.py           # stream_chat con tool-loop GENÉRICO (tools/tool_executor
│   │                    #   inyectables; este servicio no expone tools al modelo)
│   ├── prompts.py       # Sin reglas de fusión SQL — solo narrativa de informes
│   └── (chunking, embedder, reranker, router, query_rewriter,
│        filter_extractor, followups, sections, taxonomy, observability,
│        db, retries, config)
├── ingestion/           # NUEVO — ingesta incremental desde GCS
│   ├── gcs.py           # list/download/signed URLs (ADC o SA JSON)
│   ├── extract.py       # pdfplumber + bloques + chunking (ex scripts/ingest.py)
│   ├── manifest.py      # tabla ingest_manifest (estado por blob)
│   └── runner.py        # diff por generation/md5, delete-then-insert,
│                        #   advisory lock pg, INGEST_DELETE_MISSING
├── schema/              # 00_setup (report_chunks) / 01_fts / 02_manifest
├── scripts/             # ingest.py (CLI = mismo runner), eval.py, trace_stats.py
└── tests/               # test_retrieval_fallback + eval/golden.jsonl
```

## Flujo

1. **Ingesta** (POST /reindex, cron externo, o `python scripts/ingest.py`):
   lista el bucket → compara `generation`/`md5` contra `ingest_manifest` →
   procesa SOLO lo nuevo/cambiado (pdfplumber → bloques por headers ALL-CAPS →
   sección vía LLM → chunking semántico → topic tags vía LLM → embeddings →
   delete-then-insert en `report_chunks`) → blobs desaparecidos del bucket se
   eliminan del índice. Nunca escribe en el bucket.
2. **Consulta** (`/chat`): rewrite condicional → router + summary + filtros en
   paralelo → retrieval híbrido RRF filtrado → rerank → LLM con citas.
   `stream=true` = SSE (tokens → `[DONE]` → `[META]` → `[SOURCES]` →
   `[FOLLOWUPS]` → `[END]`); `stream=false` = JSON único
   `{answer, meta, sources, followups}`. `followups` default false.
3. **Visualización**: la app pide `GET /documents/{blob}/url` y recibe una
   signed URL V4 con TTL para renderizar el PDF sin acceso al bucket.

## Decisiones de arquitectura

- **Sin UI y sin capa fx/forex**: este servicio es RAG documental puro. El
  tool-loop de `core/llm.py` quedó genérico (inyectable) por si la app
  consumidora quiere enchufar tools propias.
- **pgvector en lugar de "Chroma"**: Juan dijo "chroma" como genérico de "el
  índice". Se mantuvo Postgres+pgvector para conservar el híbrido RRF (BM25
  español rescata siglas/números que el embedder pierde). La interfaz está
  aislada en `core/vectorstore.py` — migrar de backend = reescribir solo ese
  módulo (el `where` ya usa sintaxis estilo Chroma).
- **Incremental por manifest**: `ingest_manifest` (blob_name PK, generation,
  md5, n_chunks, status). Corridas con error quedan `status='error'` y se
  reintentan siempre. Advisory lock (`pg_try_advisory_lock`) impide corridas
  concurrentes aunque haya réplicas.
- **Delete-then-insert por archivo**: un re-chunk puede producir menos chunks
  que antes; upsertear solo dejaría huérfanos.
- **Auth mínima viable**: una API key compartida por consumidor en `API_KEYS`
  (CSV). `/health` y `/ready` quedan abiertos para probes.

## Estado actual (2026-07-13)

- **Verificado E2E contra el bucket real**: 27 PDFs (nombres estandarizados
  `IE_`, `LCD_`, `PS_` + `YYYYMMDD`), 296 chunks, 0 errores. Ingesta
  incremental probada (nuevo/sin cambios/modificado/borrado). Endpoints
  probados con Postgres local; auth 401 OK.
- **DB**: el `.env` apunta a la MISMA Supabase de `rag_chatbot` (tiene `fx`,
  `forex` y `report_chunks` con ~378 chunks del corpus viejo
  `Las Claves del dia *.pdf`). `ingest_manifest` ya creada.
  ⚠️ **Decisión pendiente**: si se ingesta el bucket en esta misma tabla van a
  convivir duplicados (mismo informe con nombre viejo y nuevo). Opciones:
  DB/branch nuevo para este servicio, o `scripts/ingest.py --reset` (trunca
  report_chunks — rompe el corpus de rag_chatbot que usa la misma tabla).
- **GCS**: la máquina de Joaco tiene gcloud ADC con acceso de lectura al
  bucket. Las **signed URLs NO funcionan con ADC de usuario** (no puede
  firmar) — hace falta un service account con clave JSON
  (`GOOGLE_APPLICATION_CREDENTIALS`).
- **Git**: commit inicial local, **sin push** todavía a
  `github.com/joacoabraldes/rag-outlier`.

## Pendientes / preguntas abiertas con Juan

1. DB definitiva: ¿proyecto Supabase propio o compartir con rag_chatbot?
   (resuelve el problema de duplicados de arriba)
2. Service account para signed URLs (`storage.objectViewer` + clave JSON).
3. Dónde se deploya (VM / Cloud Run / la misma terminal) — el Dockerfile ya está.
4. ¿La terminal consume SSE o JSON? (soportamos ambos)
5. Trigger de reindex en prod: cron → `POST /reindex` (actual) o GCS→Pub/Sub.

## Cómo ejecutar

```bash
pip install -r requirements.txt
# .env: OPENAI_API_KEY, DATABASE_URL, GCS_BUCKET, API_KEYS, GOOGLE_APPLICATION_CREDENTIALS

# Migraciones (idempotentes)
psql "$DATABASE_URL" -f schema/00_setup.sql
psql "$DATABASE_URL" -f schema/01_fts.sql
psql "$DATABASE_URL" -f schema/02_manifest.sql

python scripts/ingest.py                  # incremental contra el bucket
python scripts/ingest.py --pdf-dir ./docs # modo dev local
uvicorn server:app --host 0.0.0.0 --port 8000

python scripts/eval.py                    # golden set (regresión de retrieval)
python -m unittest discover tests
```

## Convenciones

- Python: snake_case, type hints, docstrings es/en. Todo configurable por env
  (`core/config.py` + `validate_config()` fail-fast al startup).
- No agregar features fuera del spec. El repo origen `rag_chatbot` es la
  referencia de cualquier pieza que haya quedado atrás (ej. tools SQL).

## Instrucción para Claude

Actualizar este archivo al final de cada sesión o cuando cambie el stack, se
agregue una feature o se tome una decisión de arquitectura relevante.
