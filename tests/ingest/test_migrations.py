"""Contract tests for `chunks.embedding` nullability across migrations 001/002.

The seam under test is the migration pair on disk, not the database: these
tests read the SQL and assert the statements the two-stage flow depends on.
No DSN, no connection, no Docker, no DDL.

Direction of dependency: `ingest.load` writes a chunk before any embedding
model exists, so the table must accept `embedding IS NULL`; `rag.embed` is the
only writer of the vector. 001 is already applied to the container and is
therefore frozen: changing it would make the applied database and the repo
disagree, so the fix is migration 002.

The rollback is the dangerous direction. It must never destroy recipe text to
make the column NOT NULL again: a NULL vector is not model A1 output, and
deleting chunks breaks the 29.610-chunk contract. So it refuses to run while a
chunk is unembedded, and the guard shares one transaction with the DDL.
"""

from pathlib import Path

MIGRATIONS = Path(__file__).resolve().parents[2] / "db" / "migrations"
UP_002 = MIGRATIONS / "002_embedding_nullable.sql"
DOWN_002 = MIGRATIONS / "002_embedding_nullable.down.sql"
UP_001 = MIGRATIONS / "001_chunks.sql"
UP_003 = MIGRATIONS / "003_title_trgm.sql"
DOWN_003 = MIGRATIONS / "003_title_trgm.down.sql"
UP_004 = MIGRATIONS / "004_qwen_embedding_shadow.sql"
DOWN_004 = MIGRATIONS / "004_qwen_embedding_shadow.down.sql"
UP_005 = MIGRATIONS / "005_qwen_embedding_hnsw.sql"
DOWN_005 = MIGRATIONS / "005_qwen_embedding_hnsw.down.sql"


def _sql(path):
    """File text with whitespace collapsed, so formatting is not the contract."""
    return " ".join(path.read_text(encoding="utf-8").split())


def _flat(path):
    return _sql(path).lower()


def _code(path):
    """SQL with `--` comments stripped: statements are the contract, prose is not."""
    lines = [
        line.split("--", 1)[0]
        for line in path.read_text(encoding="utf-8").splitlines()
    ]
    return " ".join(" ".join(lines).split()).lower()


def test_forward_migration_drops_not_null():
    assert UP_002.exists(), f"missing {UP_002.name}"
    assert "alter table chunks alter column embedding drop not null;" in _flat(UP_002)


def test_forward_migration_records_the_two_stage_reason():
    # The comment is the only place the next reader learns why the column is
    # nullable; it must name the second-stage writer, not just say "nullable".
    assert "rag.embed" in _flat(UP_002)


def test_001_is_frozen_and_still_declares_not_null():
    # 001 was applied and verified; rewriting it would desync repo and database.
    text = _flat(UP_001)
    assert "embedding vector(384) not null" in text
    assert "drop not null" not in text


def test_down_migration_restores_not_null():
    assert DOWN_002.exists(), f"missing {DOWN_002.name}"
    assert "alter table chunks alter column embedding set not null;" in _code(DOWN_002)


def test_down_migration_never_deletes_recipe_text():
    # The old rollback deleted every unembedded chunk. Half-finished embedding
    # would have destroyed 19.610 rows of recipe text permanently.
    assert "delete from" not in _code(DOWN_002)


def test_down_migration_blocks_while_any_embedding_is_missing():
    # Guard, not a report: refuse to proceed and name the command that fixes it.
    text = _code(DOWN_002)
    assert "embedding is null" in text, "the guard must count unembedded chunks"
    assert "raise exception" in text, "a notice is not protection"

    guard = text.index("raise exception")
    message = text[guard : text.index(";", guard)]
    assert "%" in message, "the exception must report how many chunks are pending"
    assert "python -m rag.embed" in message, "the message must name the fix"


def test_down_migration_guards_and_alters_in_one_transaction():
    # `ingest.load` commits per batch, so a guard outside the DDL transaction
    # leaves a window where a NULL row lands between check and ALTER.
    text = _code(DOWN_002)
    begin = text.index("begin;")
    guard = text.index("raise exception")
    restoring = text.index("alter table chunks alter column embedding set not null;")
    commit = text.index("commit;")
    assert begin < guard < restoring < commit


# --- 003: trigram index on chunks.title (ADR 0002, OPEN-7) -------------------
#
# Same seam as above: the SQL on disk is the contract, nothing connects. The
# hybrid retriever (ADR 0002) scores cosine and `similarity(title, query)`
# together, and the index is prepared for trigram *predicates* that the query
# does not have yet. The current query uses `similarity()` only as a sort score,
# so the planner is predicted to scan every embedded row with or without the
# index: that is a prediction from the query shape, not a measured `EXPLAIN`.
# 003 is not applied, so no plan has been observed. These tests read SQL text
# only and assert the DDL exists and is well-formed, not that a plan uses it.


def test_003_forward_creates_the_trigram_extension_idempotently():
    # `pg_trgm` ships in pgvector/pgvector:pg17, but the migration must not
    # assume the image: a re-run on an already-extended database must be a no-op.
    assert UP_003.exists(), f"missing {UP_003.name}"
    assert "create extension if not exists pg_trgm;" in _code(UP_003)


