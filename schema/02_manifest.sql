-- =========================================================================
-- 02_manifest.sql — Estado de la ingesta incremental desde GCS
--
-- Una fila por blob del bucket. El runner compara generation/md5 del
-- listado contra esta tabla para decidir qué reprocesar. Idempotente.
--
-- Cómo correr:
--   psql "$DATABASE_URL" -f schema/02_manifest.sql
--   o pegar en el SQL Editor de Supabase y "Run".
-- =========================================================================

CREATE TABLE IF NOT EXISTS ingest_manifest (
    blob_name       text PRIMARY KEY,   -- nombre completo del blob en el bucket
    source_file     text NOT NULL,      -- basename usado en outlier_chunks.source_file
    gcs_generation  bigint,             -- generation de GCS (cambia con cada overwrite)
    md5_hash        text,               -- md5 base64 del blob (segunda línea de defensa)
    pub_date        date,               -- fecha inferida del nombre del archivo
    n_chunks        int DEFAULT 0,
    status          text NOT NULL DEFAULT 'ok',  -- ok | error
    error           text,
    indexed_at      timestamptz DEFAULT now()
);

CREATE INDEX IF NOT EXISTS im_source_file_idx ON ingest_manifest (source_file);
CREATE INDEX IF NOT EXISTS im_indexed_at_idx  ON ingest_manifest (indexed_at);

DO $$
BEGIN
    RAISE NOTICE 'Tabla ingest_manifest lista.';
END $$;
