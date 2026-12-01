import numpy as np
import pandas as pd
import pytest

from fmcg_analytics.datagen.corruption import (
    DEFAULT_RATES, INVENTORY_ID, SALES_ID, TARGET_ID, corrupt,
)

ID_COLUMNS = {
    "sales_lines.csv": SALES_ID,
    "inventory_snapshots.csv": INVENTORY_ID,
    "sales_targets.csv": TARGET_ID,
}
DUPLICATES = {"duplicate_invoice_line", "duplicate_inventory_key", "duplicate_target_key"}


def _read_text(folder):
    return {p.name: pd.read_csv(p, dtype=str, keep_default_na=False) for p in sorted(folder.glob("*.csv"))}


@pytest.fixture(scope="module")
def files(small_run):
    out = small_run["out"]
    manifest = pd.read_csv(out / "evaluation" / "corruption_manifest.csv", dtype=str,
                           keep_default_na=False)
    return _read_text(out / "evaluation" / "clean"), _read_text(out / "source"), manifest


def _with_id(df, name):
    return df.assign(record_id=df[ID_COLUMNS[name]].agg("|".join, axis=1))


def test_every_scenario_is_injected(files):
    _, _, manifest = files
    assert set(manifest["scenario"]) == set(DEFAULT_RATES)


def test_manifest_matches_changed_values(files):
    clean, dirty, manifest = files
    for name, rows in manifest[~manifest["scenario"].isin(DUPLICATES)].groupby("source_file"):
        before = _with_id(clean[name], name).set_index("record_id")
        after = _with_id(dirty[name], name).set_index("record_id")
        for row in rows.itertuples():
            assert before.at[row.record_id, row.column] == row.original_value
            assert after.at[row.record_id, row.column] == row.modified_value


def test_manifest_matches_inserted_duplicates(files):
    clean, dirty, manifest = files
    for name, rows in manifest[manifest["scenario"].isin(DUPLICATES)].groupby("source_file"):
        before = _with_id(clean[name], name)["record_id"].value_counts()
        after = _with_id(dirty[name], name).set_index("record_id")
        for row in rows.itertuples():
            assert before[row.record_id] == 1
            copies = after.loc[[row.record_id]]
            assert len(copies) == 2
            if row.column:
                assert copies[row.column].tolist() == [row.original_value, row.modified_value]


def test_nothing_changes_outside_the_manifest(files):
    clean, dirty, manifest = files
    for name in clean:
        inserted = manifest["scenario"].isin(DUPLICATES) & (manifest["source_file"] == name)
        assert len(dirty[name]) == len(clean[name]) + inserted.sum()
        # Inserted copies sit right after their original; drop them to align rows.
        is_copy = np.zeros(len(dirty[name]), dtype=bool)
        if name in ID_COLUMNS:
            ids = _with_id(dirty[name], name)["record_id"]
            is_copy = (ids == ids.shift()).to_numpy()
        originals = dirty[name][~is_copy].reset_index(drop=True)
        changed_cells = int((originals != clean[name]).to_numpy().sum())
        edits = (~manifest["scenario"].isin(DUPLICATES) & (manifest["source_file"] == name)).sum()
        assert changed_cells == edits, name


def test_dirty_data_shows_the_expected_problems(files):
    clean, dirty, manifest = files
    count = manifest["scenario"].value_counts()
    sales = dirty["sales_lines.csv"]
    known_skus = set(clean["products.csv"]["sku_code"])
    known_customers = set(clean["customers.csv"]["customer_code"])
    assert (~sales["sku_code"].isin(known_skus | {""})).sum() == count["unknown_product_code"]
    assert (~sales["customer_code"].isin(known_customers | {""})).sum() == count["unknown_customer_code"]
    assert sales.duplicated().sum() == count["duplicate_invoice_line"]

    parsed = pd.to_datetime(sales["document_date"], format="%Y-%m-%d", errors="coerce")
    bad_date = (sales["document_date"] != "") & (parsed.isna() | (parsed > "2024-03-31"))
    assert bad_date.sum() == count["invalid_transaction_date"]

    snap = dirty["inventory_snapshots.csv"]
    assert (snap["closing_qty"].astype(int) < 0).sum() == count["negative_inventory"]
    assert snap.duplicated(INVENTORY_ID).sum() == count["duplicate_inventory_key"]
    assert dirty["sales_targets.csv"].duplicated(TARGET_ID).sum() == count["duplicate_target_key"]


def test_control_totals_describe_posted_sales_not_the_extract(files):
    clean, dirty, manifest = files
    control = dirty["sales_control_totals.csv"]
    pd.testing.assert_frame_equal(control, clean["sales_control_totals.csv"])
    duplicates = (manifest["scenario"] == "duplicate_invoice_line").sum()
    assert len(dirty["sales_lines.csv"]) - control["line_count"].astype(int).sum() == duplicates


def test_zero_rates_leave_data_untouched(files):
    clean, _, _ = files
    dirty, manifest = corrupt(clean, np.random.default_rng(0), {k: 0.0 for k in DEFAULT_RATES})
    assert manifest.empty
    for name in clean:
        pd.testing.assert_frame_equal(dirty[name], clean[name])
