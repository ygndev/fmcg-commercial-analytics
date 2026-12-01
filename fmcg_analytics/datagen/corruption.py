"""Controlled data quality problems applied to the clean source files.

Works on the clean files as text (all columns str), so corrupted values look
exactly as they would in a broken extract. Each scenario touches its own rows;
no row is hit twice. Every change is listed in the manifest.
"""

import numpy as np
import pandas as pd

from .finance import format_cents

# Share of rows per file affected by each scenario. With a rate above zero at
# least one row is affected, so small test datasets still show every scenario.
DEFAULT_RATES = {
    "duplicate_invoice_line": 0.002,
    "missing_mandatory_value": 0.001,
    "unknown_product_code": 0.001,
    "unknown_customer_code": 0.0005,
    "invalid_transaction_date": 0.0005,
    "invalid_quantity": 0.0005,
    "revenue_mismatch": 0.001,
    "duplicate_inventory_key": 0.0002,
    "negative_inventory": 0.0001,
    "duplicate_target_key": 0.005,
}
MANDATORY_SALES_COLUMNS = ("customer_code", "sku_code", "document_date", "quantity", "net_amount")
MANIFEST_COLUMNS = [
    "scenario", "source_file", "record_id", "column", "original_value", "modified_value"
]
SALES_ID = ["document_number", "line_number"]
INVENTORY_ID = ["snapshot_date", "warehouse_code", "sku_code"]
TARGET_ID = ["target_month", "market_code", "channel_code", "category_code"]


def _record_id(df: pd.DataFrame, rows, cols) -> pd.Series:
    ids = df.loc[rows, cols[0]]
    for col in cols[1:]:
        ids = ids + "|" + df.loc[rows, col]
    return ids


def _count(rate: float, n: int) -> int:
    return 0 if rate <= 0 or n == 0 else max(1, int(round(rate * n)))


def _pick(free: np.ndarray, k: int, rng, eligible=None) -> np.ndarray:
    """Draw k unused row positions and mark them used in `free`."""
    pool = np.flatnonzero(free if eligible is None else free & eligible)
    rows = np.sort(rng.choice(pool, size=min(k, len(pool)), replace=False))
    free[rows] = False
    return rows


def _insert_after(df: pd.DataFrame, rows, copies: pd.DataFrame) -> pd.DataFrame:
    """Insert copies right after their original rows, as a double export would."""
    if len(rows) == 0:
        return df
    out = pd.concat([df.assign(_pos=np.arange(len(df), dtype=float)),
                     copies.assign(_pos=np.asarray(rows) + 0.5)])
    return out.sort_values("_pos", kind="stable").drop(columns="_pos").reset_index(drop=True)


def _change(df, rows, column, values, scenario, source_file, id_cols, log):
    ids = _record_id(df, rows, id_cols)
    for row, record, new in zip(rows, ids, values):
        log.append((scenario, source_file, record, column, df.at[row, column], new))
        df.at[row, column] = new


