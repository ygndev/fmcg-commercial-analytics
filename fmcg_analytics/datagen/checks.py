"""Consistency checks for the clean baseline files. Every count should be zero.

These checks describe the generator's guarantees. They run on the clean
baseline only; the future ETL must not use the baseline to repair source data.
"""

from pathlib import Path

import pandas as pd

from .finance import parse_cents
from .simulation import RESTOCK_REASONS

MONEY_COLUMNS = {
    "sales_lines.csv": ["unit_list_price", "gross_amount", "discount_amount", "net_amount",
                        "unit_standard_cost", "cost_amount"],
    "standard_costs.csv": ["standard_unit_cost"],
    "sales_targets.csv": ["target_net_revenue"],
    "sales_control_totals.csv": ["net_amount"],
}
INT_COLUMNS = {
    "products.csv": ["units_per_case"],
    "sales_lines.csv": ["line_number", "quantity"],
    "inventory_snapshots.csv": ["opening_qty", "received_qty", "returned_qty", "shipped_qty",
                                "closing_qty"],
    "sales_targets.csv": ["target_quantity"],
    "sales_control_totals.csv": ["line_count", "quantity"],
}
# valid_to stays text: its open end 9999-12-31 is outside the pandas date range.
DATE_COLUMNS = {
    "products.csv": ["launch_date"],
    "standard_costs.csv": ["valid_from"],
    "sales_lines.csv": ["document_date"],
    "inventory_snapshots.csv": ["snapshot_date"],
}
SNAPSHOT_KEY = ["snapshot_date", "warehouse_code", "sku_code"]


def read_tables(folder: Path) -> dict[str, pd.DataFrame]:
    """Read clean source files with typed columns; money as integer cents."""
    tables = {}
    for path in sorted(Path(folder).glob("*.csv")):
        df = pd.read_csv(path, dtype=str, keep_default_na=False)
        for col in MONEY_COLUMNS.get(path.name, []):
            df[col] = parse_cents(df[col])
        for col in INT_COLUMNS.get(path.name, []):
            df[col] = df[col].astype("int64")
        for col in DATE_COLUMNS.get(path.name, []):
            df[col] = pd.to_datetime(df[col], format="%Y-%m-%d")
        tables[path.name] = df
    return tables


def validate_clean(t: dict[str, pd.DataFrame], start, end) -> dict[str, int]:
    """Return the number of violations per check."""
    start, end = pd.Timestamp(start), pd.Timestamp(end)
    v = {}

    keys = {
        "categories.csv": ["category_code"],
        "products.csv": ["sku_code"],
        "standard_costs.csv": ["sku_code", "valid_from"],
        "markets.csv": ["market_code"],
        "channels.csv": ["channel_code"],
        "customers.csv": ["customer_code"],
        "warehouses.csv": ["warehouse_code"],
        "sales_lines.csv": ["document_number", "line_number"],
        "inventory_snapshots.csv": SNAPSHOT_KEY,
        "sales_targets.csv": ["target_month", "market_code", "channel_code", "category_code"],
    }
    for name, cols in keys.items():
        v[f"{name}: duplicate key"] = int(t[name].duplicated(cols).sum())

    def refs(name, col, ref_name, ref_col):
        unknown = ~t[name][col].isin(t[ref_name][ref_col])
        v[f"{name}: unknown {col}"] = int(unknown.sum())

    refs("products.csv", "category_code", "categories.csv", "category_code")
    refs("standard_costs.csv", "sku_code", "products.csv", "sku_code")
    refs("customers.csv", "market_code", "markets.csv", "market_code")
    refs("customers.csv", "channel_code", "channels.csv", "channel_code")
    refs("customers.csv", "warehouse_code", "warehouses.csv", "warehouse_code")
    refs("warehouses.csv", "market_code", "markets.csv", "market_code")
    for col, ref_name in [("customer_code", "customers.csv"), ("sku_code", "products.csv"),
                          ("warehouse_code", "warehouses.csv")]:
        refs("sales_lines.csv", col, ref_name, col)
    refs("inventory_snapshots.csv", "warehouse_code", "warehouses.csv", "warehouse_code")
    refs("inventory_snapshots.csv", "sku_code", "products.csv", "sku_code")
    for col, ref_name in [("market_code", "markets.csv"), ("channel_code", "channels.csv"),
                          ("category_code", "categories.csv")]:
        refs("sales_targets.csv", col, ref_name, col)

    _check_sales(t, start, end, v)
    _check_control_totals(t, v)
    _check_inventory(t, start, end, v)

    targets = t["sales_targets.csv"]
    month = pd.to_datetime(targets["target_month"], format="%Y-%m")
    v["sales_targets.csv: month outside budget years"] = int(
        ((month.dt.year <= start.year) | (month.dt.year > end.year)).sum()
    )
    v["sales_targets.csv: non-positive target"] = int(
        ((targets["target_net_revenue"] <= 0) | (targets["target_quantity"] <= 0)).sum()
    )
    return v


