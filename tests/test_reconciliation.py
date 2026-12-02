"""Reconciliation and data quality views on a hand-built extract.

Every expected figure below is worked out from the rows in `extract()`.
Skipped unless FMCG_TEST_PG names a test server; the database
fmcg_recon_test is dropped and recreated.
"""

import os
import subprocess
from decimal import Decimal
from pathlib import Path

import pandas as pd
import pytest

psycopg = pytest.importorskip("psycopg")

from fmcg_analytics.etl import load  # noqa: E402
from fmcg_analytics.etl.pipeline import run  # noqa: E402
from tests.test_etl_validation import CREDIT, INVOICE, MASTERS  # noqa: E402

SERVER = os.environ.get("FMCG_TEST_PG")
PSQL = os.environ.get("FMCG_PSQL", "psql")
TEST_DB = "fmcg_recon_test"  # the only database these tests drop
SQL = Path(__file__).resolve().parents[1] / "sql"

pytestmark = pytest.mark.skipif(not SERVER, reason="FMCG_TEST_PG is not set")

# 12 x 1.73 = 20.76
DOZEN = {"quantity": "12", "gross_amount": "20.76", "discount_amount": "0.00",
         "net_amount": "20.76", "cost_amount": "11.04"}


def line(number, date, **changes):
    return {**INVOICE, **DOZEN, "document_number": f"INV-2023-{number:06d}",
            "document_date": date, **changes}


SALES = [
    INVOICE,                                              # 1 Jan, 24 units, net 36.33
    INVOICE,                                              # 2 exact duplicate
    CREDIT,                                               # 3 returns 12, net -18.17, OVERSTOCK
    line(2, "2023-01-03", net_amount="20.70"),            # 4 net mismatch: implies 20.76
    line(3, "2023-01-04", discount_amount="2.00", net_amount=""),  # 5 no net: implies 18.76
    {**INVOICE, "document_number": "INV-2023-000004", "document_date": "2023-02-30"},  # 6
    line(5, "2033-02-01"),                                # 7 ten years ahead
    line(6, "2023-02-01"),                                # 8 Feb, accepted
    line(7, "2023-02-02", sku_code="SKU-999999"),         # 9 unknown product, accepted
    line(8, "2023-01-05", quantity="", customer_code=""),  # 10 two issues, implies 12 units
]
# What the source system posted: row 6 was really a January line, row 7 a
# February one; rows 4, 5 and 10 at their true values.
CONTROL = [
    {"period_month": "2023-01", "document_type": "INV", "line_count": "5", "quantity": "84",
     "net_amount": "132.94"},
    {"period_month": "2023-01", "document_type": "CRN", "line_count": "1", "quantity": "-12",
     "net_amount": "-18.17"},
    {"period_month": "2023-02", "document_type": "INV", "line_count": "3", "quantity": "36",
     "net_amount": "62.28"},
]


def snapshot(date, opening, shipped=0, returned=0):
    closing = opening + returned - shipped
    return {"snapshot_date": date, "warehouse_code": "WH-DE01", "sku_code": "SKU-100001",
            "opening_qty": str(opening), "received_qty": "0", "returned_qty": str(returned),
            "shipped_qty": str(shipped), "closing_qty": str(closing)}


INVENTORY = [
    snapshot("2023-01-02", 100, shipped=30),   # invoiced 24: quantity_mismatch
    snapshot("2023-01-03", 70, shipped=12),    # invoice rejected: missing_sales
    snapshot("2023-01-10", 58, returned=12),   # OVERSTOCK credit note: matched
    snapshot("2023-01-11", 70),                # nothing on either side: matched
    snapshot("2023-02-02", 70, shipped=12),    # sold under an unknown SKU: missing_sales
]                                              # 2023-02-01 has sales but no snapshot


def target(month, category, amount):
    return {"target_month": month, "market_code": "DE", "channel_code": "HSM",
            "category_code": category, "target_net_revenue": amount, "target_quantity": "10"}


