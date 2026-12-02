"""Runs the warehouse SQL against a real PostgreSQL server through psql.

Skipped unless FMCG_TEST_PG holds libpq connection options for a server on
which the database fmcg_warehouse_test may be dropped and recreated, e.g.
FMCG_TEST_PG="host=localhost port=54329 user=postgres". Set FMCG_PSQL when
psql is not on PATH.
"""

import os
import subprocess
from pathlib import Path

import pytest

SQL = Path(__file__).resolve().parents[1] / "sql"
TEST_DB = "fmcg_warehouse_test"  # the only database these tests drop
SERVER = os.environ.get("FMCG_TEST_PG")
PSQL = os.environ.get("FMCG_PSQL", "psql")

pytestmark = pytest.mark.skipif(not SERVER, reason="FMCG_TEST_PG is not set")


def psql(database: str, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [PSQL, "-X", "-v", "ON_ERROR_STOP=1", "-d", f"{SERVER} dbname={database}", *args],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )


def count_objects() -> str:
    result = psql(TEST_DB, "-At", "-c",
                  "SELECT count(*) FROM information_schema.tables "
                  "WHERE table_schema IN ('staging', 'warehouse', 'reporting')")
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


@pytest.fixture(scope="module")
def database():
    for statement in [f"DROP DATABASE IF EXISTS {TEST_DB}", f"CREATE DATABASE {TEST_DB}"]:
        result = psql("postgres", "-c", statement)
        assert result.returncode == 0, result.stderr
    result = psql(TEST_DB, "--single-transaction", "-f", str(SQL / "init.sql"))
    assert result.returncode == 0, result.stderr
    return TEST_DB


def test_init_creates_tables_and_views(database):
    assert count_objects() == "47"  # 11 staging + 16 warehouse tables, 20 views


def test_rerun_fails_and_changes_nothing(database):
    result = psql(database, "--single-transaction", "-f", str(SQL / "init.sql"))
    assert result.returncode != 0
    assert 'schema "staging" already exists' in result.stderr
    assert count_objects() == "47"


def test_sql_suite_passes_and_leaves_no_rows(database):
    result = psql(database, "-f", str(SQL / "tests" / "warehouse_tests.sql"))
    assert result.returncode == 0, result.stderr
    assert "all warehouse tests passed" in result.stdout
    rows = psql(database, "-At", "-c", "SELECT count(*) FROM warehouse.fact_sales")
    assert rows.stdout.strip() == "0"


def test_staging_columns_match_generated_file_headers(database, small_run):
    result = psql(database, "-At", "-F", ",", "-c",
                  "SELECT table_name, string_agg(column_name, ',' ORDER BY ordinal_position) "
                  "FROM information_schema.columns WHERE table_schema = 'staging' "
                  "AND column_name NOT IN ('batch_id', 'source_file', 'source_row_number', "
                  "'ingested_at') GROUP BY table_name")
    assert result.returncode == 0, result.stderr
    staging = dict(line.split(",", 1) for line in result.stdout.splitlines())
    files = sorted((small_run["out"] / "source").glob("*.csv"))
    assert sorted(staging) == [f.stem for f in files]
    for f in files:
        assert staging[f.stem] == f.read_text(encoding="utf-8").splitlines()[0], f.name


def test_sql_suite_refuses_other_databases(database):
    result = psql("postgres", "-f", str(SQL / "tests" / "warehouse_tests.sql"))
    assert result.returncode != 0
    assert "refusing to run tests in database postgres" in result.stderr
