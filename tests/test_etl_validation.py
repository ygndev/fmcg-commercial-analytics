"""Validation rules on small hand-built rows; no database needed."""

import numpy as np
import pandas as pd
import pytest

from fmcg_analytics.etl.parsing import parse_cents, parse_date
from fmcg_analytics.etl.pipeline import read_source
from fmcg_analytics.etl.validation import (
    validate_inventory, validate_masters, validate_sales, validate_targets,
)

PERIOD = (np.datetime64("2023-01-01"), np.datetime64("2023-12-31"))
CALENDAR = (np.datetime64("2020-01-01"), np.datetime64("2030-12-31"))

MASTERS = {
    "categories.csv": [{"category_code": "SNK", "category_name": "Salty Snacks"}],
    "channels.csv": [{"channel_code": "HSM", "channel_name": "Supermarkets"}],
    "markets.csv": [{"market_code": "DE", "market_name": "Germany", "region": "Central",
                     "currency_code": "EUR"}],
    "warehouses.csv": [{"warehouse_code": "WH-DE01", "warehouse_name": "Hamburg DC",
                        "city": "Hamburg", "market_code": "DE"}],
    "products.csv": [{"sku_code": "SKU-100001", "product_name": "Alpha Crisps 75 g",
                      "brand_name": "Alpha", "category_code": "SNK", "pack_size": "75 g",
                      "units_per_case": "12", "launch_date": "2020-01-01"}],
    "customers.csv": [{"customer_code": "C10001", "customer_name": "Retailer DE-01",
                       "market_code": "DE", "channel_code": "HSM", "customer_tier": "A",
                       "warehouse_code": "WH-DE01"}],
    "standard_costs.csv": [
        {"sku_code": "SKU-100001", "valid_from": "2023-01-01", "valid_to": "2023-06-30",
         "standard_unit_cost": "0.92"},
        {"sku_code": "SKU-100001", "valid_from": "2023-07-01", "valid_to": "9999-12-31",
         "standard_unit_cost": "0.95"},
    ],
}

# 24 x 1.73 = 41.52; 41.52 - 5.19 = 36.33; 24 x 0.92 = 22.08
INVOICE = {
    "document_type": "INV", "document_number": "INV-2023-000001", "line_number": "1",
    "document_date": "2023-01-02", "customer_code": "C10001", "sku_code": "SKU-100001",
    "warehouse_code": "WH-DE01", "quantity": "24", "unit_list_price": "1.73",
    "gross_amount": "41.52", "discount_amount": "5.19", "net_amount": "36.33",
    "unit_standard_cost": "0.92", "cost_amount": "22.08", "currency_code": "EUR",
    "promotion_code": "", "original_document_number": "", "original_line_number": "",
    "return_reason": "",
}
# Returns half of the invoice line: -12 x 1.73 = -20.76; half the discount, rounded down.
CREDIT = {
    **INVOICE, "document_type": "CRN", "document_number": "CRN-2023-000001",
    "document_date": "2023-01-10", "quantity": "-12", "gross_amount": "-20.76",
    "discount_amount": "-2.59", "net_amount": "-18.17", "cost_amount": "-11.04",
    "original_document_number": "INV-2023-000001", "original_line_number": "1",
    "return_reason": "OVERSTOCK",
}
SNAPSHOT = {
    "snapshot_date": "2023-01-02", "warehouse_code": "WH-DE01", "sku_code": "SKU-100001",
    "opening_qty": "10", "received_qty": "0", "returned_qty": "0", "shipped_qty": "4",
    "closing_qty": "6",
}
TARGET = {
    "target_month": "2023-01", "market_code": "DE", "channel_code": "HSM",
    "category_code": "SNK", "target_net_revenue": "1451.00", "target_quantity": "874",
}


def frame(rows) -> pd.DataFrame:
    df = pd.DataFrame(rows, dtype=str)
    df.insert(0, "source_row_number", np.arange(1, len(df) + 1))
    return df


def lookups(**changes):
    frames = {name: frame(changes.get(name, rows)) for name, rows in MASTERS.items()}
    return validate_masters(frames)


def outcome(checked, issues):
    found = {(int(r), rule) for r, rule in zip(issues["source_row_number"], issues["rule_code"])}
    return checked["disposition"].tolist(), found


def sales(*rows):
    return outcome(*validate_sales(frame(list(rows)), lookups()[1], PERIOD))


def snapshots(*rows):
    return outcome(*validate_inventory(frame(list(rows)), lookups()[1], PERIOD))


def targets(*rows):
    return outcome(*validate_targets(frame(list(rows)), lookups()[1], CALENDAR))


