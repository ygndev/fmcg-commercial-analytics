"""ETL runs against a real PostgreSQL server.

Skipped unless FMCG_TEST_PG names a test server (see test_warehouse_sql.py).
The database fmcg_etl_test is dropped and recreated. Small generated
datasets are the input; the corruption manifest is used only to check what
the ETL detected, never as ETL input.
"""

import os
import shutil
import subprocess
from datetime import date
from decimal import Decimal
from pathlib import Path

import pandas as pd
import pytest

psycopg = pytest.importorskip("psycopg")

from fmcg_analytics.datagen.config import Config  # noqa: E402
from fmcg_analytics.datagen.generate import generate  # noqa: E402
from fmcg_analytics.etl import load, pipeline  # noqa: E402
from fmcg_analytics.etl.pipeline import LoadRefused, run  # noqa: E402

SERVER = os.environ.get("FMCG_TEST_PG")
PSQL = os.environ.get("FMCG_PSQL", "psql")
TEST_DB = "fmcg_etl_test"  # the only database these tests drop
SQL = Path(__file__).resolve().parents[1] / "sql"
TINY = Config(seed=11, start=date(2023, 1, 1), end=date(2024, 2, 29), n_skus=10,
              n_customers=6, invoice_lines=2500)

pytestmark = pytest.mark.skipif(not SERVER, reason="FMCG_TEST_PG is not set")


