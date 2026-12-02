"""Compare what the ETL detected with what the generator injected.

    python -m fmcg_analytics.evaluation --data data

Reads the clean baseline and corruption manifest from <data>/evaluation, the
dirty extract from <data>/source, and the dispositions and issues of the
current batch from the database (FMCG_DATABASE_URL or PG* variables). This
is an evaluation of the synthetic scenarios only; the ETL never uses these
files. Results say how the injected scenarios were handled, not how
accurate the validation would be on other data.
"""

import argparse
from decimal import Decimal
import os
from pathlib import Path

import pandas as pd
import psycopg

KEYS = {
    "sales_lines.csv": ["document_number", "line_number"],
    "inventory_snapshots.csv": ["snapshot_date", "warehouse_code", "sku_code"],
    "sales_targets.csv": ["target_month", "market_code", "channel_code", "category_code"],
}
# The scenario's intended handling: unknown codes load with a warning, exact
# copies are dropped as duplicates, everything else is rejected.
EXPECTED = {
    "unknown_product_code": ("warning", "unknown_product"),
    "unknown_customer_code": ("warning", "unknown_customer"),
    "duplicate_invoice_line": ("duplicate", None),
}


def _read(path: Path) -> pd.DataFrame:
    return pd.read_csv(path, dtype=str, keep_default_na=False)


def _row_text(df: pd.DataFrame) -> pd.Series:
    text = df.iloc[:, 0]
    for column in df.columns[1:]:
        text = text + "\x1f" + df[column]
    return text


def label_rows(dirty: pd.DataFrame, clean: pd.DataFrame) -> pd.Series:
    """True for dirty rows that are not an unchanged first copy of a clean row."""
    text = _row_text(dirty)
    return ~text.isin(set(_row_text(clean))) | text.duplicated()


def current_outcomes(conn) -> pd.DataFrame:
    """Disposition and issue rules per source row of the current batch."""
    rows = conn.execute(
        """
        SELECT r.source_file, r.source_row_number, r.disposition,
               string_agg(DISTINCT i.rule_code, ',' ORDER BY i.rule_code) AS rules,
               bool_or(i.is_blocking) AS has_error
        FROM warehouse.load_row r
        JOIN reporting.current_batch USING (batch_id)
        JOIN warehouse.validation_issue i USING (batch_id, source_file, source_row_number)
        GROUP BY r.source_file, r.source_row_number, r.disposition
        """
    ).fetchall()
    return pd.DataFrame(rows, columns=["source_file", "row", "disposition", "rules", "has_error"])


def evaluate(data: Path, conn) -> dict[str, pd.DataFrame]:
    outcomes = current_outcomes(conn)
    manifest = _read(data / "evaluation" / "corruption_manifest.csv")
    events, records, flagged_clean = [], [], []
    for name, key in KEYS.items():
        dirty = _read(data / "source" / name)
        clean = _read(data / "evaluation" / "clean" / name)
        dirty.insert(0, "row", range(1, len(dirty) + 1))
        outcome = dirty[["row"]].merge(outcomes[outcomes["source_file"] == name], on="row", how="left")
        outcome["disposition"] = outcome["disposition"].fillna("accepted")
        outcome["rules"] = outcome["rules"].fillna("")
        injected = label_rows(dirty.drop(columns="row"), clean).to_numpy()
        flagged = (outcome["rules"] != "").to_numpy()

        # Record level: every dirty row is either injected or an unchanged clean row.
        records.append({
            "source_file": name,
            "rows": len(dirty),
            "injected_rows": int(injected.sum()),
            "injected_rows_flagged": int((injected & flagged).sum()),
            "injected_rows_not_flagged": int((injected & ~flagged).sum()),
            "clean_rows_flagged": int((~injected & flagged).sum()),
            "clean_rows_rejected": int((~injected & (outcome["disposition"] == "rejected")).to_numpy().sum()),
        })
        extra = outcome[~injected & flagged]
        for (disposition, rules), group in extra.groupby(["disposition", "rules"]):
            flagged_clean.append({"source_file": name, "disposition": disposition,
                                  "rules": rules, "rows": len(group)})

        # Event level: one manifest entry, located through its record key.
        record_id = dirty[key[0]]
        for column in key[1:]:
            record_id = record_id + "|" + dirty[column]
        rows_of = pd.Series(dirty["row"].to_numpy()).groupby(record_id.to_numpy()).apply(list)
        by_row = outcome.set_index("row")
        for event in manifest[manifest["source_file"] == name].itertuples():
            found = by_row.loc[rows_of[event.record_id]]
            kind, rule = EXPECTED.get(event.scenario, ("rejected", None))
            if kind == "warning":
                handled = found["rules"].str.split(",").apply(lambda r: rule in r).any()
                result = ("rejected" if (found["disposition"] == "rejected").any()
                          else "accepted with warning") if handled else "missed"
            elif kind == "duplicate":
                result = "duplicate" if (found["disposition"] == "duplicate").any() else "missed"
            else:
                result = "rejected" if (found["disposition"] == "rejected").any() else "missed"
            events.append({"scenario": event.scenario, "result": result})

    return {
        "events": pd.DataFrame(events).value_counts().rename("events").reset_index()
                  .sort_values(["scenario", "result"]),
        "records": pd.DataFrame(records),
        "flagged_clean_rows": pd.DataFrame(flagged_clean),
        "sales_impact": sales_impact(data, outcomes),
        "inventory_sales_exceptions": inventory_exceptions(data, conn, outcomes, manifest),
    }