TARGETS = [
    target("2023-01", "SNK", "100.00"),
    target("2023-01", "BEV", "0.00"),           # genuine zero target
    target("2023-02", "SNK", "60.00"),          # conflicting pair: both rejected
    target("2023-02", "SNK", "65.00"),
    target("2023-02", "BEV", "50.00"),
]

MASTER_ROWS = {
    **MASTERS,
    "categories.csv": [*MASTERS["categories.csv"],
                       {"category_code": "BEV", "category_name": "Soft Drinks"}],
    "products.csv": [*MASTERS["products.csv"],
                     {**MASTERS["products.csv"][0], "sku_code": "SKU-100002",
                      "product_name": "Delta Cola 330 ml", "category_code": "BEV"}],
}


def write_extract(folder: Path, **overrides) -> Path:
    files = {**MASTER_ROWS, "sales_lines.csv": SALES, "sales_control_totals.csv": CONTROL,
             "inventory_snapshots.csv": INVENTORY, "sales_targets.csv": TARGETS, **overrides}
    folder.mkdir()
    for name, rows in files.items():
        pd.DataFrame(rows, dtype=str).to_csv(folder / name, index=False, lineterminator="\n")
    return folder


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


@pytest.fixture
def loaded(conninfo, tmp_path):
    with psycopg.connect(conninfo) as conn:
        conn.execute("TRUNCATE warehouse.load_batch CASCADE")
        load.clear_warehouse(conn.cursor())
    run(write_extract(tmp_path / "extract"), conninfo)
    return conninfo


def rows(conninfo, statement, *params) -> list[dict]:
    with psycopg.connect(conninfo, row_factory=psycopg.rows.dict_row) as conn:
        return conn.execute(statement, params).fetchall()


def buckets(conninfo):
    return {(str(r["period_month"]), r["document_type"]): r for r in rows(
        conninfo, "SELECT * FROM reporting.sales_reconciliation")}


def test_bucket_arithmetic_with_duplicates_and_rejections(loaded):
    january = buckets(loaded)[("2023-01-01", "INV")]
    expected = {
        "bucket_status": "controlled",
        "raw_line_count": 5, "raw_quantity": 72, "raw_net_amount": Decimal("114.12"),
        "duplicate_line_count": 1, "duplicate_quantity": 24, "duplicate_net_amount": Decimal("36.33"),
        "rejected_line_count": 3, "rejected_quantity": 24, "rejected_net_amount": Decimal("41.46"),
        "rejected_unparsed_lines": 1, "rejected_unparsed_quantity_lines": 1,
        "rejected_implied_net_amount": Decimal("18.76"),
        "rejected_net_arithmetic_gap": Decimal("0.06"),
        "rejected_implied_quantity": 12, "rejected_quantity_arithmetic_gap": 0,
        "accepted_line_count": 1, "accepted_quantity": 24, "accepted_net_amount": Decimal("36.33"),
        "loaded_line_count": 1, "loaded_quantity": 24, "loaded_net_amount": Decimal("36.33"),
        "load_net_difference": 0, "load_quantity_difference": 0,
        # Row 6 belongs here but its date is unreadable.
        "unexplained_line_difference": 1, "unexplained_quantity_difference": 36,
        "unexplained_net_difference": Decimal("55.15"),
    }
    assert {k: january[k] for k in expected} == expected


def test_credit_notes_reconcile_with_negative_signs(loaded):
    credit = buckets(loaded)[("2023-01-01", "CRN")]
    assert (credit["loaded_quantity"], credit["loaded_net_amount"]) == (-12, Decimal("-18.17"))
    assert (credit["unexplained_quantity_difference"], credit["unexplained_net_difference"]) == (0, 0)


def test_unallocatable_and_outside_period_lines_are_kept_apart(loaded):
    by_key = buckets(loaded)
    unreadable = by_key[("None", "INV")]
    future = by_key[("2033-02-01", "INV")]
    assert (unreadable["bucket_status"], unreadable["rejected_line_count"],
            unreadable["rejected_net_amount"], unreadable["unexplained_net_difference"]) == (
        "unallocatable", 1, Decimal("36.33"), None)
    assert (future["bucket_status"], future["rejected_net_amount"], future["control_net_amount"]) == (
        "outside_period", Decimal("20.76"), None)


