"""SQL analysis queries on a small hand-built warehouse with known results.

Rows are inserted directly into the warehouse (as a successful batch) so
every figure below can be worked out from FIXTURE. Skipped unless
FMCG_TEST_PG names a test server; the database fmcg_analysis_test is dropped
and recreated.
"""

import os
import subprocess
from decimal import Decimal
from pathlib import Path

import pytest

psycopg = pytest.importorskip("psycopg")

SERVER = os.environ.get("FMCG_TEST_PG")
PSQL = os.environ.get("FMCG_PSQL", "psql")
TEST_DB = "fmcg_analysis_test"  # the only database these tests drop
SQL = Path(__file__).resolve().parents[1] / "sql"

pytestmark = pytest.mark.skipif(not SERVER, reason="FMCG_TEST_PG is not set")

# Price 2.00 and standard cost 1.00 per unit throughout.
# Sales: 2024-01 and 2024-03 only (no February); 2025 January to 5 March, so
# March 2025 is incomplete and 2025 is not a complete year.
FIXTURE = """
INSERT INTO warehouse.load_batch (input_sha256, status, finished_at)
VALUES (repeat('f', 64), 'succeeded', now());

INSERT INTO warehouse.dim_market VALUES (1, 'DE', 'Germany', 'Central', 'EUR'),
                                        (2, 'FR', 'France', 'Western', 'EUR');
INSERT INTO warehouse.dim_channel VALUES (1, 'HSM', 'Supermarkets'), (2, 'DISC', 'Discounters');
INSERT INTO warehouse.dim_category VALUES (1, 'SNK', 'Salty Snacks'), (2, 'BEV', 'Soft Drinks');
INSERT INTO warehouse.dim_product VALUES
    (1, 'SKU-100001', 'Alpha Crisps', 'Alpha', 1, '75 g', 12, '2020-01-01'),
    (2, 'SKU-100002', 'Delta Cola', 'Delta', 2, '330 ml', 24, '2020-01-01');
INSERT INTO warehouse.dim_warehouse VALUES (1, 'WH-DE01', 'Hamburg DC', 'Hamburg', 1);
INSERT INTO warehouse.dim_customer VALUES (1, 'C10001', 'Retailer DE', 'A', 1, 1, 1),
                                          (2, 'C10002', 'Retailer FR', 'B', 2, 2, 1);

INSERT INTO warehouse.fact_sales (document_number, line_number, document_type, date_key,
    customer_key, product_key, warehouse_key, market_key, channel_key, quantity,
    unit_list_price, gross_amount, discount_amount, net_amount, unit_standard_cost,
    cogs_amount, return_reason, original_document_number, original_line_number, batch_id)
SELECT v.*, 1 FROM (VALUES
    -- L1 DE HSM SNK: net 180, GP 80
    ('INV-2024-000001', 1, 'INV', 20240110, 1, 1, 1, 1, 1, 100, 2.00, 200.00, 20.00, 180.00, 1.00, 100.00, NULL, NULL, NULL::integer),
    -- L2 FR DISC BEV: net 80, GP 30
    ('INV-2024-000002', 1, 'INV', 20240305, 2, 2, 1, 2, 2, 50, 2.00, 100.00, 20.00, 80.00, 1.00, 50.00, NULL, NULL, NULL),
    -- L3 DE HSM SNK: net 270, GP 120
    ('INV-2025-000001', 1, 'INV', 20250110, 1, 1, 1, 1, 1, 150, 2.00, 300.00, 30.00, 270.00, 1.00, 150.00, NULL, NULL, NULL),
    -- L4 returns 10 of L3: net -18, GP -8
    ('CRN-2025-000001', 1, 'CRN', 20250120, 1, 1, 1, 1, 1, -10, 2.00, -20.00, -2.00, -18.00, 1.00, -10.00, 'OVERSTOCK', 'INV-2025-000001', 1),
    -- L5 FR DISC BEV at 50% discount: net 10, GP 0
    ('INV-2025-000002', 1, 'INV', 20250125, 2, 2, 1, 2, 2, 10, 2.00, 20.00, 10.00, 10.00, 1.00, 10.00, NULL, NULL, NULL),
    -- L6 DE HSM, unknown product: net 20, GP 10
    ('INV-2025-000003', 1, 'INV', 20250115, 1, -1, 1, 1, 1, 10, 2.00, 20.00, 0.00, 20.00, 1.00, 10.00, NULL, NULL, NULL),
    -- L7 FR DISC SNK: net 10, GP 5
    ('INV-2025-000004', 1, 'INV', 20250210, 2, 1, 1, 2, 2, 5, 2.00, 10.00, 0.00, 10.00, 1.00, 5.00, NULL, NULL, NULL),
    -- L8 FR DISC BEV: net 96, GP 36
    ('INV-2025-000005', 1, 'INV', 20250305, 2, 2, 1, 2, 2, 60, 2.00, 120.00, 24.00, 96.00, 1.00, 60.00, NULL, NULL, NULL)
) AS v;

INSERT INTO warehouse.fact_sales_target VALUES
    (20250101, 1, 1, 1, 200.00, 100, 1),  -- DE HSM SNK, actual 252
    (20250101, 2, 2, 2, 0.00, 0, 1),      -- FR DISC BEV, genuine zero target
    (20250201, 1, 1, 1, 100.00, 50, 1),   -- DE HSM SNK, no February sales
    (20250301, 2, 2, 2, 90.00, 45, 1);    -- FR DISC BEV, incomplete month

-- Target rows the load rejected: a 2024 month with no accepted target, and
-- a February 2025 cell.
INSERT INTO warehouse.load_file (batch_id, source_file, file_sha256, rows_received, rows_rejected)
VALUES (1, 'sales_targets.csv', repeat('0', 64), 2, 2);
INSERT INTO staging.sales_targets (batch_id, source_file, source_row_number, target_month,
    market_code, channel_code, category_code, target_net_revenue, target_quantity)
VALUES (1, 'sales_targets.csv', 1, '2024-06', 'DE', 'HSM', 'SNK', '50.00', '5'),
       (1, 'sales_targets.csv', 2, '2025-02', 'DE', 'DISC', 'SNK', '50.00', '5');
INSERT INTO warehouse.load_row VALUES (1, 'sales_targets.csv', 1, 'rejected'),
                                      (1, 'sales_targets.csv', 2, 'rejected');

-- Stock: SKU-100001 on 1, 2, 4 and 31 January (2 January is a real zero,
-- 3 and 5-30 January are missing); SKU-100002 on 1 January only.
INSERT INTO warehouse.fact_inventory_snapshot (date_key, warehouse_key, product_key, market_key,
    opening_quantity, received_quantity, returned_quantity, shipped_quantity, closing_quantity,
    unit_standard_cost, batch_id) VALUES
    (20250101, 1, 1, 1, 10, 0, 0, 0, 10, 1.00, 1),
    (20250102, 1, 1, 1, 10, 0, 0, 10, 0, 1.00, 1),
    (20250104, 1, 1, 1, 0, 20, 0, 0, 20, 1.00, 1),
    (20250131, 1, 1, 1, 20, 0, 0, 0, 20, 1.00, 1),
    (20250101, 1, 2, 1, 5, 0, 0, 0, 5, 1.00, 1);
"""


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
    psql(TEST_DB, "--single-transaction", "-c", FIXTURE)
    return f"{SERVER} dbname={TEST_DB}"