def test_amounts_parse_exactly_or_not_at_all():
    cents, ok = parse_cents(pd.Series(["0.10", "-20.76", "1234567.89", "1.2", "1,20", "", "abc"]))
    assert cents[:3].tolist() == [10, -2076, 123456789]
    assert ok.tolist() == [True, True, True, False, False, False, False]


def test_dates_parse_strictly():
    parsed = parse_date(pd.Series(["2024-02-29", "2023-02-29", "2024-02-30", "20240101", "",
                                   "9999-12-31"]))
    assert np.isnat(parsed).tolist() == [False, True, True, True, True, False]
    assert parsed[-1] == np.datetime64("9999-12-31")


def test_valid_invoice_and_credit_note_are_accepted_without_issues():
    assert sales(INVOICE, CREDIT) == (["accepted", "accepted"], set())


def test_exact_duplicate_keeps_the_first_row():
    assert sales(INVOICE, INVOICE) == (["accepted", "duplicate"], {(2, "duplicate_row")})


def test_conflicting_duplicates_are_all_rejected():
    changed = {**INVOICE, "promotion_code": "PR-00001"}
    assert sales(INVOICE, changed) == (
        ["rejected", "rejected"],
        {(1, "conflicting_duplicate_key"), (2, "conflicting_duplicate_key")},
    )


@pytest.mark.parametrize("value, rule", [("2023-02-30", "invalid_date"),
                                         ("02.01.2023", "invalid_date"),
                                         ("2033-01-02", "date_outside_period")])
def test_invalid_transaction_dates_are_rejected(value, rule):
    assert sales({**INVOICE, "document_date": value}) == (["rejected"], {(1, rule)})


def test_amount_arithmetic_is_checked_exactly():
    assert sales({**INVOICE, "net_amount": "36.34"}) == (["rejected"], {(1, "net_mismatch")})
    assert sales({**INVOICE, "gross_amount": "41.53", "net_amount": "36.34"}) == (
        ["rejected"], {(1, "gross_mismatch")})
    # An unreadable amount is reported once, not again as a mismatch.
    assert sales({**INVOICE, "net_amount": "36,33"}) == (["rejected"], {(1, "invalid_amount")})


def test_invoice_cost_must_be_the_standard_cost_on_its_date():
    july = {**INVOICE, "document_date": "2023-07-03"}  # standard cost is 0.95 from July
    assert sales(july) == (["rejected"], {(1, "standard_cost_mismatch")})


def test_unknown_codes_are_accepted_with_warnings():
    row = {**INVOICE, "customer_code": "C99999", "sku_code": "SKU-999999"}
    assert sales(row) == (["accepted"], {(1, "unknown_customer"), (1, "unknown_product"),
                                         (1, "standard_cost_unchecked")})


def test_malformed_and_missing_codes_are_rejected_not_unknown():
    assert sales({**INVOICE, "sku_code": "100001"}) == (["rejected"], {(1, "malformed_code")})
    assert sales({**INVOICE, "customer_code": ""}) == (["rejected"], {(1, "missing_value")})


def test_quantity_sign_follows_document_type():
    row = {**INVOICE, "quantity": "-24", "gross_amount": "-41.52", "discount_amount": "-5.19",
           "net_amount": "-36.33", "cost_amount": "-22.08"}
    disposition, found = sales(row)
    assert disposition == ["rejected"]
    assert (1, "invalid_quantity_sign") in found


def test_orphan_credit_note_is_rejected():
    assert sales(CREDIT) == (["rejected"], {(1, "orphan_credit_note")})


def test_credit_note_of_a_rejected_invoice_is_rejected():
    broken = {**INVOICE, "net_amount": "36.34"}
    assert sales(broken, CREDIT) == (
        ["rejected", "rejected"], {(1, "net_mismatch"), (2, "original_line_rejected")})


def test_credit_note_must_use_the_original_cost():
    row = {**CREDIT, "unit_standard_cost": "0.95", "cost_amount": "-11.40"}
    assert sales(INVOICE, row) == (["accepted", "rejected"], {(2, "credit_note_mismatch")})


def test_returns_cannot_exceed_the_invoiced_quantity():
    second = {**CREDIT, "document_number": "CRN-2023-000002", "document_date": "2023-01-11",
              "discount_amount": "-2.60", "net_amount": "-18.16"}
    third = {**CREDIT, "document_number": "CRN-2023-000003", "document_date": "2023-01-12",
             "quantity": "-1", "gross_amount": "-1.73", "discount_amount": "0.00",
             "net_amount": "-1.73", "cost_amount": "-0.92"}
    assert sales(INVOICE, CREDIT, second, third) == (
        ["accepted", "accepted", "accepted", "rejected"], {(4, "return_exceeds_invoice")})


