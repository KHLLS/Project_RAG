"""Contract tests for ingest.load: plan, write, idempotency, schema guard.

The two seams under test are `plan_load` (pure: rows -> index chunks) and
`write_chunks` (rows -> table, given a connection). `run` wires them with one
schema check. A fake connection stands in for psycopg, so this runs with no DSN
and no network; the fake enforces the (`recipe_id`, `chunk_type`) unique key the
same way the table does, which is what makes the second run a no-op.
"""

import csv

import pytest

from db.ingest.chunk import iter_recipes, split_heldout
from db.ingest.load import (
    HELDOUT_FRACTION,
    INSERT_SQL,
    SEED,
    LoadError,
    main,
    plan_load,
    run,
    write_chunks,
)

HEADER = ["Title", "Ingredients", "Steps", "Loves", "URL"]


def _words(text):
    return len(text.split())


class FakeCursor:
    def __init__(self, conn):
        self.conn = conn
        self.rowcount = -1
        self._one = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=None):
        if "information_schema" in sql:
            self._one = None if self.conn.nullable is None else (self.conn.nullable,)
        elif "INSERT INTO chunks" in sql:
            key = (params[0], params[3])
            if key in self.conn.rows:
                self.rowcount = 0
            else:
                self.conn.rows[key] = params
                self.rowcount = 1
        else:  # pragma: no cover - anything else means the loader grew a query
            raise AssertionError(f"unexpected SQL: {sql}")

    def fetchone(self):
        return self._one


class FakeConn:
    def __init__(self, nullable="YES"):
        self.nullable = nullable
        self.rows = {}
        self.commits = 0

    def cursor(self):
        return FakeCursor(self)

    def commit(self):
        self.commits += 1

    def close(self):
        pass


def _write_csv(directory, category, rows):
    path = directory / f"dataset-{category}.csv"
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(HEADER)
        writer.writerows(rows)
    return path


def _corpus(directory):
    """40 complete rows plus one row whose Steps is empty (a `lengkap` row)."""
    _write_csv(
        directory,
        "ayam",
        [
            [f"Ayam Resep {number}", "Ayam--Bawang--Garam", "Cuci ayam. Tumis. Sajikan.", str(number), f"/a/{number}"]
            for number in range(1, 41)
        ]
        + [["Ayam Kukus", "Ayam--Jahe", "", "0", "/a/41"]],
    )


def test_heldout_rows_never_reach_the_table(tmp_path):
    _corpus(tmp_path)
    rows = list(iter_recipes(tmp_path))
    # Expected split comes from the chunk seam, not from the loader under test.
    index_rows, heldout_rows, _ = split_heldout(rows, _words, seed=42, fraction=0.5)
    conn = FakeConn()

    stats = run(conn, rows, _words, seed=42, fraction=0.5, log=lambda line: None)

    written_ids = {key[0] for key in conn.rows}
    assert 0 < len(heldout_rows) < len(rows)
    assert written_ids.isdisjoint({row["recipe_id"] for row in heldout_rows})
    assert written_ids == {row["recipe_id"] for row in index_rows}
    assert stats["inserted"] == len(conn.rows) == stats["chunks"]
    assert stats["index"] == len(index_rows)
    assert stats["heldout"] == len(heldout_rows)


def test_plan_builds_chunks_for_index_rows_only(tmp_path):
    _corpus(tmp_path)
    rows = list(iter_recipes(tmp_path))
    index_rows, _, report = split_heldout(rows, _words, seed=42, fraction=0.5)

    chunks, plan_report = plan_load(rows, _words, seed=42, fraction=0.5)

    assert plan_report["index"] == report["index"]
    assert plan_report["truncated"] == report["truncated"]
    # Every index row is complete here except one, which yields a single
    # `lengkap` chunk: 40*2 + 1 = 81.
    assert len(index_rows) == plan_report["index"]
    assert plan_report["chunks"] == 2 * plan_report["index"] - sum(
        1 for row in index_rows if not row["steps"] or not row["ingredients"]
    )
    assert {chunk["recipe_id"] for chunk in chunks} == {
        row["recipe_id"] for row in index_rows
    }


def test_plan_keeps_one_chunk_per_type_and_no_empty_content(tmp_path):
    _corpus(tmp_path)
    chunks, report = plan_load(list(iter_recipes(tmp_path)), _words, seed=42, fraction=0.05)

    pairs = [(chunk["recipe_id"], chunk["chunk_type"]) for chunk in chunks]
    assert len(set(pairs)) == len(pairs)
    assert report["empty"] == 0
    assert all(chunk["content"].strip() for chunk in chunks)
    assert all(chunk["source_url"].strip() for chunk in chunks)