def test_totals_separate_allocation_from_unexplained_amounts(loaded):
    totals = rows(loaded, "SELECT * FROM reporting.sales_reconciliation_totals "
                          "WHERE document_type = 'INV'")[0]
    assert totals["control_net_amount"] == Decimal("195.22")
    assert totals["loaded_net_amount"] == Decimal("77.85")
    assert totals["rejected_net_amount"] == Decimal("98.55")
    assert totals["unexplained_net_signed"] == Decimal("75.91")
    assert totals["unexplained_net_abs"] == Decimal("75.91")
    assert totals["overall_unexplained_net"] == Decimal("18.82")
    assert totals["allocation_effect_net"] == Decimal("57.09")
    assert totals["residual_unexplained_net"] == 0
    assert (totals["overall_unexplained_quantity"], totals["residual_unexplained_quantity"]) == (12, 0)
    assert (totals["unallocatable_lines"], totals["outside_period_lines"]) == (1, 1)
    assert totals["rejected_unparsed_lines"] == 1  # unknown amount, not zero


def test_offsetting_differences_show_in_the_absolute_sum(conninfo, tmp_path):
    with psycopg.connect(conninfo) as conn:
        conn.execute("TRUNCATE warehouse.load_batch CASCADE")
        load.clear_warehouse(conn.cursor())
    # January control 10.00 higher (unexplained 65.15), February 30.76 lower
    # (41.52 loaded against 31.52 posted: unexplained -10.00).
    shifted = [{**CONTROL[0], "net_amount": "142.94"}, CONTROL[1],
               {**CONTROL[2], "net_amount": "31.52"}]
    run(write_extract(tmp_path / "extract", **{"sales_control_totals.csv": shifted}), conninfo)
    totals = rows(conninfo, "SELECT unexplained_net_signed, unexplained_net_abs, "
                            "overall_unexplained_net FROM reporting.sales_reconciliation_totals "
                            "WHERE document_type = 'INV'")[0]
    assert totals == {"unexplained_net_signed": Decimal("55.15"),
                      "unexplained_net_abs": Decimal("75.15"),
                      "overall_unexplained_net": Decimal("-1.94")}


def test_quality_rates_count_rows_once(loaded):
    sales = rows(loaded, "SELECT * FROM reporting.data_quality_summary "
                         "WHERE source_file = 'sales_lines.csv'")[0]
    assert {k: sales[k] for k in ["rows_received", "rows_accepted", "rows_accepted_with_warnings",
                                  "rows_accepted_clean", "rows_rejected", "rows_duplicate",
                                  "rows_with_issues", "issue_count", "rows_unknown_reference"]} == {
        "rows_received": 10, "rows_accepted": 4, "rows_accepted_with_warnings": 1,
        "rows_accepted_clean": 3, "rows_rejected": 5, "rows_duplicate": 1,
        "rows_with_issues": 7, "issue_count": 9, "rows_unknown_reference": 1,
    }
    assert [sales[k] for k in ["acceptance_rate", "clean_rate", "rejection_rate", "duplicate_rate"]] == [
        Decimal("0.4"), Decimal("0.3"), Decimal("0.5"), Decimal("0.1")]


def test_row_with_two_issues_is_one_rejected_row(loaded):
    summary = {(r["rule_code"], r["column_name"]): r for r in rows(
        loaded, "SELECT * FROM reporting.validation_issue_summary "
                "WHERE source_file = 'sales_lines.csv'")}
    assert summary[("missing_value", "quantity")]["affected_rejected_rows"] == 1
    assert summary[("missing_value", "customer_code")]["affected_rejected_rows"] == 1
    assert summary[("unknown_product", "sku_code")]["severity"] == "warning"
    assert rows(loaded, "SELECT count(*) AS n FROM warehouse.load_row "
                        "WHERE source_file = 'sales_lines.csv' AND source_row_number = 10")[0]["n"] == 1