def _check_sales(t, start, end, v):
    s = t["sales_lines.csv"]
    inv = s[s["document_type"] == "INV"]
    crn = s[s["document_type"] == "CRN"]
    v["sales_lines.csv: unknown document_type"] = int((~s["document_type"].isin(["INV", "CRN"])).sum())
    v["sales_lines.csv: date outside range"] = int(
        ((s["document_date"] < start) | (s["document_date"] > end)).sum()
    )
    v["sales_lines.csv: gross != quantity x list price"] = int(
        (s["gross_amount"] != s["quantity"] * s["unit_list_price"]).sum()
    )
    v["sales_lines.csv: net != gross - discount"] = int(
        (s["net_amount"] != s["gross_amount"] - s["discount_amount"]).sum()
    )
    v["sales_lines.csv: cost != quantity x unit cost"] = int(
        (s["cost_amount"] != s["quantity"] * s["unit_standard_cost"]).sum()
    )
    v["sales_lines.csv: invoice quantity <= 0"] = int((inv["quantity"] <= 0).sum())
    v["sales_lines.csv: credit note quantity >= 0"] = int((crn["quantity"] >= 0).sum())
    v["sales_lines.csv: invoice discount outside 0..gross"] = int(
        ((inv["discount_amount"] < 0) | (inv["discount_amount"] > inv["gross_amount"])).sum()
    )

    costs = t["standard_costs.csv"].sort_values("valid_from")
    with_cost = pd.merge_asof(
        inv.sort_values("document_date"), costs[["sku_code", "valid_from", "standard_unit_cost"]],
        left_on="document_date", right_on="valid_from", by="sku_code",
    )
    v["sales_lines.csv: invoice cost != effective standard cost"] = int(
        (with_cost["unit_standard_cost"] != with_cost["standard_unit_cost"]).sum()
    )

    original = inv.assign(original_line_number=inv["line_number"].astype(str))
    j = crn.merge(
        original, left_on=["original_document_number", "original_line_number"],
        right_on=["document_number", "original_line_number"], how="left",
        suffixes=("", "_orig"), indicator=True,
    )
    matched = j[j["_merge"] == "both"]
    v["sales_lines.csv: credit note without original line"] = int((j["_merge"] != "both").sum())
    differs = False
    for col in ["customer_code", "sku_code", "warehouse_code", "unit_list_price", "unit_standard_cost"]:
        differs = differs | (matched[col] != matched[f"{col}_orig"])
    v["sales_lines.csv: credit note differs from original line"] = int(differs.sum())
    v["sales_lines.csv: credit note not after original"] = int(
        (matched["document_date"] <= matched["document_date_orig"]).sum()
    )
    totals = matched.groupby(["original_document_number", "original_line_number"]).agg(
        returned=("quantity", "sum"), invoiced=("quantity_orig", "first"),
        reversed=("discount_amount", "sum"), discount=("discount_amount_orig", "first"),
    )
    v["sales_lines.csv: returned quantity > invoiced"] = int((-totals["returned"] > totals["invoiced"]).sum())
    v["sales_lines.csv: reversed discount > invoiced"] = int((-totals["reversed"] > totals["discount"]).sum())