def test_003_forward_builds_a_gin_index_using_gin_trgm_ops():
    # GIN + `gin_trgm_ops` is the operator class that can back `%`, `ILIKE`,
    # and threshold predicates; a btree on `title` cannot serve `%` at all.
    # Presence only: the ORDER BY-only `similarity()` call is predicted not to
    # use this index either way, so no test here claims a plan shape.
    text = _code(UP_003)
    assert "create index if not exists chunks_title_trgm_idx" in text
    assert "on chunks using gin (title gin_trgm_ops);" in text


def test_003_forward_changes_no_table_and_no_data():
    # This migration only adds a retrieval path. Schema and rows are 001/002's
    # business; a stray ALTER or DELETE here would land live with no rollback
    # that can restore it.
    text = _code(UP_003)
    for forbidden in ("alter table", "drop table", "drop column", "delete from", "update chunks", "insert into"):
        assert forbidden not in text, f"003 must not contain `{forbidden}`"


def test_003_down_drops_the_index_it_created_only():
    assert DOWN_003.exists(), f"missing {DOWN_003.name}"
    text = _code(DOWN_003)
    assert "drop index if exists chunks_title_trgm_idx;" in text
    assert text.count("drop index") == 1, "rollback must not drop any other index"
    # 001's HNSW index is the vector path ADR 0002 keeps as a candidate source.
    assert "chunks_embedding_hnsw_idx" not in text


def test_003_down_drops_index_before_extension_in_one_transaction():
    # DROP EXTENSION ... CASCADE would take the index with it and mask the
    # ordering bug, so the index goes first and the whole pair shares one
    # transaction: a half-applied rollback must not leave the extension gone
    # while the index still references its operator class.
    text = _code(DOWN_003)
    begin = text.index("begin;")
    index = text.index("drop index if exists chunks_title_trgm_idx;")
    extension = text.index("drop extension if exists pg_trgm;")
    commit = text.index("commit;")
    assert begin < index < extension < commit


# --- 004: shadow column `embedding_qwen vector(1024)` (embedding-qwen3) ------
#
# Same seam: the SQL on disk is the contract. 004 is additive on purpose
# (ADR 0005): the 384 column and its HNSW index stay exactly as 001/002 left
# them, so the backfill can be abandoned and the old retrieval still works. The
# new column is nullable for the duration of the backfill and gets no default;
# 005 builds its index only after the writes are done.


def test_004_forward_adds_a_nullable_1024_column():
    assert UP_004.exists(), f"missing {UP_004.name}"
    text = _code(UP_004)
    assert "alter table chunks add column embedding_qwen vector(1024);" in text
    # Nullable while backfill runs, and no default: a default vector would be a
    # fake embedding that retrieval cannot tell from a real one.
    assert "not null" not in text
    assert "default" not in text


def test_004_forward_leaves_the_384_column_and_its_index_untouched():
    # ADR 0005 chose a shadow column over a rename so rollback is a code revert,
    # not a DDL reversal. Any ALTER/RENAME/DROP here would break that promise.
    text = _code(UP_004)
    for forbidden in (
        "alter column",
        "rename",
        "drop column",
        "drop table",
        "update chunks",
        "delete from",
        "insert into",
    ):
        assert forbidden not in text, f"004 must not contain `{forbidden}`"


def test_004_forward_builds_no_index():
    # 005 owns the HNSW index: writing 29.610 vectors should not maintain an
    # index no query reads yet (spec Solution 2).
    assert "index" not in _code(UP_004)


def test_004_down_drops_only_the_shadow_column():
    assert DOWN_004.exists(), f"missing {DOWN_004.name}"
    text = _code(DOWN_004)
    assert "drop column if exists embedding_qwen;" in text
    assert text.count("drop column") == 1, "rollback must not drop any other column"
    for forbidden in ("delete from", "update chunks", "drop table", "alter column"):
        assert forbidden not in text, f"004 down must not contain `{forbidden}`"


def test_004_down_says_the_384_column_survives():
    # The reader must learn that dropping the shadow vector keeps the old one.
    assert "384" in _flat(DOWN_004)


# --- 005: HNSW index on `embedding_qwen`, built after the backfill -----------


def test_005_forward_builds_the_hnsw_index_on_the_new_column():
    assert UP_005.exists(), f"missing {UP_005.name}"
    text = _code(UP_005)
    assert (
        "create index chunks_embedding_qwen_hnsw_idx on chunks using hnsw "
        "(embedding_qwen vector_cosine_ops);"
    ) in text


def test_005_forward_keeps_the_old_index_and_leaves_the_column_nullable():
    text = _code(UP_005)
    assert "chunks_embedding_hnsw_idx" not in text, "the 384 index is not 005's to touch"
    assert "not null" not in text, "NOT NULL is 006, after the flip and evaluation"
    for forbidden in ("alter table", "update chunks", "delete from"):
        assert forbidden not in text, f"005 must not contain `{forbidden}`"


def test_005_down_drops_only_the_new_index():
    assert DOWN_005.exists(), f"missing {DOWN_005.name}"
    text = _code(DOWN_005)
    assert "drop index if exists chunks_embedding_qwen_hnsw_idx;" in text
    assert text.count("drop index") == 1, "rollback must not drop any other index"
    assert "chunks_embedding_hnsw_idx" not in text

