from dataclasses import replace
from datetime import date

import pandas as pd
import pytest

from fmcg_analytics.datagen.checks import validate_clean
from fmcg_analytics.datagen.config import Config
from fmcg_analytics.datagen.generate import build_clean_tables
from fmcg_analytics.datagen.targets import build_targets

TINY = Config(seed=3, start=date(2023, 1, 1), end=date(2023, 4, 30),
              n_skus=8, n_customers=6, invoice_lines=600)


def test_same_seed_gives_identical_tables():
    first, second = build_clean_tables(TINY), build_clean_tables(TINY)
    assert first.keys() == second.keys()
    for name in first:
        pd.testing.assert_frame_equal(first[name], second[name])


def test_different_seed_changes_sales():
    first = build_clean_tables(TINY)["sales_lines.csv"]
    other = build_clean_tables(replace(TINY, seed=4))["sales_lines.csv"]
    assert not first.equals(other)


def test_clean_baseline_passes_all_checks(small_run):
    violations = validate_clean(small_run["clean"], small_run["cfg"].start, small_run["cfg"].end)
    assert {k: n for k, n in violations.items() if n} == {}


def test_checks_detect_broken_stock_balance(small_run):
    tables = dict(small_run["clean"])
    snap = tables["inventory_snapshots.csv"].copy()
    snap.loc[100, "closing_qty"] += 1
    tables["inventory_snapshots.csv"] = snap
    violations = validate_clean(tables, small_run["cfg"].start, small_run["cfg"].end)
    assert violations["inventory_snapshots.csv: opening + received + returned - shipped != closing"] == 1


def test_checks_detect_over_return(small_run):
    tables = dict(small_run["clean"])
    sales = tables["sales_lines.csv"].copy()
    crn = sales.index[sales["document_type"] == "CRN"][0]
    original = sales[(sales["document_number"] == sales.at[crn, "original_document_number"])
                     & (sales["line_number"] == int(sales.at[crn, "original_line_number"]))]
    sales.at[crn, "quantity"] = -(original["quantity"].iloc[0] + 1)
    tables["sales_lines.csv"] = sales
    violations = validate_clean(tables, small_run["cfg"].start, small_run["cfg"].end)
    assert violations["sales_lines.csv: returned quantity > invoiced"] == 1


def test_credit_notes_exist_and_never_exceed_original(small_run):
    sales = small_run["clean"]["sales_lines.csv"]
    crn = sales[sales["document_type"] == "CRN"]
    assert len(crn) > 0
    returned = crn.groupby(["original_document_number", "original_line_number"])["quantity"].sum()
    inv = sales[sales["document_type"] == "INV"]
    invoiced = inv.set_index(["document_number", inv["line_number"].astype(str)])["quantity"]
    assert (-returned <= invoiced.reindex(returned.index)).all()


def test_restocked_returns_are_whole_cases(small_run):
    # Loose units back in stock could never ship and would hide stockouts.
    clean = small_run["clean"]
    sales = clean["sales_lines.csv"].merge(clean["products.csv"][["sku_code", "units_per_case"]], on="sku_code")
    restocked = sales[sales["return_reason"].isin(["OVERSTOCK", "WRONG_DELIVERY"])]
    assert len(restocked) > 0
    assert (restocked["quantity"] % restocked["units_per_case"] == 0).all()


def test_inventory_grain_is_one_row_per_day_warehouse_sku(small_run):
    snap = small_run["clean"]["inventory_snapshots.csv"]
    assert not snap.duplicated(["snapshot_date", "warehouse_code", "sku_code"]).any()
    days = snap.groupby(["warehouse_code", "sku_code"])["snapshot_date"].agg(["min", "max", "count"])
    assert ((days["max"] - days["min"]).dt.days + 1 == days["count"]).all()
    assert (days["max"] == pd.Timestamp(small_run["cfg"].end)).all()


def test_stockouts_occur_but_are_not_the_norm(small_run):
    snap = small_run["clean"]["inventory_snapshots.csv"]
    zero_share = (snap["closing_qty"] == 0).mean()
    assert 0 < zero_share < 0.2


def test_target_grain_is_one_row_per_month_market_channel_category(small_run):
    targets = small_run["clean"]["sales_targets.csv"]
    assert not targets.duplicated(["target_month", "market_code", "channel_code", "category_code"]).any()
    assert set(targets["target_month"].str[:4]) == {"2024"}


def _actuals():
    return pd.DataFrame({
        "document_date": pd.to_datetime(["2023-01-10", "2023-02-10", "2024-01-10", "2024-02-10"]),
        "market_code": "DE", "channel_code": "HSM", "category_code": "SNK",
        "net_cents": [100_000, 120_000, 150_000, 90_000],
        "quantity": [500, 600, 700, 400],
    })


def test_targets_do_not_use_same_period_actuals():
    actuals = _actuals()
    base = build_targets(actuals, date(2023, 1, 1), date(2024, 12, 31), seed=1)
    changed = actuals.copy()
    changed.loc[changed["document_date"].dt.year == 2024, "net_cents"] *= 3
    pd.testing.assert_frame_equal(base, build_targets(changed, date(2023, 1, 1), date(2024, 12, 31), seed=1))


def test_targets_follow_prior_year_with_planned_growth():
    targets = build_targets(_actuals(), date(2023, 1, 1), date(2024, 12, 31), seed=1)
    jan = targets[targets["target_month"] == "2024-01-01"].iloc[0]
    # Prior January was 1,000.00 EUR; plan is roughly +3% volume and +3% price.
    assert 950_00 < jan["target_net_cents"] < 1_200_00
    assert jan["target_net_cents"] % 100 == 0
    assert len(targets) == 2  # only months with prior-year actuals


def test_discounts_differ_by_channel_and_rise_on_promotion(small_run):
    clean = small_run["clean"]
    sales = clean["sales_lines.csv"]
    inv = sales[sales["document_type"] == "INV"].merge(
        clean["customers.csv"][["customer_code", "channel_code"]], on="customer_code"
    )
    totals = inv.groupby(["channel_code", inv["promotion_code"] != ""])[
        ["discount_amount", "gross_amount"]].sum()
    rate = totals["discount_amount"] / totals["gross_amount"]
    regular = rate.xs(False, level=1)
    # The small fixture has supermarkets and discounters only.
    assert regular["DISC"] > regular["HSM"]
    assert (rate.xs(True, level=1) > regular + 0.05).all()


@pytest.mark.parametrize("category, peak, low", [("BEV", 7, 1), ("HOT", 12, 7)])
def test_category_seasonality(small_run, category, peak, low):
    clean = small_run["clean"]
    sales = clean["sales_lines.csv"].merge(clean["products.csv"][["sku_code", "category_code"]], on="sku_code")
    sales = sales[(sales["category_code"] == category) & (sales["document_date"].dt.year == 2023)]
    units = sales.groupby(sales["document_date"].dt.month)["quantity"].sum()
    assert units[peak] > units[low]