def corrupt(tables: dict[str, pd.DataFrame], rng, rates=DEFAULT_RATES):
    """Return (dirty tables, manifest). Input tables must be all-str DataFrames."""
    dirty = {name: df.copy() for name, df in tables.items()}
    log = []

    sales = dirty["sales_lines.csv"].reset_index(drop=True)
    n = len(sales)
    free = np.ones(n, dtype=bool)
    is_invoice = (sales["document_type"] == "INV").to_numpy()

    rows = _pick(free, _count(rates["missing_mandatory_value"], n), rng)
    for row in rows:
        column = MANDATORY_SALES_COLUMNS[rng.integers(len(MANDATORY_SALES_COLUMNS))]
        _change(sales, [row], column, [""], "missing_mandatory_value", "sales_lines.csv", SALES_ID, log)

    rows = _pick(free, _count(rates["unknown_product_code"], n), rng)
    codes = [f"SKU-9{x:05d}" for x in rng.integers(0, 100_000, len(rows))]
    _change(sales, rows, "sku_code", codes, "unknown_product_code", "sales_lines.csv", SALES_ID, log)

    rows = _pick(free, _count(rates["unknown_customer_code"], n), rng)
    codes = [f"C9{x:04d}" for x in rng.integers(0, 10_000, len(rows))]
    _change(sales, rows, "customer_code", codes, "unknown_customer_code", "sales_lines.csv", SALES_ID, log)

    rows = _pick(free, _count(rates["invalid_transaction_date"], n), rng)
    dates = []
    for k, row in enumerate(rows):
        year = int(sales.at[row, "document_date"][:4])
        # Alternate impossible calendar dates and dates far in the future.
        dates.append(f"{year}-02-30" if k % 2 == 0 else f"{year + 10}-{sales.at[row, 'document_date'][5:]}")
    _change(sales, rows, "document_date", dates, "invalid_transaction_date", "sales_lines.csv", SALES_ID, log)

    rows = _pick(free, _count(rates["invalid_quantity"], n), rng, is_invoice)
    values = ["0" if k % 2 == 0 else "-" + sales.at[row, "quantity"] for k, row in enumerate(rows)]
    _change(sales, rows, "quantity", values, "invalid_quantity", "sales_lines.csv", SALES_ID, log)

    rows = _pick(free, _count(rates["revenue_mismatch"], n), rng, is_invoice)
    values = []
    for row in rows:
        whole, frac = sales.at[row, "net_amount"].split(".")
        cents = int(whole) * 100 + int(frac) + int(rng.choice([-1, 1]) * rng.integers(100, 5_000))
        values.append(format_cents([cents])[0])
    _change(sales, rows, "net_amount", values, "revenue_mismatch", "sales_lines.csv", SALES_ID, log)

    rows = _pick(free, _count(rates["duplicate_invoice_line"], n), rng)
    for record in _record_id(sales, rows, SALES_ID):
        log.append(("duplicate_invoice_line", "sales_lines.csv", record, "", "", ""))
    dirty["sales_lines.csv"] = _insert_after(sales, rows, sales.loc[rows])

    inv = dirty["inventory_snapshots.csv"].reset_index(drop=True)
    free = np.ones(len(inv), dtype=bool)
    rows = _pick(free, _count(rates["negative_inventory"], len(inv)), rng)
    values = [str(-int(x)) for x in rng.integers(1, 200, len(rows))]
    _change(inv, rows, "closing_qty", values, "negative_inventory", "inventory_snapshots.csv",
            INVENTORY_ID, log)

    rows = _pick(free, _count(rates["duplicate_inventory_key"], len(inv)), rng)
    copies = inv.loc[rows].copy()
    copies["closing_qty"] = [str(int(x) + int(d)) for x, d in
                             zip(copies["closing_qty"], rng.integers(1, 50, len(rows)))]
    for record, old, new in zip(_record_id(inv, rows, INVENTORY_ID), inv.loc[rows, "closing_qty"],
                                copies["closing_qty"]):
        log.append(("duplicate_inventory_key", "inventory_snapshots.csv", record, "closing_qty", old, new))
    dirty["inventory_snapshots.csv"] = _insert_after(inv, rows, copies)

    targets = dirty["sales_targets.csv"].reset_index(drop=True)
    free = np.ones(len(targets), dtype=bool)
    rows = _pick(free, _count(rates["duplicate_target_key"], len(targets)), rng)
    copies = targets.loc[rows].copy()
    # A revised budget row uploaded next to the original one.
    copies["target_net_revenue"] = [
        f"{int(v.split('.')[0]) * 105 // 100}.00" for v in copies["target_net_revenue"]
    ]
    for record, old, new in zip(_record_id(targets, rows, TARGET_ID),
                                targets.loc[rows, "target_net_revenue"], copies["target_net_revenue"]):
        log.append(("duplicate_target_key", "sales_targets.csv", record, "target_net_revenue", old, new))
    dirty["sales_targets.csv"] = _insert_after(targets, rows, copies)

    return dirty, pd.DataFrame(log, columns=MANIFEST_COLUMNS)