def psql(database, *args):
    result = subprocess.run(
        [PSQL, "-X", "-q", "-v", "ON_ERROR_STOP=1", "-d", f"{SERVER} dbname={database}", *args],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    assert result.returncode == 0, result.stderr


@pytest.fixture(scope="module")
def conninfo():
    psql("postgres", "-c", f"DROP DATABASE IF EXISTS {TEST_DB}")
    psql("postgres", "-c", f"CREATE DATABASE {TEST_DB}")
    psql(TEST_DB, "--single-transaction", "-f", str(SQL / "init.sql"))
    return f"{SERVER} dbname={TEST_DB}"


@pytest.fixture(scope="module")
def extract(tmp_path_factory):
    out = tmp_path_factory.mktemp("extract")
    generate(TINY, out)
    manifest = pd.read_csv(out / "evaluation" / "corruption_manifest.csv", dtype=str,
                           keep_default_na=False)
    return {"dirty": out / "source", "clean": out / "evaluation" / "clean", "manifest": manifest}


@pytest.fixture
def db(conninfo):
    """An empty warehouse for each test."""
    with psycopg.connect(conninfo) as conn:
        conn.execute("TRUNCATE warehouse.load_batch CASCADE")
        load.clear_warehouse(conn.cursor())
    return conninfo


def query(conninfo, statement, *params):
    with psycopg.connect(conninfo) as conn:
        return conn.execute(statement, params).fetchall()


def source_rows(folder, name):
    return pd.read_csv(folder / name, dtype=str, keep_default_na=False)


def test_clean_extract_loads_completely_and_reconciles(db, extract):
    outcome = run(extract["clean"], db)
    assert outcome.status == "succeeded"
    for name, counts in outcome.files.items():
        assert counts["rows_accepted"] == counts["rows_received"] == len(source_rows(extract["clean"], name)), name
    assert query(db, "SELECT count(*) FROM warehouse.validation_issue") == [(0,)]
    # Clean input: the independent control totals equal what was loaded.
    assert query(db, "SELECT count(*) FROM warehouse.sales_reconciliation "
                     "WHERE unexplained_net_difference <> 0 OR unexplained_line_difference <> 0 "
                     "OR control_net_amount IS NULL") == [(0,)]


def test_invoices_and_credit_notes_keep_exact_amounts(db, extract):
    run(extract["clean"], db)
    lines = source_rows(extract["clean"], "sales_lines.csv")
    expected = lines.groupby("document_type")["net_amount"].agg(lambda s: sum(map(Decimal, s)))
    loaded = dict(query(db, "SELECT document_type, sum(net_amount) FROM warehouse.fact_sales GROUP BY 1"))
    assert loaded == expected.to_dict()
    orphans = query(db, """
        SELECT count(*) FROM warehouse.fact_sales c
        LEFT JOIN warehouse.fact_sales i ON i.document_number = c.original_document_number
                                        AND i.line_number = c.original_line_number
                                        AND i.document_type = 'INV'
        WHERE c.document_type = 'CRN' AND i.document_number IS NULL""")
    assert orphans == [(0,)]
    assert query(db, "SELECT count(*) > 0 FROM warehouse.fact_sales WHERE document_type = 'CRN'") == [(True,)]


def test_staging_keeps_raw_values(db, extract):
    run(extract["dirty"], db)
    dirty = source_rows(extract["dirty"], "sales_lines.csv")
    staged = query(db, "SELECT count(*), count(*) FILTER (WHERE document_date = ''), "
                       "count(*) FILTER (WHERE document_date IS NULL) FROM staging.sales_lines")
    assert staged == [(len(dirty), int((dirty["document_date"] == "").sum()), 0)]
    bad_dates = set(dirty.loc[dirty["document_date"].str.endswith("-02-30"), "document_date"])
    assert bad_dates
    stored = {d for (d,) in query(db, "SELECT document_date FROM staging.sales_lines "
                                      "WHERE document_date LIKE '%%-02-30'")}
    assert stored == bad_dates


def test_batch_counts_reconcile_with_row_dispositions(db, extract):
    outcome = run(extract["dirty"], db)
    rows = query(db, """
        SELECT f.source_file, f.rows_received, f.rows_accepted, f.rows_rejected, f.rows_duplicate,
               count(*) FILTER (WHERE r.disposition = 'rejected'),
               count(*) FILTER (WHERE r.disposition = 'duplicate')
        FROM warehouse.load_file f
        LEFT JOIN warehouse.load_row r USING (batch_id, source_file)
        WHERE f.batch_id = %s GROUP BY 1, 2, 3, 4, 5""", outcome.batch_id)
    for name, received, accepted, rejected, duplicate, listed_rejected, listed_duplicate in rows:
        assert received == len(source_rows(extract["dirty"], name)), name
        assert (rejected, duplicate) == (listed_rejected, listed_duplicate), name
    facts = dict(query(db, """
        SELECT 'sales_lines.csv', count(*) FROM warehouse.fact_sales UNION ALL
        SELECT 'inventory_snapshots.csv', count(*) FROM warehouse.fact_inventory_snapshot UNION ALL
        SELECT 'sales_targets.csv', count(*) FROM warehouse.fact_sales_target"""))
    for name, count in facts.items():
        assert count == outcome.files[name]["rows_accepted"], name
    assert query(db, "SELECT count(*) FROM warehouse.sales_reconciliation "
                     "WHERE load_net_difference <> 0") == [(0,)]


def test_every_injected_problem_is_detected(db, extract):
    """Compare dispositions with the manifest; report extra rejections separately."""
    outcome = run(extract["dirty"], db)
    issues = pd.DataFrame(query(db, """
        SELECT i.source_file, i.source_row_number, i.rule_code, r.disposition
        FROM warehouse.validation_issue i JOIN warehouse.load_row r
          USING (batch_id, source_file, source_row_number) WHERE batch_id = %s""",
        outcome.batch_id), columns=["source_file", "row", "rule", "disposition"])
    keys = {"sales_lines.csv": ["document_number", "line_number"],
            "inventory_snapshots.csv": ["snapshot_date", "warehouse_code", "sku_code"],
            "sales_targets.csv": ["target_month", "market_code", "channel_code", "category_code"]}
    record_rows = {}
    for name, key in keys.items():
        rows = source_rows(extract["dirty"], name)
        ids = rows[key].agg("|".join, axis=1)
        record_rows[name] = pd.Series(range(1, len(rows) + 1)).groupby(ids.to_numpy()).apply(list)

    expected_rule = {"unknown_product_code": "unknown_product",
                     "unknown_customer_code": "unknown_customer"}
    undetected = []
    for m in extract["manifest"].itertuples():
        rows = set(record_rows[m.source_file][m.record_id])
        found = issues[(issues["source_file"] == m.source_file) & issues["row"].isin(rows)]
        if m.scenario in expected_rule:
            ok = (found["rule"] == expected_rule[m.scenario]).any()
        elif m.scenario == "duplicate_invoice_line":
            ok = (found["disposition"] == "duplicate").any()
        else:
            ok = (found["disposition"] == "rejected").any()
        if not ok:
            undetected.append((m.scenario, m.record_id))
    assert undetected == []

    # Rows rejected without an injected problem must be explained cascades.
    injected = {(m.source_file, r) for m in extract["manifest"].itertuples()
                for r in record_rows[m.source_file][m.record_id]}
    extra = issues[(issues["disposition"] == "rejected")
                   & ~pd.Series(list(zip(issues["source_file"], issues["row"]))).isin(injected).to_numpy()]
    assert set(extra["rule"]) <= {"original_line_rejected", "credit_note_mismatch"}


def test_failed_load_rolls_back_and_keeps_the_previous_snapshot(db, extract, monkeypatch):
    first = run(extract["clean"], db)
    before = query(db, "SELECT count(*), min(batch_id) FROM warehouse.fact_sales")

    def broken(*args):
        raise RuntimeError("simulated failure while loading targets")

    monkeypatch.setattr(pipeline.load, "load_targets", broken)
    with pytest.raises(RuntimeError, match="simulated failure"):
        run(extract["dirty"], db, replace=True)
    assert query(db, "SELECT count(*), min(batch_id) FROM warehouse.fact_sales") == before
    assert query(db, "SELECT count(DISTINCT batch_id) FROM staging.sales_lines") == [(1,)]
    assert query(db, "SELECT batch_id, status, error_message FROM warehouse.load_batch ORDER BY 1") == [
        (first.batch_id, "succeeded", None),
        (first.batch_id + 1, "failed", "RuntimeError: simulated failure while loading targets"),
    ]
    assert query(db, "SELECT count(*) FROM warehouse.load_file WHERE batch_id = %s",
                 first.batch_id + 1) == [(0,)]


def test_reruns_never_duplicate_rows(db, extract, tmp_path):
    first = run(extract["dirty"], db)
    counts = query(db, "SELECT (SELECT count(*) FROM warehouse.fact_sales), "
                       "(SELECT count(*) FROM warehouse.fact_inventory_snapshot)")

    again = run(extract["dirty"], db)
    assert (again.status, again.batch_id) == ("already_loaded", first.batch_id)

    changed = tmp_path / "changed"
    shutil.copytree(extract["dirty"], changed)
    (changed / "channels.csv").write_text(
        (changed / "channels.csv").read_text(encoding="utf-8").replace("Discounters", "Discount"),
        encoding="utf-8")
    with pytest.raises(LoadRefused, match="--replace"):
        run(changed, db)

    replaced = run(changed, db, replace=True)
    assert replaced.batch_id == first.batch_id + 1
    assert query(db, "SELECT (SELECT count(*) FROM warehouse.fact_sales), "
                     "(SELECT count(*) FROM warehouse.fact_inventory_snapshot)") == counts
    assert query(db, "SELECT DISTINCT batch_id FROM warehouse.fact_sales") == [(replaced.batch_id,)]
    assert query(db, "SELECT count(*) FROM warehouse.dim_channel WHERE channel_name = 'Discount'") == [(1,)]
    assert query(db, "SELECT count(*) FROM warehouse.dim_channel WHERE channel_key = -1") == [(1,)]


def test_missing_file_fails_the_batch(db, extract, tmp_path):
    partial = tmp_path / "partial"
    shutil.copytree(extract["clean"], partial)
    (partial / "sales_targets.csv").unlink()
    with pytest.raises(FileNotFoundError, match="sales_targets.csv"):
        run(partial, db)
    assert query(db, "SELECT status FROM warehouse.load_batch") == [("failed",)]
    assert query(db, "SELECT count(*) FROM warehouse.fact_sales") == [(0,)]


def test_evaluation_finds_no_missed_events_or_untraced_exceptions(db, extract):
    from fmcg_analytics.evaluation import evaluate

    run(extract["dirty"], db)
    with psycopg.connect(db) as conn:
        results = evaluate(extract["dirty"].parent, conn)
    assert "missed" not in set(results["events"]["result"])
    assert results["records"]["injected_rows_not_flagged"].sum() == 0
    assert results["inventory_sales_exceptions"]["untraced"].sum() == 0