def test_second_run_inserts_nothing(tmp_path):
    _corpus(tmp_path)
    rows = list(iter_recipes(tmp_path))
    conn = FakeConn()

    first = run(conn, rows, _words, seed=42, fraction=0.05, log=lambda line: None)
    written_after_first = dict(conn.rows)
    second = run(conn, rows, _words, seed=42, fraction=0.05, log=lambda line: None)

    assert first["inserted"] > 0
    assert second["inserted"] == 0
    assert second["skipped"] == second["chunks"] == first["chunks"]
    assert conn.rows == written_after_first


def test_not_null_embedding_column_stops_before_writing(tmp_path):
    _corpus(tmp_path)
    conn = FakeConn(nullable="NO")

    with pytest.raises(LoadError, match="embedding"):
        run(conn, list(iter_recipes(tmp_path)), _words, seed=42, fraction=0.05, log=lambda line: None)

    assert conn.rows == {}
    assert conn.commits == 0


def test_missing_chunks_table_is_reported(tmp_path):
    _corpus(tmp_path)
    conn = FakeConn(nullable=None)

    with pytest.raises(LoadError, match="chunks"):
        run(conn, list(iter_recipes(tmp_path)), _words, seed=42, fraction=0.05, log=lambda line: None)


def test_main_rejects_a_seed_other_than_seed(tmp_path, monkeypatch, capsys):
    """`SEED` is the only ingest seed; another seed fails before any connection.

    The evaluator imports the same constant, so an index built with a different
    seed would silently disagree with the held-out split.
    """
    _corpus(tmp_path)
    connects = []
    monkeypatch.setattr("db.ingest.load._connect", lambda: connects.append(True))

    code = main(["--data-dir", str(tmp_path), "--seed", "43"])

    output = capsys.readouterr().out
    assert code == 3
    assert connects == []
    assert "43" in output and str(SEED) in output


def test_main_accepts_the_locked_seed_and_runs_the_loader(tmp_path, monkeypatch):
    _corpus(tmp_path)
    conn = FakeConn()
    connects = []

    def fake_connect():
        connects.append(True)
        return conn

    monkeypatch.setattr("db.ingest.load._connect", fake_connect)

    code = main(["--data-dir", str(tmp_path), "--seed", str(SEED)])

    assert code == 0
    assert connects == [True]
    assert conn.rows


def test_main_rejects_a_fraction_other_than_heldout_fraction(
    tmp_path, monkeypatch, capsys
):
    """The index side is built from one fraction; the evaluator reads the same one.

    `evals/recall.py` measures recall against a 5% held-out split. An index built
    with a smaller fraction would leave evaluator queries inside the index and
    inflate the number, so any other `--fraction` fails before connecting.
    """
    _corpus(tmp_path)
    connects = []
    monkeypatch.setattr("db.ingest.load._connect", lambda: connects.append(True))

    code = main(["--data-dir", str(tmp_path), "--fraction", "0.02"])

    output = capsys.readouterr().out
    assert code == 3
    assert connects == []
    assert "0.02" in output and str(HELDOUT_FRACTION) in output
    assert "evaluator" in output


def test_main_accepts_the_locked_fraction_and_runs_the_loader(
    tmp_path, monkeypatch
):
    _corpus(tmp_path)
    conn = FakeConn()
    connects = []

    def fake_connect():
        connects.append(True)
        return conn

    monkeypatch.setattr("db.ingest.load._connect", fake_connect)

    code = main(["--data-dir", str(tmp_path), "--fraction", str(HELDOUT_FRACTION)])

    assert code == 0
    assert connects == [True]
    assert conn.rows


def test_insert_leaves_embedding_to_the_embedding_lane():
    assert "embedding" not in INSERT_SQL
    assert "ON CONFLICT (recipe_id, chunk_type) DO NOTHING" in INSERT_SQL


def test_writes_are_batched_and_committed_per_batch(tmp_path):
    _corpus(tmp_path)
    conn = FakeConn()
    chunks, _ = plan_load(list(iter_recipes(tmp_path)), _words, seed=42, fraction=0.05)

    inserted, skipped = write_chunks(conn, chunks, batch_size=7, log=lambda line: None)

    assert inserted == len(chunks) and skipped == 0
    assert conn.commits == -(-len(chunks) // 7)
