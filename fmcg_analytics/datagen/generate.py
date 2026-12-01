"""Generate the synthetic source files.

    python -m fmcg_analytics.datagen.generate --out data

Writes the dirty source extract to <out>/source and the evaluation fixtures
(clean baseline and corruption manifest) to <out>/evaluation.
"""

import argparse
from dataclasses import replace
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from .checks import read_tables, validate_clean
from .config import Config
from .corruption import DEFAULT_RATES, corrupt
from .finance import format_cents
from .masters import (
    CHANNELS, MARKETS, build_assortment, build_categories, build_customers, build_list_prices,
    build_market_range, build_products, build_standard_costs, build_warehouses,
)
from .simulation import plan_promotions, simulate
from .targets import build_targets


def _number(lines: pd.DataFrame, prefix: str, line_order: list[str]) -> pd.DataFrame:
    """One document per customer and day; numbers restart each year."""
    lines = lines.sort_values(["document_date", "customer_code", *line_order], kind="stable")
    lines = lines.reset_index(drop=True)
    doc = lines[["document_date", "customer_code"]]
    is_new = doc.ne(doc.shift()).any(axis=1)
    year = lines["document_date"].str[:4]
    seq = is_new.astype("int64").groupby(year).cumsum()
    lines["document_number"] = prefix + "-" + year + "-" + seq.astype(str).str.zfill(6)
    lines["line_number"] = lines.groupby("document_number").cumcount() + 1
    return lines


def _sales_lines(sales, dates, customers, products, warehouses, promotions) -> pd.DataFrame:
    promo_codes = np.append(promotions["promotion_code"].to_numpy(), "")
    s = pd.DataFrame({
        "line_id": sales["line_id"],
        "original_line_id": sales["original_line_id"],
        "document_type": sales["document_type"],
        "document_date": dates[sales["day"]],
        "customer_code": customers["customer_code"].to_numpy()[sales["customer_idx"]],
        "sku_code": products["sku_code"].to_numpy()[sales["sku_idx"]],
        "warehouse_code": warehouses["warehouse_code"].to_numpy()[sales["warehouse_idx"]],
        "quantity": sales["quantity"],
        "unit_list_price": format_cents(sales["unit_price"]),
        "gross_amount": format_cents(sales["gross"]),
        "discount_amount": format_cents(sales["discount"]),
        "net_amount": format_cents(sales["net"]),
        "unit_standard_cost": format_cents(sales["unit_cost"]),
        "cost_amount": format_cents(sales["cost"]),
        "currency_code": "EUR",
        "promotion_code": promo_codes[sales["promo_idx"]],
        "return_reason": sales["return_reason"],
    })
    inv = _number(s[s["document_type"] == "INV"], "INV", ["sku_code"])
    inv["original_document_number"] = ""
    inv["original_line_number"] = ""
    ref = inv.set_index("line_id")[["document_number", "line_number"]]
    crn = s[s["document_type"] == "CRN"].copy()
    crn["original_document_number"] = ref["document_number"].reindex(crn["original_line_id"]).to_numpy()
    crn["original_line_number"] = ref["line_number"].reindex(crn["original_line_id"]).astype(str).to_numpy()
    crn = _number(crn, "CRN", ["original_document_number", "original_line_number"])
    out = pd.concat([inv, crn], ignore_index=True)
    out = out.sort_values(["document_date", "document_number", "line_number"], kind="stable")
    return out[[
        "document_type", "document_number", "line_number", "document_date", "customer_code",
        "sku_code", "warehouse_code", "quantity", "unit_list_price", "gross_amount",
        "discount_amount", "net_amount", "unit_standard_cost", "cost_amount", "currency_code",
        "promotion_code", "original_document_number", "original_line_number", "return_reason",
    ]].reset_index(drop=True)


def _sales_control_totals(sales: pd.DataFrame, dates) -> pd.DataFrame:
    """Totals the source system reports for its posted sales, per month and document type.

    Built from the posted lines, not from the extract file, so extract problems
    (duplicates, altered or unreadable values) show up as differences.
    """
    totals = (
        pd.DataFrame({
            "period_month": pd.Series(dates[sales["day"]]).str[:7],
            "document_type": sales["document_type"].to_numpy(),
            "quantity": sales["quantity"].to_numpy(),
            "net": sales["net"].to_numpy(),
        })
        .groupby(["period_month", "document_type"], as_index=False)
        .agg(line_count=("net", "size"), quantity=("quantity", "sum"), net=("net", "sum"))
    )
    totals["net_amount"] = format_cents(totals["net"])
    return totals[["period_month", "document_type", "line_count", "quantity", "net_amount"]]