def test_full_return_must_reverse_the_whole_discount():
    second = {**CREDIT, "document_number": "CRN-2023-000002", "document_date": "2023-01-11",
              "discount_amount": "-2.50", "net_amount": "-18.26"}
    assert sales(INVOICE, CREDIT, second) == (
        ["accepted", "accepted", "rejected"], {(3, "discount_reversal_mismatch")})


def test_overlapping_cost_periods_are_rejected():
    overlapping = [*MASTERS["standard_costs.csv"],
                   {"sku_code": "SKU-100001", "valid_from": "2023-06-01",
                    "valid_to": "2023-06-15", "standard_unit_cost": "0.93"}]
    results, found = lookups(**{"standard_costs.csv": overlapping})
    disposition, issues = outcome(*results["standard_costs.csv"])
    assert disposition == ["rejected", "accepted", "rejected"]
    assert issues == {(1, "overlapping_cost_period"), (3, "overlapping_cost_period")}


def test_product_with_unknown_category_is_rejected():
    product = {**MASTERS["products.csv"][0], "category_code": "XXX"}
    results, found = lookups(**{"products.csv": [product]})
    assert outcome(*results["products.csv"]) == (["rejected"], {(1, "unknown_category")})
    assert len(found["products"]) == 0


def test_negative_stock_is_rejected_not_clipped():
    row = {**SNAPSHOT, "shipped_qty": "12", "closing_qty": "-2"}
    assert snapshots(row) == (["rejected"], {(1, "negative_quantity")})


def test_broken_stock_balance_is_rejected_and_zero_stock_kept():
    zero = {**SNAPSHOT, "snapshot_date": "2023-01-03", "opening_qty": "6", "shipped_qty": "6",
            "closing_qty": "0"}
    broken = {**SNAPSHOT, "snapshot_date": "2023-01-04", "opening_qty": "0", "closing_qty": "5"}
    disposition, found = snapshots(SNAPSHOT, zero, broken)
    assert disposition == ["accepted", "accepted", "rejected"]
    assert found == {(3, "stock_balance_mismatch")}


def test_duplicate_snapshot_keys():
    changed = {**SNAPSHOT, "shipped_qty": "5", "closing_qty": "5"}
    assert snapshots(SNAPSHOT, SNAPSHOT) == (["accepted", "duplicate"], {(2, "duplicate_row")})
    assert snapshots(SNAPSHOT, changed) == (
        ["rejected", "rejected"],
        {(1, "conflicting_duplicate_key"), (2, "conflicting_duplicate_key")},
    )


def test_stock_continuity_problems_are_warnings():
    gap = {**SNAPSHOT, "snapshot_date": "2023-01-04", "opening_qty": "6", "closing_qty": "2"}
    jump = {**SNAPSHOT, "snapshot_date": "2023-01-05", "opening_qty": "9", "closing_qty": "5"}
    assert snapshots(SNAPSHOT, gap, jump) == (
        ["accepted", "accepted", "accepted"],
        {(2, "snapshot_gap"), (3, "opening_not_previous_closing")},
    )


def test_unknown_product_in_snapshot_is_rejected():
    assert snapshots({**SNAPSHOT, "sku_code": "SKU-999999"}) == (
        ["rejected"], {(1, "unknown_product")})


def test_duplicate_target_keys():
    revised = {**TARGET, "target_net_revenue": "1523.00"}
    assert targets(TARGET, TARGET) == (["accepted", "duplicate"], {(2, "duplicate_row")})
    assert targets(TARGET, revised) == (
        ["rejected", "rejected"],
        {(1, "conflicting_duplicate_key"), (2, "conflicting_duplicate_key")},
    )
    assert targets({**TARGET, "target_month": "2023-13"}) == (["rejected"], {(1, "invalid_month")})


def test_read_source_checks_files_and_headers(tmp_path):
    expected = {"channels.csv": ["channel_code", "channel_name"]}
    with pytest.raises(FileNotFoundError, match="channels.csv"):
        read_source(tmp_path, expected)
    (tmp_path / "channels.csv").write_text("channel_code,name\nHSM,Supermarkets\n", encoding="utf-8")
    with pytest.raises(ValueError, match="does not match"):
        read_source(tmp_path, expected)
    (tmp_path / "channels.csv").write_text("channel_code,channel_name\nHSM\n", encoding="utf-8")
    with pytest.raises(ValueError, match="row 1 has 1 fields"):
        read_source(tmp_path, expected)
    (tmp_path / "channels.csv").write_text("channel_code,channel_name\nHSM,\n", encoding="utf-8")
    frames = read_source(tmp_path, expected)
    assert frames["channels.csv"].loc[0, "channel_name"] == ""
