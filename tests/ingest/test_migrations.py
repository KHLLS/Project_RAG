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