def run_query(conninfo, name) -> list[dict]:
    text = (SQL / "analysis" / f"{name}.sql").read_text(encoding="utf-8")
    with psycopg.connect(conninfo, row_factory=psycopg.rows.dict_row) as conn:
        return conn.execute(text).fetchall()


def by_month(conninfo):
    return {str(r["month_start_date"]): r for r in run_query(conninfo, "commercial_monthly")}


def test_monthly_calendar_includes_months_without_sales(conninfo):
    months = by_month(conninfo)
    assert len(months) == 15  # 2024-01 .. 2025-03
    february = months["2024-02-01"]
    assert (february["net_revenue"], february["gross_margin"], february["discount_rate"],
            february["return_rate"]) == (0, None, None, None)


def test_growth_compares_with_the_calendar_month_before(conninfo):
    months = by_month(conninfo)
    assert months["2024-02-01"]["growth_vs_previous_month"] == Decimal("-1.000000")
    # March 2024 follows a month with no revenue: no growth, not a comparison with January.
    assert months["2024-03-01"]["growth_vs_previous_month"] is None
    assert months["2025-02-01"]["growth_vs_previous_month"] == Decimal("-0.964539")  # 10 vs 282


def test_year_over_year_and_incomplete_months(conninfo):
    months = by_month(conninfo)
    january = months["2025-01-01"]
    assert january["net_revenue_prior_year"] == Decimal("180.00")
    assert january["growth_vs_prior_year"] == Decimal("0.566667")  # 282 vs 180
    assert months["2025-02-01"]["growth_vs_prior_year"] is None    # February 2024 had no revenue
    march = months["2025-03-01"]
    assert (march["is_complete"], march["net_revenue"]) == (False, Decimal("96.00"))
    assert march["growth_vs_previous_month"] is None and march["growth_vs_prior_year"] is None


def test_credit_notes_and_weighted_ratios(conninfo):
    january = by_month(conninfo)["2025-01-01"]
    # Net 270 - 18 + 10 + 20; GP 120 - 8 + 0 + 10.
    assert (january["net_revenue"], january["gross_profit"]) == (Decimal("282.00"), Decimal("122.00"))
    # 122 / 282, not the average of the line margins (0.346).
    assert january["gross_margin"] == Decimal("0.432624")
    # (30 - 2 + 10 + 0) / (300 - 20 + 20 + 20)
    assert january["discount_rate"] == Decimal("0.118750")
    assert (january["invoiced_units"], january["returned_units"], january["net_units"]) == (170, 10, 160)
    assert january["return_rate"] == Decimal("0.058824")