def build_clean_tables(cfg: Config) -> dict[str, pd.DataFrame]:
    """Build all clean source files as all-str DataFrames, keyed by file name."""
    rng_masters, rng_sim = (np.random.default_rng(s) for s in np.random.SeedSequence(cfg.seed).spawn(2))
    categories = build_categories()
    warehouses = build_warehouses()
    products = build_products(cfg, rng_masters)
    list_prices = build_list_prices(cfg, products, rng_masters)
    costs = build_standard_costs(cfg, products, rng_masters)
    customers = build_customers(cfg, warehouses, rng_masters)
    assortment = build_assortment(customers, build_market_range(cfg, len(products), rng_masters), rng_masters)

    n_days = (cfg.end - cfg.start).days + 1
    promotions, calendar = plan_promotions(n_days, len(customers), rng_sim)
    sales, snapshots = simulate(
        cfg, products, customers, warehouses, assortment, list_prices, costs,
        promotions, calendar, rng_sim,
    )
    dates = pd.date_range(cfg.start, cfg.end, freq="D").strftime("%Y-%m-%d").to_numpy()

    category_codes = products["category_code"].to_numpy()
    actuals = pd.DataFrame({
        "document_date": pd.to_datetime(dates[sales["day"]]),
        "market_code": customers["market_code"].to_numpy()[sales["customer_idx"]],
        "channel_code": customers["channel_code"].to_numpy()[sales["customer_idx"]],
        "category_code": category_codes[sales["sku_idx"]],
        "net_cents": sales["net"],
        "quantity": sales["quantity"],
    })
    targets = build_targets(actuals, cfg.start, cfg.end, cfg.seed)

    tables = {
        "categories.csv": categories,
        "products.csv": products[["sku_code", "product_name", "brand_name", "category_code",
                                  "pack_size", "units_per_case", "launch_date"]],
        "standard_costs.csv": costs.assign(
            standard_unit_cost=format_cents(costs["standard_unit_cost_cents"])
        )[["sku_code", "valid_from", "valid_to", "standard_unit_cost"]],
        "markets.csv": MARKETS[["market_code", "market_name", "region", "currency_code"]],
        "channels.csv": CHANNELS[["channel_code", "channel_name"]],
        "customers.csv": customers[["customer_code", "customer_name", "market_code",
                                    "channel_code", "customer_tier", "warehouse_code"]],
        "warehouses.csv": warehouses[["warehouse_code", "warehouse_name", "city", "market_code"]],
        "sales_lines.csv": _sales_lines(sales, dates, customers, products, warehouses, promotions),
        "sales_control_totals.csv": _sales_control_totals(sales, dates),
        "inventory_snapshots.csv": pd.DataFrame({
            "snapshot_date": dates[snapshots["day"]],
            "warehouse_code": warehouses["warehouse_code"].to_numpy()[snapshots["warehouse_idx"]],
            "sku_code": products["sku_code"].to_numpy()[snapshots["sku_idx"]],
            **{c: snapshots[c] for c in ["opening_qty", "received_qty", "returned_qty",
                                          "shipped_qty", "closing_qty"]},
        }),
        "sales_targets.csv": pd.DataFrame({
            "target_month": targets["target_month"].dt.strftime("%Y-%m"),
            "market_code": targets["market_code"],
            "channel_code": targets["channel_code"],
            "category_code": targets["category_code"],
            "target_net_revenue": format_cents(targets["target_net_cents"]),
            "target_quantity": targets["target_quantity"],
        }),
    }
    return {name: df.reset_index(drop=True).astype(str) for name, df in tables.items()}


def write_tables(tables: dict[str, pd.DataFrame], folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for name, df in tables.items():
        df.to_csv(folder / name, index=False, lineterminator="\n")


def generate(cfg: Config, out: Path, rates=DEFAULT_RATES):
    """Write clean baseline, dirty source files and manifest. Returns (dirty, manifest)."""
    clean = build_clean_tables(cfg)
    clean_dir = out / "evaluation" / "clean"
    write_tables(clean, clean_dir)
    problems = {k: n for k, n in validate_clean(read_tables(clean_dir), cfg.start, cfg.end).items() if n}
    if problems:
        raise RuntimeError(f"clean baseline failed consistency checks: {problems}")

    corruption_rng = np.random.default_rng(np.random.SeedSequence(cfg.seed).spawn(3)[2])
    dirty, manifest = corrupt(clean, corruption_rng, rates)
    write_tables(dirty, out / "source")
    manifest.to_csv(out / "evaluation" / "corruption_manifest.csv", index=False, lineterminator="\n")
    return dirty, manifest


def main(argv=None) -> None:
    defaults = Config()
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=Path("data"))
    parser.add_argument("--seed", type=int, default=defaults.seed)
    parser.add_argument("--start", type=date.fromisoformat, default=defaults.start)
    parser.add_argument("--end", type=date.fromisoformat, default=defaults.end)
    parser.add_argument("--skus", type=int, default=defaults.n_skus)
    parser.add_argument("--customers", type=int, default=defaults.n_customers)
    parser.add_argument("--invoice-lines", type=int, default=defaults.invoice_lines)
    parser.add_argument("--error-scale", type=float, default=1.0,
                        help="multiplier for all corruption rates; 0 disables corruption")
    args = parser.parse_args(argv)

    if args.end <= args.start:
        parser.error(f"--end {args.end} must be after --start {args.start}")
    if not 5 <= args.skus <= 360:
        parser.error(f"--skus must be between 5 and 360, got {args.skus}")
    if args.customers < len(MARKETS):
        parser.error(f"--customers must be at least {len(MARKETS)}, got {args.customers}")
    if args.invoice_lines < 1 or args.error_scale < 0:
        parser.error("--invoice-lines must be positive and --error-scale non-negative")

    cfg = replace(defaults, seed=args.seed, start=args.start, end=args.end, n_skus=args.skus,
                  n_customers=args.customers, invoice_lines=args.invoice_lines)
    rates = {k: r * args.error_scale for k, r in DEFAULT_RATES.items()}
    dirty, manifest = generate(cfg, args.out, rates)

    print(f"{'file':<28}{'rows':>10}{'MB':>8}")
    for name in dirty:
        size = (args.out / "source" / name).stat().st_size / 1e6
        print(f"{name:<28}{len(dirty[name]):>10}{size:>8.1f}")
    print("\ninjected errors")
    print(manifest["scenario"].value_counts().sort_index().to_string())


if __name__ == "__main__":
    main()
