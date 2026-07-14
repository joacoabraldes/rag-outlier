-- =========================================================================
-- 00_setup.sql — vector store setup for rag-outlier
--
-- Idempotente: se puede correr varias veces sin romper.
-- Aplicar antes del primer ingest de PDFs.
--
-- La tabla se llama outlier_chunks (índices oc_*) para poder convivir en la
-- misma DB con el report_chunks de rag_chatbot sin duplicados ni colisiones
-- de nombres de índice.
--
-- Cómo correr:
--   psql "$DATABASE_URL" -f schema/00_setup.sql
--   o pegar en el SQL Editor de Supabase y "Run".
-- =========================================================================

-- pgvector ya quedó habilitado desde el dashboard, pero por idempotencia:
CREATE EXTENSION IF NOT EXISTS vector;

-- -------------------------------------------------------------------------
-- outlier_chunks — un row por chunk indexado.
--
-- Schema espejado del metadata que produce la ingesta (ingestion/extract.py).
-- vector(384) coincide con la dim del embedder local
-- (paraphrase-multilingual-MiniLM-L12-v2). Si en el futuro migramos a
-- text-embedding-3-small habrá que crear una columna nueva o re-crear
-- la tabla con vector(1536).
-- -------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS outlier_chunks (
    id            bigserial PRIMARY KEY,
    chunk_id      text UNIQUE NOT NULL,
    source_file   text NOT NULL,
    pub_date      date,
    page_number   int,
    block_index   int,
    block_header  text,
    section       text NOT NULL DEFAULT 'resumen',
    chunk_index   int,
    text_chunk    text NOT NULL,
    -- topic_keys como array nativo en lugar de string CSV — habilita índice GIN.
    topic_keys    text[] DEFAULT ARRAY[]::text[],
    -- topic_tags se mantiene como string legible para el header del prompt.
    topic_tags    text DEFAULT '',
    embedding     vector(384) NOT NULL,
    created_at    timestamptz DEFAULT now()
);

-- -------------------------------------------------------------------------
-- Índices
--
-- Prefijo oc_ (NO rc_): en la DB compartida ya existen índices rc_* sobre
-- report_chunks; con IF NOT EXISTS y el mismo nombre, el índice de esta
-- tabla NO se crearía y fallaría silenciosamente.
-- -------------------------------------------------------------------------

-- B-tree sobre fechas: usado en filtros tipo BETWEEN y en la summary query.
CREATE INDEX IF NOT EXISTS oc_pub_date_idx
    ON outlier_chunks (pub_date);

-- B-tree sobre section: pre-filtro estructural.
CREATE INDEX IF NOT EXISTS oc_section_idx
    ON outlier_chunks (section);

-- B-tree sobre source_file: filtros por archivo específico.
CREATE INDEX IF NOT EXISTS oc_source_file_idx
    ON outlier_chunks (source_file);

-- GIN sobre topic_keys (array): consultas con topic_keys && ARRAY['fx', 'tasas'].
CREATE INDEX IF NOT EXISTS oc_topic_keys_gin_idx
    ON outlier_chunks USING gin (topic_keys);

-- HNSW sobre embedding: búsqueda vectorial con coseno.
-- ops = vector_cosine_ops; el embedder produce vectores normalizados.
-- Si la colección crece >100k filas conviene tunear m / ef_construction.
CREATE INDEX IF NOT EXISTS oc_embedding_hnsw_idx
    ON outlier_chunks USING hnsw (embedding vector_cosine_ops);

-- -------------------------------------------------------------------------
-- Sanity checks (no rompen si ya existen)
-- -------------------------------------------------------------------------
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'vector') THEN
        RAISE EXCEPTION 'pgvector no está habilitado. Habilitarlo desde Database > Extensions en Supabase.';
    END IF;
END $$;