def test_dimension_view_uses_complete_years_only(conninfo):
    rows = run_query(conninfo, "commercial_by_dimension")
    assert {r["year"] for r in rows} == {2024}
    categories = {r["member"]: r for r in rows if r["dimension"] == "category"}
    assert categories["SNK"]["gross_margin"] == Decimal("0.444444")   # 80 / 180
    assert categories["BEV"]["gross_margin"] == Decimal("0.375000")   # 30 / 80
    assert categories["BEV"]["share_of_year"] == Decimal("0.307692")  # 80 / 260


def test_target_performance_handles_missing_zero_rejected_and_incomplete(conninfo):
    cells = {(str(r["month_start_date"]), r["market_code"], r["channel_code"], r["category_code"]): r
             for r in run_query(conninfo, "target_performance")}
    expected = {
        ("2024-01-01", "DE", "HSM", "SNK"): ("no_budget_for_month", None, Decimal("180.00")),
        ("2024-03-01", "FR", "DISC", "BEV"): ("no_budget_for_month", None, Decimal("80.00")),
        ("2024-06-01", "DE", "HSM", "SNK"): ("target_rejected", None, None),
        ("2025-01-01", "DE", "HSM", "SNK"): ("target_and_actuals", Decimal("1.260000"), None),
        ("2025-01-01", "FR", "DISC", "BEV"): ("zero_target", None, Decimal("10.00")),
        ("2025-01-01", "DE", "HSM", "(unknown)"): ("unassigned_actuals", None, Decimal("20.00")),
        ("2025-02-01", "DE", "HSM", "SNK"): ("target_without_actuals", Decimal("0.000000"), None),
        ("2025-02-01", "FR", "DISC", "SNK"): ("missing_target", None, Decimal("10.00")),
        ("2025-02-01", "DE", "DISC", "SNK"): ("target_rejected", None, None),
        ("2025-03-01", "FR", "DISC", "BEV"): ("target_and_actuals", None, Decimal("96.00")),
    }
    assert {k: (c["coverage_status"], c["achievement"], c["excluded_actual"])
            for k, c in cells.items()} == expected
    assert cells[("2025-01-01", "DE", "HSM", "SNK")]["revenue_variance"] == Decimal("52.00")
    assert cells[("2025-02-01", "DE", "HSM", "SNK")]["comparable_actual"] == 0
    assert cells[("2025-01-01", "FR", "DISC", "BEV")]["target_net_amount"] == Decimal("0.00")


def test_inventory_month_end_and_missing_days(conninfo):
    (january,) = run_query(conninfo, "inventory_monthly")
    assert str(january["closing_date"]) == "2025-01-31"
    # Only SKU-100001 has a 31 January snapshot; SKU-100002's balance is not carried forward.
    assert (january["closing_units"], january["closing_value"]) == (20, Decimal("20.00"))
    assert (january["series_present"], january["series_expected"], january["closing_coverage"]) == (
        1, 2, Decimal("0.500000"))
    assert (january["snapshot_days"], january["zero_stock_days"], january["missing_days"]) == (5, 1, 57)
    assert january["out_of_stock_rate"] == Decimal("0.200000")
    # 160 invoiced units of known products from 4 to 31 January (the unknown SKU is excluded).
    assert (january["invoiced_units_28d"], january["days_of_cover"]) == (160, Decimal("3.50"))


def reference(conninfo):
    rows = run_query(conninfo, "reference_values")
    return {(r["context_id"], r["measure"]): r["value"] for r in rows}


def test_reference_values_for_a_year_with_an_incomplete_month(conninfo):
    ref = reference(conninfo)
    assert ref[(3, "net_revenue")] == Decimal("388.000000")
    assert ref[(3, "gross_margin")] == Decimal("0.420103")            # 163 / 388
    assert ref[(3, "on_invoice_discount_rate")] == Decimal("0.137778")  # 62 / 450
    assert ref[(3, "return_rate")] == Decimal("0.042553")             # 10 / 235
    assert ref[(3, "net_revenue_prior_year")] == Decimal("260.000000")
    # March is incomplete, so growth and achievement are blank; coverage is still shown.
    assert ref[(3, "growth_vs_prior_year")] is None
    assert ref[(3, "target_achievement")] is None
    assert ref[(3, "comparable_actual")] == Decimal("252.000000")
    assert ref[(3, "target_coverage_share")] == Decimal("0.649485")   # 252 / 388


def test_reference_values_edge_cases(conninfo):
    ref = reference(conninfo)
    # 2024: the prior year is not loaded; no comparable target cells.
    assert ref[(2, "net_revenue_prior_year")] is None and ref[(2, "growth_vs_prior_year")] is None
    assert ref[(2, "target_achievement")] is None and ref[(2, "target_coverage_share")] == 0
    # A channel filter blanks the stock measures.
    assert ref[(7, "closing_stock_units")] is None and ref[(7, "out_of_stock_rate")] is None
    # No data at all: blank, not zero.
    assert ref[(11, "net_revenue")] is None and ref[(11, "return_rate")] is None
    # Market filter reaches sales and stock through the fact's own market.
    assert ref[(5, "net_revenue")] == Decimal("452.000000")           # 180 + 270 - 18 + 20
    assert ref[(5, "closing_stock_units")] == Decimal("20.000000")
    assert ref[(5, "closing_coverage")] == Decimal("0.500000")