def inventory_exceptions(data: Path, conn, outcomes, manifest) -> pd.DataFrame:
    """Trace non-matched inventory/sales cells to injected or rejected records.

    The clean baseline supplies the true day, warehouse and SKU of sales
    lines whose key fields were corrupted; the ETL cannot know these.
    """
    cells = pd.DataFrame(conn.execute(
        """
        SELECT r.check_status, d.full_date::text, w.warehouse_code, p.sku_code
        FROM reporting.inventory_sales_reconciliation r
        JOIN warehouse.dim_date d USING (date_key)
        JOIN warehouse.dim_warehouse w USING (warehouse_key)
        JOIN warehouse.dim_product p USING (product_key)
        WHERE r.check_status NOT IN ('matched', 'unresolved_key')
        """).fetchall(), columns=["check_status", "day", "warehouse_code", "sku_code"])
    dirty = _read(data / "source" / "sales_lines.csv")
    rejected_rows = outcomes.loc[(outcomes["source_file"] == "sales_lines.csv")
                                 & (outcomes["disposition"] == "rejected"), "row"]
    rejected = dirty.iloc[rejected_rows.to_numpy() - 1]
    affected = set(rejected["document_number"] + "|" + rejected["line_number"])
    affected |= set(manifest.loc[manifest["source_file"] == "sales_lines.csv", "record_id"])
    clean = _read(data / "evaluation" / "clean" / "sales_lines.csv")
    clean = clean[(clean["document_number"] + "|" + clean["line_number"]).isin(affected)]
    sales_keys = set(zip(clean["document_date"], clean["warehouse_code"], clean["sku_code"]))
    snapshot_keys = {tuple(r.split("|")) for r in
                     manifest.loc[manifest["source_file"] == "inventory_snapshots.csv", "record_id"]}
    key = pd.Series(list(zip(cells["day"], cells["warehouse_code"], cells["sku_code"])))
    cells["sales"] = key.isin(sales_keys).to_numpy()
    cells["snapshot"] = key.isin(snapshot_keys).to_numpy()
    cells["untraced"] = ~cells["sales"] & ~cells["snapshot"]
    return cells.groupby("check_status", as_index=False).agg(
        cells=("day", "size"), traced_to_sales_line=("sales", "sum"),
        traced_to_snapshot=("snapshot", "sum"), untraced=("untraced", "sum"))


def sales_impact(data: Path, outcomes: pd.DataFrame) -> pd.DataFrame:
    """Net revenue by outcome, valued at the clean baseline (the true amounts)."""
    clean = _read(data / "evaluation" / "clean" / "sales_lines.csv")
    dirty = _read(data / "source" / "sales_lines.csv")
    dirty.insert(0, "row", range(1, len(dirty) + 1))
    sales = outcomes[outcomes["source_file"] == "sales_lines.csv"]
    dirty = dirty.merge(sales, on="row", how="left")
    dirty["disposition"] = dirty["disposition"].fillna("accepted")
    dirty["rules"] = dirty["rules"].fillna("")
    # Clean baseline amounts always have two decimals; sum them as cents.
    true_net = clean.set_index(["document_number", "line_number"])["net_amount"].str.replace(
        ".", "", regex=False).astype("int64")
    # Exact copies are dropped by design; their original carries the line.
    lines = dirty[dirty["disposition"] != "duplicate"].copy()
    lines["true_net"] = lines.set_index(["document_number", "line_number"]).index.map(true_net)
    lines["outcome"] = lines["disposition"]
    unknown = lines["rules"].str.contains("unknown_customer|unknown_product")
    lines.loc[(lines["disposition"] == "accepted") & unknown, "outcome"] = "accepted with unknown key"
    credit_rule = lines["rules"].str.contains("original_line_rejected|credit_note_mismatch")
    lines.loc[(lines["disposition"] == "rejected") & credit_rule, "outcome"] = "rejected by credit note rule"
    summary = lines.groupby(["document_type", "outcome"]).agg(
        lines=("row", "size"), true_net_cents=("true_net", "sum")).reset_index()
    summary["true_net_amount"] = [Decimal(int(c)).scaleb(-2) for c in summary.pop("true_net_cents")]
    return summary


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data", type=Path, default=Path("data"))
    args = parser.parse_args(argv)
    with psycopg.connect(os.environ.get("FMCG_DATABASE_URL", "")) as conn:
        results = evaluate(args.data, conn)
    pd.set_option("display.width", 160)
    for title, frame in results.items():
        print(f"\n== {title}")
        print(frame.to_string(index=False))


if __name__ == "__main__":
    main()