def _check_control_totals(t, v):
    s = t["sales_lines.csv"]
    month = s["document_date"].dt.strftime("%Y-%m").rename("period_month")
    actual = s.groupby([month, "document_type"]).agg(
        line_count=("net_amount", "size"), quantity=("quantity", "sum"), net_amount=("net_amount", "sum")
    )
    control = t["sales_control_totals.csv"].set_index(["period_month", "document_type"])
    joined = control.merge(actual, how="outer", left_index=True, right_index=True, suffixes=("", "_lines"))
    differs = False
    for col in ["line_count", "quantity", "net_amount"]:
        differs = differs | (joined[col] != joined[f"{col}_lines"])
    v["sales_control_totals.csv: totals differ from sales lines"] = int(differs.sum())
    v["sales_control_totals.csv: duplicate key"] = int(control.index.duplicated().sum())


def _check_inventory(t, start, end, v):
    snap = t["inventory_snapshots.csv"].sort_values(["warehouse_code", "sku_code", "snapshot_date"])
    balance = snap["opening_qty"] + snap["received_qty"] + snap["returned_qty"] - snap["shipped_qty"]
    v["inventory_snapshots.csv: opening + received + returned - shipped != closing"] = int(
        (balance != snap["closing_qty"]).sum()
    )
    qty_cols = ["opening_qty", "received_qty", "returned_qty", "shipped_qty", "closing_qty"]
    v["inventory_snapshots.csv: negative quantity"] = int((snap[qty_cols] < 0).any(axis=1).sum())
    v["inventory_snapshots.csv: date outside range"] = int(
        ((snap["snapshot_date"] < start) | (snap["snapshot_date"] > end)).sum()
    )

    series = snap.groupby(["warehouse_code", "sku_code"])
    prev_close = series["closing_qty"].shift()
    prev_date = series["snapshot_date"].shift()
    v["inventory_snapshots.csv: opening != previous closing"] = int(
        (prev_close.notna() & (snap["opening_qty"] != prev_close)).sum()
    )
    v["inventory_snapshots.csv: gap in daily series"] = int(
        (prev_date.notna() & (snap["snapshot_date"] - prev_date != pd.Timedelta(days=1))).sum()
    )
    v["inventory_snapshots.csv: series ends before end date"] = int(
        (series["snapshot_date"].max() != end).sum()
    )
    launched = snap[prev_date.isna() & (snap["snapshot_date"] > start)]
    v["inventory_snapshots.csv: opening stock on launch day"] = int((launched["opening_qty"] != 0).sum())

    s = t["sales_lines.csv"].rename(columns={"document_date": "snapshot_date"})
    shipped = s[s["document_type"] == "INV"].groupby(SNAPSHOT_KEY)["quantity"].sum()
    restock = s[s["return_reason"].isin(RESTOCK_REASONS)].groupby(SNAPSHOT_KEY)["quantity"].sum()
    moves = snap.set_index(SNAPSHOT_KEY)[["shipped_qty", "returned_qty"]].join(
        pd.DataFrame({"sales": shipped, "restock": -restock}), how="outer"
    )
    v["inventory_snapshots.csv: sales without snapshot row"] = int(moves["shipped_qty"].isna().sum())
    moves = moves.fillna(0)
    v["inventory_snapshots.csv: shipped != invoiced quantity"] = int(
        (moves["shipped_qty"] != moves["sales"]).sum()
    )
    v["inventory_snapshots.csv: returned != restocked credit notes"] = int(
        (moves["returned_qty"] != moves["restock"]).sum()
    )
