-- 001_chunks.sql
-- Tabel chunk resep untuk RAG (spec A1, A13, A16; kontrak data chunk).
-- Satu baris = satu potongan teks satu resep pada satu jenis potongan.
-- Dieksekusi pemilik container; lane data tidak menjalankan DDL ke database live.

CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE chunks (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    recipe_id   text    NOT NULL,
    category    text    NOT NULL,
    title       text    NOT NULL,
    chunk_type  text    NOT NULL CHECK (chunk_type IN ('bahan', 'langkah', 'lengkap')),
    content     text    NOT NULL,
    embedding   vector(384) NOT NULL,
    source_url  text    NOT NULL CHECK (length(btrim(source_url)) > 0),
    loves       integer NOT NULL DEFAULT 0,
    created_at  timestamptz NOT NULL DEFAULT now(),
    updated_at  timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT chunks_recipe_chunk_type_key UNIQUE (recipe_id, chunk_type)
);

-- Cosine sesuai A13; operator class wajib cocok dengan operator `<=>`,
-- kalau tidak, query similarity jatuh ke seq scan tanpa error.
CREATE INDEX chunks_embedding_hnsw_idx
    ON chunks USING hnsw (embedding vector_cosine_ops);

COMMENT ON COLUMN chunks.loves IS 'Metadata sitasi dari kolom Loves; bukan sinyal ranking (A16)';
COMMENT ON COLUMN chunks.source_url IS 'Tautan asal resep di Cookpad, untuk sitasi (A16)';
COMMENT ON COLUMN chunks.chunk_type IS 'bahan | langkah | lengkap (satu-satunya potongan bila salah satu kolom kosong)';