def test_inventory_and_sales_meet_at_one_grain(loaded):
    checks = rows(loaded, """
        SELECT d.full_date::text AS day, r.product_key, r.shipped_quantity, r.invoiced_quantity,
               r.shipment_difference, r.returned_quantity, r.restocked_credit_quantity,
               r.check_status
        FROM reporting.inventory_sales_reconciliation r JOIN warehouse.dim_date d USING (date_key)
        ORDER BY 1, 2""")
    assert [(c["day"], c["check_status"]) for c in checks] == [
        ("2023-01-02", "quantity_mismatch"),
        ("2023-01-03", "missing_sales"),
        ("2023-01-10", "matched"),
        ("2023-01-11", "matched"),
        ("2023-02-01", "missing_snapshot"),
        ("2023-02-02", "unresolved_key"),
        ("2023-02-02", "missing_sales"),
    ]
    first = checks[0]
    assert (first["shipped_quantity"], first["invoiced_quantity"], first["shipment_difference"]) == (30, 24, 6)
    returned = checks[2]
    assert (returned["returned_quantity"], returned["restocked_credit_quantity"]) == (12, 12)
    assert checks[4]["shipped_quantity"] is None  # no snapshot is not zero shipped


def test_missing_snapshots_are_not_zero_stock(loaded):
    coverage = {str(r["month_start_date"]): r for r in rows(
        loaded, "SELECT * FROM reporting.inventory_coverage")}
    assert (coverage["2023-01-01"]["expected_days"], coverage["2023-01-01"]["snapshot_days"],
            coverage["2023-01-01"]["missing_days"]) == (30, 4, 26)
    assert (coverage["2023-02-01"]["expected_days"], coverage["2023-02-01"]["missing_days"]) == (2, 1)
    assert sum(c["zero_stock_days"] for c in coverage.values()) == 0


def test_target_coverage_separates_missing_zero_and_incomplete(loaded):
    cells = {(str(r["month_start_date"]), r["category_code"]): r for r in rows(loaded, """
        SELECT t.*, c.category_code FROM reporting.target_coverage t
        JOIN warehouse.dim_category c USING (category_key)""")}
    expected = {
        ("2023-01-01", "SNK"): ("target_and_actuals", True, True, Decimal("18.16"), Decimal("100.00")),
        ("2023-01-01", "BEV"): ("zero_target", True, False, None, Decimal("0.00")),
        # Both February SNK rows were rejected as conflicting duplicates.
        ("2023-02-01", "SNK"): ("target_rejected", False, False, Decimal("20.76"), None),
        ("2023-02-01", "BEV"): ("target_without_actuals", False, False, None, Decimal("50.00")),
        ("2023-02-01", "(unknown)"): ("unassigned_actuals", False, False, Decimal("20.76"), None),
    }
    assert {k: (c["coverage_status"], c["is_complete_month"], c["is_comparable"],
                c["actual_net_amount"], c["target_net_amount"]) for k, c in cells.items()} == expected


def test_reports_show_only_the_current_batch(loaded, tmp_path):
    changed = [*CONTROL[:2], {**CONTROL[2], "net_amount": "62.29"}]
    second = run(write_extract(tmp_path / "second", **{"sales_control_totals.csv": changed}),
                 loaded, replace=True)
    assert rows(loaded, "SELECT batch_id FROM reporting.current_batch") == [{"batch_id": second.batch_id}]
    assert {r["batch_id"] for r in rows(loaded, "SELECT batch_id FROM reporting.sales_reconciliation")} == {
        second.batch_id}
    assert rows(loaded, "SELECT count(DISTINCT batch_id) AS n FROM warehouse.sales_reconciliation") == [{"n": 2}]
    assert rows(loaded, "SELECT sum(rows_received) AS n FROM reporting.data_quality_summary "
                        "WHERE source_file = 'sales_lines.csv'") == [{"n": 10}]
    assert rows(loaded, "SELECT count(*) AS n FROM reporting.load_file_status "
                        "WHERE source_file = 'sales_lines.csv'") == [{"n": 2}]
    february = buckets(loaded)[("2023-02-01", "INV")]
    assert february["unexplained_net_difference"] == Decimal("20.77")
